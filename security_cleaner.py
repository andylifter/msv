import time
import paramiko
from database import log_security_restart
from concurrent.futures import ThreadPoolExecutor, as_completed


FLOW = 5  # Перезапускаем не более 5 хостов одновременно

SERVICE_COMMANDS = {
    "epp_supervisor.service": "sudo -S -p '' systemctl restart epp_supervisor.service",
    "epp_bash_monitor.service": "sudo -S -p '' systemctl restart epp_bash_monitor.service",
    "klnagent.service": "sudo -S -p '' systemctl restart klnagent.service",
    "kesl.service": "sudo -S -p '' systemctl restart kesl.service",
}

def _execute_restart(host_data):
    """Подключается к хосту и перезапускает службы."""
    hostname = host_data['hostname']
    username = host_data['username']
    password = host_data['password']
    services_to_restart = host_data.get('services', [])
    
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    
    results = []
    try:
        client.connect(hostname, username=username, password=password, timeout=15)
        for svc in services_to_restart:
            cmd = SERVICE_COMMANDS.get(svc)
            if not cmd:
                continue
                
            try:
                stdin, stdout, stderr = client.exec_command(cmd, timeout=60)
                stdin.write(password + '\n')
                stdin.flush()
                
                out = stdout.read().decode(errors='replace')
                err = stderr.read().decode(errors='replace')
                exit_code = stdout.channel.recv_exit_status()
                
                success = (exit_code == 0)
                log_security_restart(
                    ip=hostname,
                    hostname=host_data.get('host_name', 'unknown'),
                    service=svc,
                    fd_before=host_data.get('fd_before', 0),
                    success=success
                )
                results.append({'hostname': hostname, 'service': svc, 'success': success, 'error': err})                
                time.sleep(2) # пауза между перезапусками служб 
                
            except Exception as e:
                log_security_restart(hostname, host_data.get('host_name', 'unknown'), svc, host_data.get('fd_before', 0), False)
                results.append({'hostname': hostname, 'service': svc, 'success': False, 'error': str(e)})
                
    except Exception as e:
        # Хост недоступен — не пишем в БД, эта ситуация уже видна в блоке ошибок на странице ssh_space
        return [{'hostname': hostname, 'service': 'connection', 'success': False, 'error': str(e)}]
    finally:
        client.close()
        
    return results

def maybe_restart_security_services(hosts_to_restart):
    """Принимает список хостов, у которых превышен лимит FD, и перезапускает службы."""
    if not hosts_to_restart:
        return
        
    results = []
    with ThreadPoolExecutor(max_workers=FLOW) as executor:
        future_to_host = {
            executor.submit(_execute_restart, host): host
            for host in hosts_to_restart
        }
        for future in as_completed(future_to_host):
            try:
                results.extend(future.result())
            except Exception:
                pass
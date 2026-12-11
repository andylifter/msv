import paramiko
from datetime import datetime
from database import log_cleanup 
from concurrent.futures import ThreadPoolExecutor, as_completed


FLOW = 10                    
AUTO_CLEAN_LIMIT = 89 # порог заполнения корня, %
SUDO_COMMANDS = [
    "sudo -S -p '' find /var/log -type f -name '*.gz' -delete",
    "sudo -S -p '' find /var/log -type f -name '*.log.*' -delete",
    "sudo -S -p '' rm -rf /var/log/journal/*",
    "sudo -S -p '' rm -rf /var/log/epp-agent/ossec/alerts/*",
    "sudo -S -p '' rm -f /var/log/epp-agent/*.log",
    "sudo -S -p '' rm -f /parsec/log/astra/events.*",
    "sudo -S -p '' find /var/log -type f -name '*.log*' -exec truncate -s 0 {} \\;",
    "sudo -S -p '' flock -n /tmp/auto-cleaner-logrotate.lock -c 'logrotate -f /etc/logrotate.conf' || true",
]

def _execute_commands_on_host(host_data):

    hostname = host_data['hostname']
    username = host_data['username']
    password = host_data['password']
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    local_results = []
    try:
        client.connect(hostname, username=username, password=password, timeout=15)
        for command in SUDO_COMMANDS:
            try:
                stdin, stdout, stderr = client.exec_command(command, timeout=40)
                stdin.write(password + '\n')
                stdin.flush()
                output = stdout.read().decode(errors='replace')
                error = stderr.read().decode(errors='replace')
                exit_code = stdout.channel.recv_exit_status()

                local_results.append({
                    'hostname': hostname,
                    'command': command,
                    'output': output,
                    'error': error if exit_code != 0 else '',
                    'exit_code': exit_code,
                })
            except Exception as e:
                local_results.append({
                    'hostname': hostname,
                    'command': command,
                    'output': '',
                    'error': str(e),
                    'exit_code': -1,
                })
        return local_results
    except Exception as e:
        return [{
            'hostname': hostname,
            'command': None,
            'output': '',
            'error': str(e),
            'exit_code': -1,
        }]
    finally:
        client.close()

def _run_cleaner(hosts):

    results = []
    with ThreadPoolExecutor(FLOW) as executor:
        future_to_host = {
            executor.submit(_execute_commands_on_host, host): host
            for host in hosts
        }
        for future in as_completed(future_to_host):
            try:
                results.extend(future.result())
            except Exception as e:
                host = future_to_host[future]
                results.append({
                    'hostname': host['hostname'],
                    'command': None,
                    'output': '',
                    'error': str(e),
                    'exit_code': -1,
                })
    return results

def maybe_clean_hosts(hosts_to_clean):    
    if not hosts_to_clean:
        return
    
    timestamp = datetime.now().strftime('%d-%m-%Y %H:%M:%S')
    
    # Теперь все уведомления пишутся в консоль сервера (Docker logs)
    print(f"[{timestamp}] ⚠️ Автонастройка: {len(hosts_to_clean)} хост(ов) с заполнением > {AUTO_CLEAN_LIMIT}%")
    for h in hosts_to_clean:
        print(f"🧹 {h.get('host_name', h['hostname'])} * {h['hostname']} * {h.get('percent', '?')}%")

    try:
        results = _run_cleaner(hosts_to_clean)
    except Exception as e:
        print(f"❌ Автоочистка прервана: {e}")
        return

    errors = [r for r in results if r.get('error')]
    
    # --- ЗАПИСЬ В БАЗУ ДАННЫХ ОБ ОЧИСТКЕ ---
    for h in hosts_to_clean:
        success = not any(err['hostname'] == h['hostname'] for err in errors)
        host_errs = len([err for err in errors if err['hostname'] == h['hostname']])
        log_cleanup(
            ip=h['hostname'], 
            hostname=h.get('host_name', 'unknown'), 
            disk_before=h.get('percent', 0), 
            success=success, 
            errors_count=host_errs
        )
    # ---------------------------------------

    for r in errors[:20]:
        print(f"❌ {r.get('host_name', r['hostname'])} * {r['hostname']}: {r['error'][:300]}")
    
    print(f"✅ Автонастройка завершена: хостов {len(hosts_to_clean)}, команд {len(results)}, ошибок {len(errors)}")
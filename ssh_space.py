import re
import time
import base64
import paramiko
from content import get_host_list
from threading import Lock, Thread
from security_cleaner import maybe_restart_security_services
from concurrent.futures import ThreadPoolExecutor, as_completed
from log_cleaner import AUTO_CLEAN_LIMIT, maybe_clean_hosts, _run_cleaner
from database import log_incident, log_disk_trend, log_ram_trend, log_cleanup

LIMIT = 85
LOAD = 1.5
IOWAIT_LIMIT = 10.0
MAX_WORKERS = 20
MASS_CLEAN_THRESHOLD = 20 # если disk_list больше — ротация всех хостов

ssh_lock = Lock()

ssh_results = {
    "disks": [],
    "la": [],
    "errors": []
}

hosts_to_clean = []
hosts_to_clean_lock = Lock()

_active_clean_ips = set()
_active_clean_lock = Lock()

_mass_clean_running = False # флаг массовая очистка

_last_disk_usage = {}
_last_ram_usage = {}
_la_alert_state = {}
_iowait_alert_state = {}
_sec_fd_state = {} # Словарь для отслеживания статусов FD служб безопасности

REMOTE_SCRIPT = f"""
hostname
uptime
nproc
top -b -n 3 -d 1 -w 512 -o %CPU | awk '/^top -/{{n++}} n==3' | grep -E '^\\s*[0-9]+' | grep -v -E 'systemd|epp_super|\\btop\\b|\\bsudo\\b' | head -3
echo "---IOWAIT---"
vmstat 1 5 | tail -1 | awk '{{print $16}}'
echo "---DSTATE---"
ps -eo comm,stat --no-headers | awk '$2 ~ /^D/ {{print $1}}' | sort | uniq -c | sort -rn | head -3
echo "---RAM---"
free | awk '/Mem:/ {{printf "%.0f", $3/$2 * 100}}'
echo "---DISK---"
df -h / | awk 'NR==2 {{print $5}}'
echo "---SEC_FD---"
for unit in epp_supervisor.service epp_bash_monitor.service klnagent.service kesl.service; do
    cgroup_dir="/sys/fs/cgroup/system.slice/$unit"
    if [ ! -d "$cgroup_dir" ]; then cgroup_dir="/sys/fs/cgroup/systemd/system.slice/$unit"; fi
    if [ -d "$cgroup_dir" ] && [ -f "$cgroup_dir/cgroup.procs" ]; then
        total_fd=0; min_limit=999999999; found_limit=0
        while read pid; do
            if [ -d "/proc/$pid/fd" ]; then
                c=$(ls -1 "/proc/$pid/fd" 2>/dev/null | wc -l)
                total_fd=$((total_fd + c))
                l=$(grep "Max open files" "/proc/$pid/limits" 2>/dev/null | awk '{{print $4}}')
                if [ -n "$l" ] && [ "$l" != "unlimited" ] && [ "$l" -gt 0 ] && [ "$l" -lt "$min_limit" ]; then
                    min_limit=$l; found_limit=1
                fi
            fi
        done < "$cgroup_dir/cgroup.procs"
        if [ "$found_limit" -eq 1 ] && [ "$min_limit" -gt 0 ]; then
            echo "$unit $total_fd $min_limit $(( total_fd * 100 / min_limit ))"
        fi
    fi
done
echo "---IO---"
usage=$(df -h / | awk 'NR==2 {{print $5}}' | tr -d "%")
if [ "$usage" -ge {AUTO_CLEAN_LIMIT} ]; then
    for p in /proc/[0-9]*/io; do
      if [ -f "$p" ]; then
        pid=$(echo "$p" | cut -d/ -f3)
        w=$(grep write_bytes "$p" | cut -d" " -f2)
        if [ -n "$w" ]; then echo "$pid $w"; fi
      fi
    done > /tmp/io1
    sleep 1
    for p in /proc/[0-9]*/io; do
      if [ -f "$p" ]; then
        pid=$(echo "$p" | cut -d/ -f3)
        w=$(grep write_bytes "$p" | cut -d" " -f2)
        if [ -n "$w" ]; then echo "$pid $w"; fi
      fi
    done > /tmp/io2
    awk 'NR==FNR{{a[$1]=$2;next}} {{if ($1 in a) {{diff=$2-a[$1]; if(diff > 0) print diff, $1}}}}' /tmp/io1 /tmp/io2 | sort -rn | head -2 | while read bytes pid; do
      name=$(cat /proc/$pid/comm 2>/dev/null || echo "unknown")
      echo "$bytes Байт/сек - $name"
    done
    rm -f /tmp/io1 /tmp/io2
else
    echo "NO_IO_CHECK"
fi
"""

B64_SCRIPT = base64.b64encode(REMOTE_SCRIPT.encode('utf-8')).decode('utf-8')
SSH_COMMAND = f"sudo -S -p '' sh -c 'echo \"{B64_SCRIPT}\" | base64 -d | bash'"


def ssh_execute(host_data, command):
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        client.connect(host_data['hostname'], username=host_data['username'],
                       password=host_data['password'], timeout=10)
        stdin, stdout, stderr = client.exec_command(command, timeout=60)
        stdin.write(host_data['password'] + '\n')
        stdin.flush()
        out = stdout.read().decode()
        err = stderr.read().decode()
        return out, err
    except Exception as e:
        return None, str(e)
    finally:
        client.close()


def check_host(host_data):
    out, err = ssh_execute(host_data, SSH_COMMAND)
    if err and not out:
        return (None, None, {"ip": host_data['hostname'], "error": err})

    if not out:
        return (None, None, {"ip": host_data['hostname'], "error": "empty response from host"})

    try:
        header_part, rest = out.split('---IOWAIT---')
        iowait_part, rest = rest.split('---DSTATE---')
        dstate_part, rest = rest.split('---RAM---')
        ram_part, rest = rest.split('---DISK---')
        disk_part, rest = rest.split('---SEC_FD---')
        sec_fd_part, io_part = rest.split('---IO---')
    except ValueError as e:
        return (None, None, {"ip": host_data['hostname'], "error": f"parse error: {e}"})

    host_name = header_part.strip().split('\n')[0].strip()
    hostname_ip = host_data['hostname']
    
    try:
        iowait_val = float(iowait_part.strip() or 0)
    except ValueError:
        iowait_val = 0.0

    # --- ПАРСИНГ TOP ПРОЦЕССОВ ---
    header_lines = header_part.strip().split('\n')
    cores = 1
    top_procs = []
    culprits_str = ""
    
    try:
        cores = int(header_lines[2].strip())
        for line in header_lines[3:]:
            parts = line.split()
            if len(parts) >= 12:
                try:
                    cpu = float(parts[8].replace(',', '.'))
                    name = ' '.join(parts[11:])
                    top_procs.append({"name": name, "cpu": cpu})
                except (ValueError, IndexError):
                    pass
        
        if top_procs:
            culprits_str = " | Виновники: " + ", ".join([f"{p['name']} ({p['cpu']}%)" for p in top_procs])
    except Exception:
        pass

    # --- ЛОГИКА RAM ---
    try:
        ram_usage = int(ram_part.strip())
        prev_ram = _last_ram_usage.get(hostname_ip)
        if prev_ram is None or abs(prev_ram - ram_usage) >= 2 or ram_usage > 90:
            log_ram_trend(hostname_ip, host_name, ram_usage)
            _last_ram_usage[hostname_ip] = ram_usage
    except ValueError:
        pass

    # --- ЛОГИКА ДИСКОВ ---
    disk_data = None
    try:
        usage_str = disk_part.strip().replace('%', '')
        usage = int(usage_str)

        if usage > LIMIT:
            prev_usage = _last_disk_usage.get(hostname_ip)
            if prev_usage is None or prev_usage != usage:
                log_disk_trend(hostname_ip, host_name, usage)
                _last_disk_usage[hostname_ip] = usage
        else:
            _last_disk_usage.pop(hostname_ip, None)
        
        if usage > LIMIT:
            io_list = []
            io_text = io_part.strip()
            if io_text and io_text != "NO_IO_CHECK":
                for line in io_text.split('\n'):
                    if "Байт/сек" in line:
                        try:
                            parts = line.split(' ')
                            bps = int(parts[0])
                            proc_name = parts[3]
                            mb = round(bps / (1024 * 1024), 1)
                            io_list.append({"name": proc_name, "mb": mb})
                        except Exception:
                            pass

            disk_data = {
                "host_name": host_name,
                "ip": hostname_ip,
                "usage": usage,
                "io": io_list,
                "io_checked": usage >= AUTO_CLEAN_LIMIT
            }
            
            if usage > AUTO_CLEAN_LIMIT:
                with hosts_to_clean_lock:
                    if not any(h['hostname'] == hostname_ip and h.get('action') == 'clean_disk' for h in hosts_to_clean):
                        hosts_to_clean.append({
                            **host_data,
                            'percent': usage,
                            'host_name': host_name,
                            'action': 'clean_disk' # Пометка для очистки диска
                        })
    except ValueError:
        pass

    # --- ЛОГИКА IOWAIT ---
    is_iowait_high = iowait_val > IOWAIT_LIMIT
    prev_iowait_state = _iowait_alert_state.get(hostname_ip, 'ok')
    
    if is_iowait_high and prev_iowait_state == 'ok':
        log_incident(hostname_ip, 'iowait_high', f"iowait: {iowait_val}%, Host: {host_name}{culprits_str}")
        _iowait_alert_state[hostname_ip] = 'high'
    elif not is_iowait_high and prev_iowait_state == 'high':
        log_incident(hostname_ip, 'iowait_ok', f"iowait: {iowait_val}%, Host: {host_name}")
        _iowait_alert_state[hostname_ip] = 'ok'

    # --- ЛОГИКА LA ---
    la_data = None
    try:
        uptime_line = header_lines[1]
        
        m = re.search(r'load average:\s*([\d.,]+),\s*([\d.,]+),\s*([\d.,]+)', uptime_line)
        if m:
            la1 = float(m.group(1).replace(',', '.'))
            is_high = la1 > (cores * LOAD)
            
            prev_state = _la_alert_state.get(hostname_ip, 'ok')
            if is_high and prev_state == 'ok':                
                log_incident(hostname_ip, 'la_high', f"LA: {la1}, Cores: {cores}, iowait: {iowait_val}%, Host: {host_name}{culprits_str}")
                _la_alert_state[hostname_ip] = 'high'
            elif not is_high and prev_state == 'high':
                log_incident(hostname_ip, 'la_ok', f"LA: {la1}, Host: {host_name}")
                _la_alert_state[hostname_ip] = 'ok'

            if is_high:
                dstate_procs = []
                dstate_str = dstate_part.strip()
                if dstate_str:
                    for dl in dstate_str.split('\n'):
                        parts = dl.split()
                        if len(parts) >= 2:
                            dstate_procs.append({"name": parts[1], "count": parts[0]})
                
                la_data = {
                    "host_name": host_name,
                    "ip": hostname_ip,
                    "la": la1,
                    "cores": cores,
                    "procs": top_procs,
                    "iowait": iowait_val,
                    "dstate": dstate_procs
                }
    except Exception:
        pass

    # --- ЛОГИКА БЕЗОПАСНОСТИ (SEC_FD) ---
    SEC_FD_WARN = 60   # Предупреждение
    SEC_FD_CRIT = 85   # Критический порог (нужен рестарт)
    
    services_to_restart_for_this_host = []
    sec_fd_text = sec_fd_part.strip()
    max_fd_for_restart = 0 # <--- ИСПРАВЛЕНИЕ: Переменная для хранения максимального FD
    
    if sec_fd_text:
        for line in sec_fd_text.split('\n'):
            parts = line.split()
            if len(parts) == 4:
                unit, fd_count, fd_limit, fd_pct = parts[0], int(parts[1]), int(parts[2]), int(parts[3])
                state_key = f"{hostname_ip}:{unit}"
                prev_state = _sec_fd_state.get(state_key, 'ok')
                
                if fd_pct >= SEC_FD_CRIT and prev_state != 'crit':
                    log_incident(hostname_ip, 'sec_fd_crit', f"{unit}: {fd_count}/{fd_limit} FD ({fd_pct}%), Host: {host_name}")
                    _sec_fd_state[state_key] = 'crit'
                    services_to_restart_for_this_host.append(unit)
                    max_fd_for_restart = max(max_fd_for_restart, fd_count) # <--- ИСПРАВЛЕНИЕ: Запоминаем максимум
                elif fd_pct >= SEC_FD_WARN and prev_state == 'ok':
                    log_incident(hostname_ip, 'sec_fd_warn', f"{unit}: {fd_count}/{fd_limit} FD ({fd_pct}%), Host: {host_name}")
                    _sec_fd_state[state_key] = 'warn'
                elif fd_pct < SEC_FD_WARN and prev_state != 'ok':
                    log_incident(hostname_ip, 'sec_fd_ok', f"{unit}: {fd_count}/{fd_limit} FD ({fd_pct}%), Host: {host_name}")
                    _sec_fd_state[state_key] = 'ok'
    
    if services_to_restart_for_this_host:
        with hosts_to_clean_lock:
            if not any(h['hostname'] == hostname_ip and h.get('action') == 'restart_security' for h in hosts_to_clean):
                hosts_to_clean.append({
                    **host_data,
                    'host_name': host_name,
                    'services': services_to_restart_for_this_host,
                    'fd_before': max_fd_for_restart, # <--- ИСПРАВЛЕНИЕ: Передаем максимум
                    'action': 'restart_security' # Пометка для рестарта служб
                })

    return (disk_data, la_data, None)


def _run_cleanup_and_release(hosts):
    try:
        maybe_clean_hosts(hosts)
    finally:
        with _active_clean_lock:
            for h in hosts:
                _active_clean_ips.discard(h['hostname'])


def _run_restart_and_release(hosts):
    try:
        maybe_restart_security_services(hosts)
    finally:
        with _active_clean_lock:
            for h in hosts:
                _active_clean_ips.discard(h['hostname'])


# --- МАССОВАЯ ОЧИСТКА ---
def _run_mass_clean(hosts, disk_count):
    global _mass_clean_running
    error_count = 0
    try:
        results = _run_cleaner(hosts)
        error_count = len(set(r['hostname'] for r in results if r.get('error')))
    except Exception:
        error_count = len(hosts)
    finally:
        _mass_clean_running = False

    log_cleanup(
        ip='MASS_CLEAN',
        hostname=f'Все хосты ({len(hosts)})',
        disk_before=disk_count,
        success=(error_count == 0),
        errors_count=error_count,
    )


def check_combined_status():
    # --- ЧИТАЕМ СВЕЖИЙ СПИСОК ИЗ JSON ---
    current_hosts = get_host_list()
    if not current_hosts:
        return {
            "disks": [],
            "la": [],
            "errors": [{"ip": "System", "error": "Список хостов пуст (проверьте hosts_config.json)"}]
        }

    disk_list, la_list, errors_list = [], [], []

    with hosts_to_clean_lock:
        hosts_to_clean.clear()

    try:
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            futures = {executor.submit(check_host, host): host for host in current_hosts}
            for future in as_completed(futures):
                d_msg, l_msg, e_msg = future.result()
                if d_msg: disk_list.append(d_msg)
                if l_msg: la_list.append(l_msg)
                if e_msg: errors_list.append(e_msg)
    except RuntimeError as e:
        print(f"Пропускаем проверку SSH из-за перезагрузки: {e}")
        with ssh_lock:
            if ssh_results["disks"] or ssh_results["la"] or ssh_results["errors"]:
                return ssh_results
            return {"disks": [], "la": [], "errors": [{"ip": "System", "error": "Перезагрузка"}]}
    except Exception as e:
        print(f"Ошибка в check_combined_status: {e}")
        return {"disks": [], "la": [], "errors": [{"ip": "System", "error": str(e)}]}

    disk_list.sort(key=lambda x: -x["usage"])
    la_list.sort(key=lambda x: -x["la"])

    # --- ТРИГГЕР МАССОВОЙ ОЧИСТКИ ---
    if len(disk_list) > MASS_CLEAN_THRESHOLD:
        _mass_clean_running = True
        Thread(
            target=_run_mass_clean,
            args=(list(current_hosts), len(disk_list)),
            daemon=True
        ).start()

    with hosts_to_clean_lock:
        to_clean = list(hosts_to_clean)
        hosts_to_clean.clear()

    with _active_clean_lock:
        free_hosts = [h for h in to_clean if h['hostname'] not in _active_clean_ips]
        
        disk_clean_hosts = [h for h in free_hosts if h.get('action') == 'clean_disk']
        sec_restart_hosts = [h for h in free_hosts if h.get('action') == 'restart_security']

        if disk_clean_hosts or sec_restart_hosts:
            for h in free_hosts:
                _active_clean_ips.add(h['hostname'])
            
            if disk_clean_hosts:
                Thread(target=_run_cleanup_and_release, args=(disk_clean_hosts,), daemon=True).start()
            if sec_restart_hosts:
                Thread(target=_run_restart_and_release, args=(sec_restart_hosts,), daemon=True).start()

    return {
        "disks": disk_list,
        "la": la_list,
        "errors": errors_list
    }


def background_ssh_checker():
    while True:
        try:
            # Пока идёт массовая очистка — новый цикл не запускаем
            if _mass_clean_running:
                time.sleep(80)
                continue

            results = check_combined_status()
            with ssh_lock:
                ssh_results["disks"] = results["disks"]
                ssh_results["la"] = results["la"]
                ssh_results["errors"] = results["errors"]
        except RuntimeError:
            break
        except Exception as e:
            print(f"Ошибка в background_ssh_checker: {e}")
        time.sleep(80)
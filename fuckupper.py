import time
import urllib3
import requests
from threading import Lock
from datetime import datetime
from content import fuck_url, headers
from concurrent.futures import ThreadPoolExecutor, as_completed
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

chat_lock = Lock()
fuckupper_messages = []
MAX_WORKERS = 10

def check_single_url(url):
    timestamp_date = datetime.now().strftime("%d-%m-%Y")
    timestamp_time = datetime.now().strftime("%H : %M : %S")
    link = f'<a href="{url}" target="_blank" style="color: #ffae6b; text-decoration: underline;">{url}</a>'
    try:
        r = requests.get(url, headers=headers, verify=False, timeout=15)
        if r.status_code not in (200, 401):
            return f"{timestamp_date} [<span style=\"color: #FF474C;\">{timestamp_time}</span>]  Вэб интерфейс не доступен ❌ {link} (Status_code: {r.status_code})"
    except Exception as err:
        error_msg = str(err)
        return f"{timestamp_date} [<span style=\"color: #FF474C;\">{timestamp_time}</span>] Ошибка при проверке {link}: {error_msg}"
    return None

def check_fuckupper_urls():
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = [executor.submit(check_single_url, url) for url in fuck_url]
        for future in as_completed(futures):
            msg = future.result()
            if msg is not None:
                with chat_lock:
                    fuckupper_messages.append(msg)
                    if len(fuckupper_messages) > 100:
                        fuckupper_messages.pop(0)

def background_fuckupper_checker():
    while True:
        try:
            check_fuckupper_urls()
        except Exception as e:
            print(f"Ошибка в фоновом цикле fuckupper: {e}")
        time.sleep(60)


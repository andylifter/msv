import time
import urllib3
import requests
from threading import Lock
from bs4 import BeautifulSoup
from datetime import datetime
from content import headers, urls
from database import log_incident, log_url_performance
from concurrent.futures import ThreadPoolExecutor, as_completed
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

lock = Lock()
cached_results = []
MAX_WORKERS = 10

_url_status = {}

def check_url(url):
    result = {
        'url': url,
        'status': 'error',
        'status_code': None,
        'title': None,        
        'timestamp': datetime.now().strftime('%d-%m-%Y %H:%M:%S')        
    }
    
    start_time = time.time()
    try:
        r = requests.get(url, headers=headers, verify=False, timeout=12)
        res_time_ms = int((time.time() - start_time) * 1000)
        
        # Пишем скорость ответа в базу
        log_url_performance(url, res_time_ms)
        
        result['status_code'] = r.status_code

        if r.status_code == 401:
            result['status'] = 'ok'
            return result

        if r.status_code != 200:
            result['status'] = 'forbidden'
            return result

        content_type = r.headers.get('content-type', '').lower()
        if 'text/html' not in content_type:
            result['status'] = 'ok'
            return result

        soup = BeautifulSoup(r.content, 'html.parser')
        title_tag = soup.title
        if title_tag:
            title_text = title_tag.get_text(strip=True)
            if title_text and '403 Forbidden' not in title_text:
                result['status'] = 'ok'
                result['title'] = title_text
            else:
                result['status'] = 'forbidden'
        else:
            result['status'] = 'no-title'
    except Exception as e:
        result['error'] = str(e)
    return result

def check_all_urls():
    global _url_status 
    results = [None] * len(urls)
    
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        future_to_index = {
            executor.submit(check_url, url): idx
            for idx, url in enumerate(urls)
        }
        for future in as_completed(future_to_index):
            idx = future_to_index[future]
            url = urls[idx] 
            res = future.result()
            results[idx] = res
            
            # --- ЛОГИКА ЗАПИСИ В БАЗУ ---
            current_status = res['status']
            is_ok = (current_status == 'ok')
            
            prev_status = _url_status.get(url, 'ok')
            
            if not is_ok and prev_status == 'ok':
                # Сайт упал
                details = f"Code: {res['status_code']}. Error: {res.get('error', '')}"
                log_incident(url, 'url_down', details)
                
            elif is_ok and prev_status != 'ok':
                # Сайт восстановился
                log_incident(url, 'url_up', "")
            
            # Обновляем статус в памяти
            _url_status[url] = current_status
            # ----------------------------
            
    return results

def background_checker(shared_results):
    while True:
        time.sleep(60)
        try:
            with lock:
                shared_results[:] = check_all_urls()
            print(f"[{datetime.now().strftime('%d-%m-%Y %H:%M:%S')}] Проверка завершена.")
        except Exception as e:
            print(f"Ошибка: {e}")
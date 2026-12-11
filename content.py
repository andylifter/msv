import json
import os

headers = {
    "Accept-Language": "ru-RU,ru;q=0.8,en-US;q=0.5,en;q=0.3",
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
}

# Список URL для мониторинга доступности.
# Замените example.com на реальные адреса ваших сервисов.
urls = [
    'https://ya.ru'
    # 'https://example.com/',
    # 'https://example.com/check/',
    # 'https://example.com/service1-urm/',
    # 'https://example.com/service2-urm/',
    # 'https://example.com/service3-urm/',
    # 'https://example.com/service4-urm/',
    # 'https://example.com/lk/',
    # 'https://example.com/lk2',
    # 'https://example.com/service5-urm/',
    # 'https://example.com/admin',
    # 'https://example.com/admin2',
]

# Список URL для ленты алертов (fuckupper).
# Обычно это подмножество urls — самые критичные сервисы.
fuck_url = [
    'https://example.com/',
    'https://example.com/check/',
    'https://example.com/service1-urm/',
    'https://example.com/service2-urm/',
    'https://example.com/service3-urm/',
    'https://example.com/service4-urm/',
    'https://example.com/lk/',
]

# --- БЕЗОПАСНАЯ ЗАГРУЗКА ХОСТОВ ИЗ JSON ---
CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'hosts_config.json')

def get_host_list():
    """Читает актуальный список хостов из JSON при каждом вызове."""
    try:
        with open(CONFIG_PATH, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return []
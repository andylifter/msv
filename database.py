import sqlite3
import threading
from datetime import datetime

DB_NAME = "monitoring.db"
db_lock = threading.Lock()

def get_connection():
    """Создаёт подключение к БД с поддержкой многопоточности."""
    conn = sqlite3.connect(DB_NAME, check_same_thread=False, timeout=15)
    conn.execute('PRAGMA journal_mode=WAL;') # Режим Write-Ahead Logging
    return conn

def init_db():
    """Создаёт таблицы, если их ещё нет."""
    with db_lock:
        conn = get_connection()
        cursor = conn.cursor()
        
        # 1. Таблица инцидентов (упал сайт, скакнул LA)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS incidents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                target TEXT,
                type TEXT,
                details TEXT,
                timestamp DATETIME
            )
        """)
        
        # 2. Таблица трендов дисков (пишем только при изменении)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS disk_trends (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ip TEXT,
                hostname TEXT,
                usage_percent INTEGER,
                timestamp DATETIME
            )
        """)
        
        # 3. Таблица очисток логов
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS cleanup_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ip TEXT,
                hostname TEXT,
                disk_before INTEGER,
                success INTEGER,
                errors_count INTEGER,
                timestamp DATETIME
            )
        """)

        # 4. Таблица трендов оперативной памяти
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS ram_trends (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ip TEXT,
                hostname TEXT,
                usage_percent INTEGER,
                timestamp DATETIME
            )
        """)

        # 5. Таблица производительности URL (время ответа)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS url_performance (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                url TEXT,
                response_time_ms INTEGER,
                timestamp DATETIME
            )
        """)

        # 6. Таблица перезапусков служб безопасности
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS security_restarts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ip TEXT,
                hostname TEXT,
                service TEXT,
                fd_before INTEGER,
                success INTEGER,
                timestamp DATETIME
            )
        """)
        conn.commit()
        conn.close()           

# --- Функции для записи данных ---
def log_incident(target, inc_type, details=""):
    """Логирование события (url_down, url_up, la_high, la_ok)."""
    now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    with db_lock:
        conn = get_connection()
        conn.execute(
            "INSERT INTO incidents (target, type, details, timestamp) VALUES (?, ?, ?, ?)",
            (target, inc_type, details, now)
        )
        conn.commit()
        conn.close()

def log_disk_trend(ip, hostname, usage):
    """Логирование изменения заполнения диска."""
    now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    with db_lock:
        conn = get_connection()
        conn.execute(
            "INSERT INTO disk_trends (ip, hostname, usage_percent, timestamp) VALUES (?, ?, ?, ?)",
            (ip, hostname, usage, now)
        )
        conn.commit()
        conn.close()

def log_ram_trend(ip, hostname, usage):
    """Логирование изменения заполнения RAM."""
    now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    with db_lock:
        conn = get_connection()
        conn.execute(
            "INSERT INTO ram_trends (ip, hostname, usage_percent, timestamp) VALUES (?, ?, ?, ?)",
            (ip, hostname, usage, now)
        )
        conn.commit()
        conn.close()

def log_url_performance(url, response_time_ms):
    """Логирование времени ответа сайта."""
    now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    with db_lock:
        conn = get_connection()
        conn.execute(
            "INSERT INTO url_performance (url, response_time_ms, timestamp) VALUES (?, ?, ?)",
            (url, response_time_ms, now)
        )
        conn.commit()
        conn.close()

def log_cleanup(ip, hostname, disk_before, success, errors_count):
    """Логирование факта автоочистки."""
    now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    with db_lock:
        conn = get_connection()
        conn.execute(
            "INSERT INTO cleanup_logs (ip, hostname, disk_before, success, errors_count, timestamp) VALUES (?, ?, ?, ?, ?, ?)",
            (ip, hostname, disk_before, int(success), errors_count, now)
        )
        conn.commit()
        conn.close()

def log_security_restart(ip, hostname, service, fd_before, success):
    """Логирование факта перезапуска службы безопасности."""
    now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    with db_lock:
        conn = get_connection()
        conn.execute(
            "INSERT INTO security_restarts (ip, hostname, service, fd_before, success, timestamp) VALUES (?, ?, ?, ?, ?, ?)",
            (ip, hostname, service, fd_before, int(success), now)
        )
        conn.commit()
        conn.close()
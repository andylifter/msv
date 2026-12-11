import sqlite3
import numpy as np
import pandas as pd
from database import DB_NAME
from datetime import datetime


def format_dt(ts):
    """Вспомогательная функция для форматирования дат из БД в читаемый вид (дд-мм-гггг чч:мм:сс)."""
    if not ts: return ts
    try:
        dt = datetime.strptime(ts, '%Y-%m-%d %H:%M:%S')            
        return dt.strftime('%d-%m-%Y %H:%M:%S')
    except:
        return ts


def get_analytics_data():
    """Собирает данные из БД для таблиц на странице /analytics и считает общее количество записей по каждой таблице."""
    conn = sqlite3.connect(DB_NAME, timeout=5)
    conn.row_factory = sqlite3.Row  # чтобы строки можно было превращать в словари
    cursor = conn.cursor()
    
    # --- СЧИТАЕМ ОБЩЕЕ КОЛИЧЕСТВО ЗАПИСЕЙ В КАЖДОЙ ТАБЛИЦЕ ---
    cursor.execute("SELECT COUNT(*) FROM incidents")
    total_incidents = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM disk_trends")
    total_disk_trends = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM ram_trends")
    total_ram_trends = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM url_performance")
    total_url_performance = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM cleanup_logs")
    total_cleanup_logs = cursor.fetchone()[0]

    # НОВОЕ: считаем записи о перезапусках служб безопасности
    cursor.execute("SELECT COUNT(*) FROM security_restarts")
    total_security_restarts = cursor.fetchone()[0]

    # --- БЕРЁМ ПОСЛЕДНИЕ 100 ЗАПИСЕЙ ИЗ КАЖДОЙ ТАБЛИЦЫ (свежие — сверху) ---
    cursor.execute("SELECT * FROM incidents ORDER BY id DESC LIMIT 100")
    incidents = [dict(row) for row in cursor.fetchall()]
    
    cursor.execute("SELECT * FROM disk_trends ORDER BY id DESC LIMIT 100")
    disk_trends = [dict(row) for row in cursor.fetchall()]

    cursor.execute("SELECT * FROM ram_trends ORDER BY id DESC LIMIT 100")
    ram_trends = [dict(row) for row in cursor.fetchall()]

    cursor.execute("SELECT * FROM url_performance ORDER BY id DESC LIMIT 100")
    url_performance = [dict(row) for row in cursor.fetchall()]
    
    cursor.execute("SELECT * FROM cleanup_logs ORDER BY id DESC LIMIT 100")
    cleanup_logs = [dict(row) for row in cursor.fetchall()]

    # НОВОЕ: последние 100 записей о перезапусках служб безопасности
    cursor.execute("SELECT * FROM security_restarts ORDER BY id DESC LIMIT 100")
    security_restarts = [dict(row) for row in cursor.fetchall()]
    
    conn.close()

    # Форматируем время у всех записей (включая новый список security_restarts)
    for lst in [incidents, disk_trends, ram_trends, url_performance, cleanup_logs, security_restarts]:
        for item in lst:
            item['timestamp'] = format_dt(item['timestamp'])
            
    # Возвращаем всё в шаблон analytics.html
    return {
        "incidents": incidents,
        "disk_trends": disk_trends,
        "ram_trends": ram_trends,
        "url_performance": url_performance,
        "cleanup_logs": cleanup_logs,
        "security_restarts": security_restarts,           # НОВОЕ: список событий рестарта
        "total_incidents": total_incidents,
        "total_disk_trends": total_disk_trends,
        "total_ram_trends": total_ram_trends,
        "total_url_performance": total_url_performance,
        "total_cleanup_logs": total_cleanup_logs,
        "total_security_restarts": total_security_restarts  # НОВОЕ: общее количество рестартов
    }


def get_disk_chart_data():
    """Генерирует данные для графика дисков за 30 дней и строит прогноз заполнения (линейная регрессия)."""
    conn = sqlite3.connect(DB_NAME, timeout=5)
    query = """
        SELECT ip, hostname, usage_percent, timestamp 
        FROM disk_trends 
        WHERE timestamp >= date('now', '-30 days')
        ORDER BY timestamp ASC
    """
    df = pd.read_sql_query(query, conn)
    conn.close()

    if df.empty:
        return {"labels": [], "datasets": [], "forecast": []}

    # Приводим timestamp к дате, чтобы группировать по дням
    df['timestamp'] = pd.to_datetime(df['timestamp'], format='%Y-%m-%d %H:%M:%S')
    df['date_obj'] = df['timestamp'].dt.date
    
    # Список всех уникальных дат (ось X) и словарь дата -> индекс
    all_dates = sorted(df['date_obj'].unique())
    date_strs = [d.strftime('%d-%m-%Y') for d in all_dates]
    date_to_idx = {d: i for i, d in enumerate(all_dates)}

    # --- ФИЛЬТРАЦИЯ ТОП-10 ХОСТОВ ---
    hosts = df.groupby('hostname')['usage_percent'].max().nlargest(10).index.tolist()
    # --------------------------------

    datasets = []
    forecast_data = []
    # Палитра цветов для 10 линий
    colors = ['#FF474C', '#4CAF50', '#2196F3', '#FF9800', '#9C27B0', '#00BCD4', '#E91E63', '#FF5722', '#795548', '#607D8B']

    for i, host in enumerate(hosts):
        host_df = df[df['hostname'] == host].copy()
        # Берём максимальное заполнение диска за каждый день
        daily_df = host_df.groupby('date_obj')['usage_percent'].max().reset_index()
        
        # Формируем массив данных по всем датам (None = нет данных)
        data_array = [None] * len(all_dates)
        for _, row in daily_df.iterrows():
            idx = date_to_idx[row['date_obj']]
            data_array[idx] = int(row['usage_percent'])

        datasets.append({
            "label": host,
            "data": data_array,
            "borderColor": colors[i % len(colors)],
            "backgroundColor": colors[i % len(colors)],
            "tension": 0.3,       # плавность линии
            "fill": False,        # без заливки под линией
            "spanGaps": True      # соединять разрывы в данных
        })

        # Прогноз для хоста: строим линейную регрессию, если есть минимум 2 дня данных
        if len(daily_df) >= 2:
            min_date = daily_df['date_obj'].min()
            daily_df['day_num'] = daily_df['date_obj'].apply(lambda x: (x - min_date).days)
            
            x = daily_df['day_num'].values
            y = daily_df['usage_percent'].values

            if len(set(x)) > 1:
                try:
                    # Коэффициенты линейной регрессии: y = slope*x + intercept
                    coeffs = np.polyfit(x, y, 1)
                    slope = coeffs[0]
                    intercept = coeffs[1]

                    if slope > 0:  # прогноз имеет смысл только при росте
                        days_to_100 = (100 - intercept) / slope
                        current_day = x[-1]
                        days_left = int(days_to_100 - current_day)

                        # Отсеиваем абсурдные прогнозы (> 1 года)
                        if 0 < days_left < 365:
                            forecast_data.append({
                                "hostname": host,
                                "current_usage": int(y[-1]),
                                "days_left": days_left
                            })
                except Exception as e:
                    print(f"Ошибка прогноза для {host}: {e}")

    # Сортируем прогнозы: самые "горящие" (мало дней) сверху
    forecast_data.sort(key=lambda item: item['days_left'])

    return {
        "labels": date_strs,
        "datasets": datasets,
        "forecast": forecast_data[:5]   # топ-5 самых критичных
    }


def get_ram_chart_data():
    """Генерирует данные для графика потребления RAM за 7 дней (максимум за день по каждому хосту)."""
    conn = sqlite3.connect(DB_NAME, timeout=5)
    query = """
        SELECT hostname, usage_percent, timestamp 
        FROM ram_trends 
        WHERE timestamp >= date('now', '-7 days')
        ORDER BY timestamp ASC
    """
    df = pd.read_sql_query(query, conn)
    conn.close()

    if df.empty:
        return {"labels": [], "datasets": []}

    # Группируем по дате (дд-мм-гггг)
    df['timestamp'] = pd.to_datetime(df['timestamp'], format='%Y-%m-%d %H:%M:%S')
    df['date'] = df['timestamp'].dt.strftime('%d-%m-%Y')

    # --- ФИЛЬТРАЦИЯ ТОП-10 ХОСТОВ ПО RAM ---
    hosts = df.groupby('hostname')['usage_percent'].max().nlargest(10).index.tolist()
    # ---------------------------------------

    datasets = []
    # Палитра цветов для 10 линий
    colors = ['#FF9800', '#2196F3', '#4CAF50', '#9C27B0', '#E91E63', '#00BCD4', '#FF5722', '#795548', '#607D8B', '#FFEB3B']

    for i, host in enumerate(hosts):
        host_df = df[df['hostname'] == host]
        # Берём пиковое значение RAM за день
        daily = host_df.groupby('date')['usage_percent'].max().reset_index()
        
        datasets.append({
            "label": host,
            "data": daily['usage_percent'].tolist(),
            "borderColor": colors[i % len(colors)],
            "tension": 0.3,
            "fill": False
        })

    return {
        "labels": df['date'].unique().tolist(),
        "datasets": datasets
    }


def get_url_chart_data():
    """Генерирует данные для графика скорости ответа сайтов за 7 дней (среднее за день по каждому URL)."""
    conn = sqlite3.connect(DB_NAME, timeout=5)
    query = """
        SELECT url, response_time_ms, timestamp 
        FROM url_performance 
        WHERE timestamp >= date('now', '-7 days')
        ORDER BY timestamp ASC
    """
    df = pd.read_sql_query(query, conn)
    conn.close()

    if df.empty:
        return {"labels": [], "datasets": []}

    df['timestamp'] = pd.to_datetime(df['timestamp'], format='%Y-%m-%d %H:%M:%S')
    df['date'] = df['timestamp'].dt.strftime('%d-%m-%Y')

    urls = df['url'].unique()
    datasets = []
    colors = ['#4CAF50', '#FF474C', '#2196F3', '#FF9800', '#9C27B0', '#00BCD4']

    for i, url in enumerate(urls):
        url_df = df[df['url'] == url]
        # Среднее время ответа за день, округлённое до целого
        daily = url_df.groupby('date')['response_time_ms'].mean().round(0).reset_index()
        
        # Короткое имя для легенды графика
        short_name = url.replace('https://', '').replace('http://', '').replace('/', '')
        
        datasets.append({
            "label": short_name,
            "data": daily['response_time_ms'].tolist(),
            "borderColor": colors[i % len(colors)],
            "tension": 0.4,
            "fill": False
        })

    return {
        "labels": df['date'].unique().tolist(),
        "datasets": datasets
    }
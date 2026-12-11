import sqlite3
import requests
import pandas as pd
from datetime import datetime, timedelta


DB_NAME = "monitoring.db"
OLLAMA_URL = "http://127.0.0.1:11434/api/chat"

def get_daily_summary():
    """Собирает данные за 1 неделю и форматирует их в удобный текст."""
    conn = sqlite3.connect(DB_NAME)
    time_limit = (datetime.now() - timedelta(days=7)).strftime('%Y-%m-%d %H:%M:%S')
    
    summary = {}

    # 1. Диски
    query_disks = f"""
        SELECT hostname, MAX(usage_percent) as max_usage, MIN(usage_percent) as min_usage 
        FROM disk_trends 
        WHERE timestamp >= '{time_limit}' 
        GROUP BY hostname 
        ORDER BY max_usage DESC LIMIT 15
    """
    df_disks = pd.read_sql_query(query_disks, conn)
    summary['disks'] = "\n".join([f"- {row['hostname']}: максимум {row['max_usage']}%, минимум {row['min_usage']}%" for _, row in df_disks.iterrows()])
    if not summary['disks']: summary['disks'] = "Нет критичных данных по дискам."

    # 2. Память
    query_ram = f"""
        SELECT hostname, MAX(usage_percent) as max_ram 
        FROM ram_trends 
        WHERE timestamp >= '{time_limit}' 
        GROUP BY hostname 
        ORDER BY max_ram DESC LIMIT 10
    """
    df_ram = pd.read_sql_query(query_ram, conn)
    summary['ram'] = "\n".join([f"- {row['hostname']}: пик потребления {row['max_ram']}%" for _, row in df_ram.iterrows()])
    if not summary['ram']: summary['ram'] = "Аномалий по памяти не зафиксировано."

    # 3. Инциденты (УМНАЯ ГРУППИРОВКА)
    query_incidents = f"""
        SELECT type, target, COUNT(*) as count 
        FROM incidents 
        WHERE timestamp >= '{time_limit}' 
        GROUP BY type, target 
        ORDER BY type, count DESC
    """
    df_inc = pd.read_sql_query(query_incidents, conn)
    inc_lines = []
    
    if not df_inc.empty:
        for inc_type, group in df_inc.groupby('type'):
            total_events = group['count'].sum()
            unique_targets = len(group)
            top_3 = group.head(3)
            top_str = ", ".join([f"{row['target']} ({row['count']} раз)" for _, row in top_3.iterrows()])
            inc_lines.append(f"- Событие [{inc_type}]: всего {total_events} раз(а) на {unique_targets} объектах. Главные виновники: {top_str}")
    
    summary['incidents'] = "\n".join(inc_lines) if inc_lines else "Инцидентов не зафиксировано."

    # 4. Скорость сайтов
    query_speed = f"""
        SELECT url, ROUND(AVG(response_time_ms), 0) as avg_speed, MAX(response_time_ms) as max_speed 
        FROM url_performance 
        WHERE timestamp >= '{time_limit}' 
        GROUP BY url 
        ORDER BY avg_speed DESC LIMIT 10
    """
    df_speed = pd.read_sql_query(query_speed, conn)
    summary['slow_sites'] = "\n".join([f"- {row['url']}: средняя {int(row['avg_speed'])} мс, максимальная {int(row['max_speed'])} мс" for _, row in df_speed.iterrows()])
    if not summary['slow_sites']: summary['slow_sites'] = "Данных по скорости нет."

    conn.close()
    return summary

def generate_ai_report():
    data = get_daily_summary()
    
    prompt = f"""
    Ты — ведущий инженер по надежности (SRE) и системный администратор с большим опытом. 
    Твоя задача — провести глубокий, исчерпывающий анализ инфраструктуры за последнюю неделю (7 дней) на основе предоставленных логов мониторинга.

    ВОТ ДАННЫЕ ИЗ СИСТЕМЫ МОНИТОРИНГА:

    📁 [ДИСКИ (Топ-15 самых заполненных, макс и мин значения)]:
    {data['disks']}

    🧠 [ОПЕРАТИВНАЯ ПАМЯТЬ (Топ-10)]:
    {data['ram']}

    🚨 [ИНЦИДЕНТЫ (Сгруппированные события)]:
    {data['incidents']}

    🌐 [ПРОИЗВОДИТЕЛЬНОСТЬ ВЕБ-СЕРВИСОВ (Топ-10 самых медленных)]:
    {data['slow_sites']}

    ИНСТРУКЦИЯ ПО НАПИСАНИЮ ОТЧЕТА:
    1. Резюме: Дай общую оценку состояния системы.
    2. Анализ дисков: Подробно опиши каждый хост, где диск > 85%. Если видишь, что минимум был низким, а максимум вырос — укажи это как тренд к заполнению.
    3. Анализ памяти: Какие хосты испытывают пиковую нагрузку? Есть ли риск OOM (Out of Memory)?
    4. Анализ инцидентов: Опиши общую картину. Не перечисляй все IP-адреса подряд. Если скачок LA или iowait был на нескольких хостах, просто напиши их общее количество и выдели 1-2 самых проблемных хоста из списка «Главные виновники».
    5. Анализ производительности: Перечисли сайты, которые отвечают медленнее 1000 мс (1 секунда). Порекомендуй, что с этим делать.
    6. План действий: Дай конкретный список задач для дежурного инженера на сегодня.

    Пиши отчет на русском языке. Будь конкретен, используй факты из данных. Структурируй текст с помощью заголовков и списков. 
    """

    print("Генерация отчета с помощью локального ИИ (Ollama)...")
    
    payload = {
        "model": "qwen2.5-coder:7b", # < --- AI model
        "messages": [
            {"role": "system", "content": "Ты — опытный SRE инженер. Ты пишешь только факты, основанные на предоставленных данных. Твой отчет должен быть профессиональным, глубоким и полезным."},
            {"role": "user", "content": prompt}
        ],
        "stream": False,
        "options": {
            "temperature": 0.2, 
            "num_predict": 8192
        }
    }

    try:
        response = requests.post(OLLAMA_URL, json=payload, timeout=3600)
        response.raise_for_status()
        result = response.json()
        report_text = result['message']['content']
    except Exception as e:
        error_msg = f"Ошибка при запросе к ИИ: {e}"
        print(error_msg)
        return error_msg 

# --- КОД ДЛЯ ФОРМИРОВАНИЯ ОТЧЁТА .txt ПО ВРЕМЕНИ В 4:00 --- #
    # date_str = datetime.now().strftime('%Y-%m-%d')
    # time_str = datetime.now().strftime('%H-%M')
    # filename = f"AI_Report_{date_str}_{time_str}.txt"
    
    # with open(filename, 'w', encoding='utf-8') as f:
    #     f.write(f"=== АНАЛИТИЧЕСКИЙ ОТЧЕТ СИСТЕМЫ МОНИТОРИНГА ===\n")
    #     f.write(f"Дата генерации: {date_str} в {time_str}\n")
    #     f.write(f"{'='*50}\n\n")
    #     f.write(report_text)
        
    # print(f"\n✅ Отчет успешно сохранен в файл: {filename}")
    # print("\n--- Текст отчета ---\n")
    # print(report_text)
    
    return report_text

if __name__ == "__main__":
    generate_ai_report()


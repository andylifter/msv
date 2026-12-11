// static/js/analytics.js

Chart.defaults.color = '#ffffff';

async function fetchData(url) {
    const res = await fetch(url);
    return await res.json();
}

const commonOptions = {
    responsive: true,
    maintainAspectRatio: false,
    interaction: { mode: 'nearest', intersect: false },
    
    plugins: { 
        legend: { 
            labels: { 
                color: '#ffffff', 
                font: { size: 16 }, // УВЕЛИЧИЛИ ШРИФТ ЛЕГЕНДЫ
                padding: 15        // ОТСТУПЫ МЕЖДУ НАЗВАНИЯМИ
            } 
        },
        tooltip: {
            bodyFont: {
                size: 15 // ШРИФТ ВНУТРИ ПОДСКАЗКИ (названия и цифры)
            },
            titleFont: {
                size: 16 // ШРИФТ ЗАГОЛОВКА ПОДСКАЗКИ (дата)
            }
        }
    },
    
    elements: {
        point: {
            radius: 0,        
            hitRadius: 10,    
            hoverRadius: 4    
        }
    },
    scales: {
        y: { grid: { color: 'rgba(255,255,255,0.1)' } },
        x: { grid: { display: false } }
    }
};

document.addEventListener("DOMContentLoaded", async () => {
    // --- ВОССТАНОВЛЕНИЕ ОТЧЕТА ИЗ ПАМЯТИ БРАУЗЕРА ПРИ F5 ---
    const savedReport = localStorage.getItem('last_ai_report');
    const reportAccordion = document.getElementById('ai-report-accordion');
    const reportText = document.getElementById('ai-report-text');

    if (savedReport) {
        // ВМЕСТО textContent ИСПОЛЬЗУЕМ innerHTML + ПАРСИМ MARKDOWN
        reportText.innerHTML = DOMPurify.sanitize(marked.parse(savedReport));
        reportAccordion.style.display = 'block';
        reportAccordion.setAttribute('open', '');
    }
    // --------------------------------------------------------

    try {
        // 1. График скорости сайтов
        const urlData = await fetchData('/api/analytics/url_performance');
        if (urlData.labels && urlData.labels.length > 0) {
            new Chart(document.getElementById('urlChart'), {
                type: 'line',
                data: { labels: urlData.labels, datasets: urlData.datasets },
                options: {
                    ...commonOptions,
                    scales: {
                        ...commonOptions.scales,
                        y: {
                            beginAtZero: true,
                            grid: { color: 'rgba(255,255,255,0.1)' },
                            ticks: { callback: (val) => val + ' мс' }
                        }
                    }
                }
            });
        }

        // 2. График дисков + прогноз
        const diskData = await fetchData('/api/analytics/disk_trends');
        if (diskData.labels && diskData.labels.length > 0) {
            new Chart(document.getElementById('diskChart'), {
                type: 'line',
                data: { labels: diskData.labels, datasets: diskData.datasets },
                options: {
                    ...commonOptions,
                    scales: {
                        ...commonOptions.scales,
                        y: {
                            min: 50,
                            max: 100,
                            grid: { color: 'rgba(255,255,255,0.1)' },
                            ticks: { callback: (val) => val + '%' }
                        }
                    }
                }
            });

            if (diskData.forecast && diskData.forecast.length > 0) {
                document.getElementById('forecast-container').style.display = 'block';
                const list = document.getElementById('forecast-list');
                diskData.forecast.forEach(item => {
                    const li = document.createElement('li');
                    li.className = 'list-group-item white-text';
                    li.style.backgroundColor = item.days_left < 7 ? 'rgba(220, 53, 69, 0.4)' : 'rgba(0, 0, 0, 0.2)';
                    li.innerHTML = `<strong>${item.hostname}</strong>: сейчас ${item.current_usage}% &rarr; <span class="forecast-days">заполнится через ${item.days_left} дн.</span>`;
                    list.appendChild(li);
                });
            }
        }

        // 3. График RAM
        const ramData = await fetchData('/api/analytics/ram_trends');
        if (ramData.labels && ramData.labels.length > 0) {
            new Chart(document.getElementById('ramChart'), {
                type: 'line',
                data: { labels: ramData.labels, datasets: ramData.datasets },
                options: {
                    ...commonOptions,
                    scales: {
                        ...commonOptions.scales,
                        y: {
                            beginAtZero: false,
                            grid: { color: 'rgba(255,255,255,0.1)' },
                            ticks: { callback: (val) => val + '%' }
                        }
                    }
                }
            });
        }
    } catch (error) {
        console.error("Ошибка загрузки аналитики:", error);
    }
});

// Обработка кнопки ИИ-анализа
document.getElementById('generateAiBtn').addEventListener('click', async function () {
    const btn = this;
    const loading = document.getElementById('ai-loading');
    const reportAccordion = document.getElementById('ai-report-accordion');
    const reportText = document.getElementById('ai-report-text');

    btn.disabled = true;
    btn.style.opacity = '0.5';
    btn.textContent = 'Анализ запущен...';
    loading.style.display = 'inline';
    reportAccordion.style.display = 'none'; // Скрываем старый отчет на время генерации

    try {
        const response = await fetch('/api/generate_ai_report', { method: 'POST' });
        const data = await response.json();

        // ВМЕСТО textContent ИСПОЛЬЗУЕМ innerHTML + ПАРСИМ MARKDOWN
        reportText.innerHTML = DOMPurify.sanitize(marked.parse(data.report));
        
        // Сохраняем новый отчет в память браузера
        localStorage.setItem('last_ai_report', data.report);
        
        // Показываем и раскрываем аккордеон
        reportAccordion.style.display = 'block';
        reportAccordion.setAttribute('open', '');
        
    } catch (error) {
        // Изменил textContent на innerHTML на всякий случай
        reportText.innerHTML = "Ошибка сети при запросе к серверу.";
        reportAccordion.style.display = 'block';
        reportAccordion.setAttribute('open', '');
    } finally {
        btn.disabled = false;
        btn.style.opacity = '1';
        btn.textContent = '🤖 AI-АНАЛИТИКА'; 
        loading.style.display = 'none';
    }
});


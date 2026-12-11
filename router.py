import os
import asyncio
from database import DB_NAME
from ai_reporter import generate_ai_report
from link_checker import lock, cached_results
from concurrent.futures import ThreadPoolExecutor
from fuckupper import chat_lock, fuckupper_messages
from ssh_space import ssh_results, ssh_lock, LIMIT, LOAD
from fastapi.responses import RedirectResponse, HTMLResponse
from jinja2 import Environment, FileSystemLoader, select_autoescape
from fastapi import APIRouter, Request, Depends, Form, HTTPException
from analytics_data import get_analytics_data, get_disk_chart_data, get_ram_chart_data, get_url_chart_data


def verify_session(request: Request):
    if not request.session.get("user"):        
        raise HTTPException(status_code=303, headers={"Location": "/login"})    

router = APIRouter(dependencies=[Depends(verify_session)])
auth_router = APIRouter()

jinja_env = Environment(
    loader=FileSystemLoader('templates'),
    autoescape=select_autoescape(['html', 'xml']),
    cache_size=0,          
    auto_reload=True
)

def render_template(request: Request, template_name: str, context: dict = None):
    if context is None:
        context = {}
    context['request'] = request
    template = jinja_env.get_template(template_name)
    return HTMLResponse(content=template.render(**context))

@router.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return render_template(request, "index.html")

@router.get("/link_checker", response_class=HTMLResponse)
async def link_checker(request: Request):
    with lock:
        results = cached_results.copy()
    return render_template(request, "link_checker.html", {"results": results})

@router.get("/fuckupper", response_class=HTMLResponse)
async def fuckupper_bot(request: Request):
    with chat_lock:
        msgs = fuckupper_messages[::-1]
    return render_template(request, "fuckupper.html", {"messages": msgs})

@router.get("/ssh_space", response_class=HTMLResponse)
async def ssh_space(request: Request):
    with ssh_lock:
        results = {
            "disks": list(ssh_results["disks"]),
            "la": list(ssh_results["la"]),
            "errors": list(ssh_results["errors"])
        }
    return render_template(request, "ssh_space.html", {"results": results, "LIMIT": LIMIT, "LOAD": LOAD})


# --- АВТОРИЗАЦИЯ ---
@auth_router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    return render_template(request, "login.html")

@auth_router.post("/login")
async def login_submit(request: Request, username: str = Form(...), password: str = Form(...)):    
    correct_user = os.getenv("APP_USER")
    correct_pass = os.getenv("APP_PASSWORD")

    if username == correct_user and password == correct_pass:
        request.session["user"] = username
        return RedirectResponse(url="/", status_code=303)
    else:
        return render_template(request, "login.html", {"error": "❌ Неверный логин или пароль"})

@auth_router.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse(url="/login", status_code=303)


# --- СТРАНИЦА АНАЛИТИКИ ---
@router.get("/analytics", response_class=HTMLResponse)
async def analytics_page(request: Request):
    # Вся тяжелая работа делается в analytics_data.py
    context = get_analytics_data()
    return render_template(request, "analytics.html", context)


# --- API ГРАФИКОВ ---
@router.get("/api/analytics/disk_trends")
async def api_disk_trends():
    return get_disk_chart_data()

@router.get("/api/analytics/ram_trends")
async def api_ram_trends():
    return get_ram_chart_data()

@router.get("/api/analytics/url_performance")
async def api_url_performance():
    return get_url_chart_data()


# --- API ЗАПУСКА ИИ-АНАЛИЗА ---
@router.post("/api/generate_ai_report")
async def api_generate_ai_report():
    loop = asyncio.get_running_loop()
    with ThreadPoolExecutor() as pool:
        try:
            report_text = await loop.run_in_executor(pool, generate_ai_report)
            return {"status": "ok", "report": report_text}
        except Exception as e:
            return {"status": "error", "report": f"Произошла ошибка: {str(e)}"}





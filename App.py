#!/usr/bin/python3

import secrets
import uvicorn
import urllib3
from fastapi import FastAPI
from threading import Thread
from database import init_db
from dotenv import load_dotenv
from router import router, auth_router
from contextlib import asynccontextmanager
from fastapi.staticfiles import StaticFiles
from ssh_space import background_ssh_checker
from fuckupper import background_fuckupper_checker
from starlette.middleware.sessions import SessionMiddleware
from link_checker import background_checker, check_all_urls, cached_results

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

load_dotenv() 

@asynccontextmanager
async def lifespan(app: FastAPI):    
    init_db()    
    cached_results[:] = check_all_urls()    
    Thread(target=background_checker, args=(cached_results,), daemon=True).start()
    Thread(target=background_fuckupper_checker, daemon=True).start()
    Thread(target=background_ssh_checker, daemon=True).start()
    
    yield    

app = FastAPI(lifespan=lifespan)

app.add_middleware(SessionMiddleware, secret_key=secrets.token_hex(32))
app.mount("/static", StaticFiles(directory="static"), name="static")
app.include_router(auth_router)
app.include_router(router)


if __name__ == "__main__":
    uvicorn.run("App:app", reload=True)

"""Aplicacion FastAPI de JINCHO Sport EPG."""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from api.routes import router

ROOT = Path(__file__).resolve().parent.parent

app = FastAPI(title="JINCHO Sport EPG", version="1.0.0", description="EPG multi-fuente para JINCHO Sport (Roku)")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.include_router(router)
app.mount("/", StaticFiles(directory=str(ROOT / "frontend"), html=True), name="ui")

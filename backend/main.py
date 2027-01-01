"""FastAPI application entrypoint for local dev and Vercel Python runtime."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.momentum_routes import router as momentum_router
from app.api.routes import router as screener_router
from app.config import get_settings
from app.db import init_db

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        init_db()
        logger.info("Database schema initialized.")
    except Exception as exc:
        logger.error("Database init warning on startup: %s", exc)
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="ORB + FVG Retest (NSE) Screener API",
        version="0.1.0",
        description=(
            "Multi-stock NSE screener implementing the TradingView Pine Script v6 "
            "'ORB + FVG Retest (NSE)' strategy. Informational signals only — no order execution."
        ),
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "OPTIONS"],
        allow_headers=["*"],
    )
    app.include_router(screener_router)
    app.include_router(momentum_router)
    return app


app = create_app()

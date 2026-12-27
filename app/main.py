"""FitMirror FastAPI 入口。"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import date

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.admin import router as admin_router
from app.api.customer import router as customer_router
from app.config import Settings, get_settings
from app.db import db_session, init_db
from app.services.cleanup import cleanup_generated
from app.services.sessions import SessionStore

APP_VERSION = "1.0.0"
CLEANUP_INTERVAL_SECONDS = 300

logger = logging.getLogger("fitmirror")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    settings.ensure_dirs()
    sessions = SessionStore(settings.tmp_dir, settings.session_ttl_minutes)

    async def cleanup_loop() -> None:
        while True:
            await asyncio.sleep(CLEANUP_INTERVAL_SECONDS)
            try:
                sessions.purge_expired()
                cleanup_generated(settings)
            except Exception:  # 清理失败只记录日志，不影响主服务
                logger.exception("定期清理临时文件失败")

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        init_db(settings)
        sessions.purge_expired()
        cleanup_task = asyncio.create_task(cleanup_loop())
        try:
            yield
        finally:
            cleanup_task.cancel()

    app = FastAPI(title="FitMirror", version=APP_VERSION, lifespan=lifespan)
    app.state.settings = settings
    app.state.sessions = sessions

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        detail = exc.detail
        if isinstance(detail, dict) and "code" in detail:
            error = {
                "code": detail.get("code", "ERROR"),
                "message": detail.get("message", ""),
                "detail": detail.get("detail"),
            }
        elif exc.status_code == 404:
            error = {"code": "NOT_FOUND", "message": "接口不存在", "detail": None}
        else:
            error = {"code": "HTTP_ERROR", "message": str(detail), "detail": None}
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": error},
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        _: Request, exc: RequestValidationError
    ) -> JSONResponse:
        detail = [
            {"loc": list(err.get("loc", [])), "msg": err.get("msg", "")}
            for err in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "VALIDATION_ERROR",
                    "message": "请求参数校验失败",
                    "detail": detail,
                }
            },
        )

    app.include_router(admin_router)
    app.include_router(customer_router)

    app.mount("/static", StaticFiles(directory=settings.static_dir), name="static")
    app.mount(
        "/files/products/display",
        StaticFiles(directory=settings.products_display_dir),
        name="product-display",
    )
    app.mount(
        "/files/products/tryon",
        StaticFiles(directory=settings.products_tryon_dir),
        name="product-tryon",
    )
    app.mount(
        "/files/generated",
        StaticFiles(directory=settings.generated_dir),
        name="generated",
    )

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(settings.static_dir / "index.html")

    @app.get("/admin", include_in_schema=False)
    def admin_page() -> FileResponse:
        return FileResponse(settings.static_dir / "admin.html")

    @app.get("/api/health")
    def health() -> dict:
        today = date.today().isoformat()
        with db_session(settings) as conn:
            row = conn.execute(
                "SELECT count FROM tryon_usage WHERE day = ?", (today,)
            ).fetchone()
        return {
            "status": "ok",
            "version": APP_VERSION,
            "store_name": settings.store_name,
            "tryon_provider": settings.tryon_provider,
            "tryon_today": row["count"] if row else 0,
            "daily_limit": settings.daily_tryon_limit,
        }

    return app


app = create_app()

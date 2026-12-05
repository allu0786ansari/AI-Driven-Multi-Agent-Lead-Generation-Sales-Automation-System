"""FastAPI application entry point.

Run (from the backend folder):  uvicorn app.main:app --reload
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app import handlers as _handlers  # noqa: F401 - registers event handlers with the router
from app.api.alerts import push_router
from app.api.alerts import router as alerts_router
from app.api.analytics import router as analytics_router
from app.api.audit import router as audit_router
from app.api.data_export import router as export_router
from app.api.errors import register_error_handlers, unexpected_error
from app.api.leads import router as leads_router
from app.api.mailbox import router as mailbox_router
from app.api.monitoring import PerfMiddleware, route_name, user_of_request
from app.api.monitoring import router as monitoring_router
from app.api.notifications import router as notifications_router
from app.api.nurture import router as nurture_router
from app.api.overview import router as overview_router
from app.api.performance import router as performance_router
from app.api.privacy import router as privacy_router
from app.api.products import router as products_router
from app.api.settings_api import router as settings_router
from app.api.system import router as system_router
from app.api.team import router as team_router
from app.api.templates import router as templates_router
from app.api.ws import router as ws_router
from app.auth.routes import router as auth_router
from app.config import get_settings
from app.db.session import get_engine
from app.logging_config import configure_logging, new_trace_id, trace_id_var
from app.ops import config_check
from app.ops.tracking import TRACKER
from app.ratelimit import RateLimitMiddleware
from app.security import BODY_TOO_LARGE, SecurityMiddleware
from app.web import mount_dashboard
from app.webhooks.routes import router as webhooks_router
from app.worker.processor import Worker

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json, settings.log_file)
    get_engine()
    if settings.app_env != "test":
        # Production refuses to start on errors (scripts/bootstrap.py); here they are reported.
        for finding in config_check.findings(settings):
            log.warning("setup: %s", finding.text, extra={"setting": finding.key, "level": finding.level})

    worker: Worker | None = None
    if settings.worker_enabled:
        worker = Worker(settings.worker_poll_seconds)
        worker.start()
    app.state.worker = worker
    log.info("app started", extra={"version": __version__, "env": settings.app_env})
    try:
        yield
    finally:
        if worker is not None:
            await worker.stop()


def create_app() -> FastAPI:
    settings = get_settings()
    docs = settings.docs_enabled  # off in production unless API_DOCS=true (Week 11)
    app = FastAPI(
        title="Lead Generation Agent",
        version=__version__,
        lifespan=lifespan,
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
    )
    # The Vite dev server (npm run dev) runs on another port; production serves the dashboard itself.
    dev_origins = ["http://localhost:5173", "http://127.0.0.1:5173"] if not settings.production_like else []
    origins = [*dev_origins, *settings.extra_cors_origins]
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    @app.middleware("http")
    async def trace_id_middleware(request: Request, call_next):  # noqa: ANN001, ANN202
        trace_id = request.headers.get("X-Request-ID") or new_trace_id()
        token = trace_id_var.set(trace_id[:32])
        try:
            response = await call_next(request)
        except Exception as exc:  # noqa: BLE001 - Week 13: one JSON answer with the trace ID, logged
            if request.scope.get(BODY_TOO_LARGE):
                raise  # SecurityMiddleware answers 413
            TRACKER.capture_exception(  # Week 14: grouped on Settings -> Errors
                exc, source="server", where=route_name(request.scope),
                user_id=user_of_request(request), trace_id=trace_id[:32],
            )  # fmt: skip
            response = unexpected_error(exc, trace_id[:32])
        finally:
            trace_id_var.reset(token)
        response.headers["X-Request-ID"] = trace_id[:32]
        return response

    # Week 14 (D-080): how long each API request takes, by route.
    app.add_middleware(PerfMiddleware)
    # Week 13 (D-073): requests per minute per session / address; inside the security headers.
    app.add_middleware(
        RateLimitMiddleware,
        api_per_minute=settings.api_rate_limit_per_minute,
        webhook_per_minute=settings.webhook_rate_limit_per_minute,
    )
    # Outermost: security headers on every answer, and the request size limit (D-058).
    app.add_middleware(
        SecurityMiddleware,
        max_body_bytes=int(settings.max_request_mb * 1024 * 1024),
        staging=settings.app_env == "staging",
    )

    register_error_handlers(app)
    app.include_router(system_router)
    app.include_router(auth_router)
    app.include_router(leads_router)
    app.include_router(products_router)
    app.include_router(settings_router)
    app.include_router(notifications_router)
    app.include_router(alerts_router)
    app.include_router(push_router)
    app.include_router(templates_router)
    app.include_router(nurture_router)
    app.include_router(analytics_router)
    app.include_router(team_router)
    app.include_router(performance_router)
    app.include_router(audit_router)
    app.include_router(mailbox_router)  # Week 13: only answers when the test mailbox is on
    app.include_router(privacy_router)  # Week 13: the public privacy notice
    app.include_router(export_router)  # Week 14: the business's data as a ZIP
    app.include_router(monitoring_router)  # Week 14: errors, performance, /metrics
    app.include_router(overview_router)  # Week 14: the admin's Overview page
    app.include_router(webhooks_router)
    app.include_router(ws_router)
    mount_dashboard(app, settings.frontend_dist)  # last: catch-all for the React app
    return app


app = create_app()

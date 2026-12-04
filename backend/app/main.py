import logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import auth, catalog, health, incidents, proposals, runs
from app.core.config import get_settings
from app.core.errors import install_error_handlers
from app.core.logging import configure_logging
from app.core.security import BodySizeLimitMiddleware, SafeResponseMiddleware
from app.auth.limits import UsageLimits
from app.auth.service import AuthConfig, AuthService
from app.storage.db import Database
from app.storage.repositories import RunRepository
from app.workflow.engine import WorkflowLimits


def create_app(database_path: str | None = None, provider=None, workflow_limits=None, clock=None,
               adapter_factory=None, usage_limits=None, auth_config=None, run_execution=None) -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level,
                      secrets=settings.all_secret_values())
    db = Database(database_path or settings.database_target())
    execution = run_execution or settings.run_execution

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        # A run that was queued or running when the previous server stopped will never finish.
        AuthService(db).purge_expired()  # forget sign-ins that have run out
        # Only a single long-running server may assume every unfinished run is its own. With request-mode
        # execution there may be many processes; runs that are too old are closed when someone looks instead.
        recovered = RunRepository(db).fail_interrupted() if execution == "background" else []
        if recovered:
            logging.getLogger("fabricops.startup").warning(
                "marked %d interrupted run(s) as failed: %s", len(recovered), ", ".join(recovered))
        yield

    docs = settings.expose_api_docs
    app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan,
                  docs_url="/docs" if docs else None, redoc_url="/redoc" if docs else None,
                  openapi_url="/openapi.json" if docs else None)
    # Added innermost first: errors and oversized bodies are answered inside CORS, so the browser can read them.
    app.add_middleware(SafeResponseMiddleware)
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_request_bytes)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
        expose_headers=["Retry-After"],  # so the browser can say when to try again after a 429
    )
    app.state.db = db
    app.state.provider = provider            # tests inject a mock; None means use backend settings
    app.state.workflow_limits = workflow_limits or WorkflowLimits()
    app.state.clock = clock or (lambda: datetime.now(timezone.utc))
    app.state.usage_limits = usage_limits or UsageLimits.from_settings(settings)
    app.state.auth_config = auth_config or AuthConfig(
        session_ttl=timedelta(hours=settings.session_hours), max_failures=settings.login_max_failures,
        lockout=timedelta(minutes=settings.login_lockout_minutes))
    app.state.run_execution = execution
    app.state.client_ip_header = settings.client_ip_header
    app.state.adapter_factory = adapter_factory  # test/eval hook: swap the telemetry data source
    app.state.fixtures = None                # loaded lazily
    app.state.docs = None                    # loaded lazily
    app.state.workflow = None                # built lazily on first use
    install_error_handlers(app)
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(incidents.router)
    app.include_router(runs.router)
    app.include_router(catalog.router)
    app.include_router(proposals.router)
    return app


app = create_app()

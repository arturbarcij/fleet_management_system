"""FastAPI application entrypoint.

Wires together routers, exception handlers, and database initialization.
Run with: ``uvicorn server.main:app --reload`` or ``python -m server.main``.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from server.api import agents, operators
from server.core.config import get_settings
from server.db.session import SessionLocal, init_db
from server.mqtt.gateway import MqttGateway
from server.services.fleet_service import ConflictError, NotFoundError
from server.services.lifecycle import InvalidTransitionError


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Create database tables and, if enabled, start the MQTT gateway."""
    init_db()
    settings = get_settings()
    gateway: MqttGateway | None = None
    if settings.mqtt_enabled:
        gateway = MqttGateway(
            session_factory=SessionLocal,
            host=settings.mqtt_host,
            port=settings.mqtt_port,
            keepalive=settings.mqtt_keepalive,
            client_id=settings.mqtt_client_id,
        )
        gateway.start()
    app.state.mqtt_gateway = gateway
    try:
        yield
    finally:
        if gateway is not None:
            gateway.stop()


def create_app() -> FastAPI:
    """Application factory."""
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        summary="API server for a simulated fleet of remote agents.",
        lifespan=lifespan,
    )

    app.include_router(operators.router)
    app.include_router(agents.router)

    # ---- Error translation: service exceptions -> HTTP responses ----

    @app.exception_handler(NotFoundError)
    async def _not_found(_: Request, exc: NotFoundError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(ConflictError)
    async def _conflict(_: Request, exc: ConflictError) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(InvalidTransitionError)
    async def _invalid_transition(_: Request, exc: InvalidTransitionError) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.get("/healthz", tags=["meta"])
    async def healthz() -> dict[str, str]:
        """Liveness probe."""
        return {"status": "ok"}

    return app


app = create_app()


def run() -> None:
    """Console-script entrypoint (``fleet-server``)."""
    import uvicorn

    uvicorn.run("server.main:app", host="0.0.0.0", port=8000, reload=False)


if __name__ == "__main__":
    run()

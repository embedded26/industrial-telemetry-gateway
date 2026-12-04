"""FastAPI application factory."""

import logging
import time
import uuid

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse

from telemetry_gateway import __version__
from telemetry_gateway.api.deps import require_api_key
from telemetry_gateway.api.routes import devices, health, tags
from telemetry_gateway.config import get_settings
from telemetry_gateway.logging_config import configure_logging, log_extra

log = logging.getLogger("telemetry_gateway.api")


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(
        title="Industrial Telemetry Gateway",
        version=__version__,
        description="Modbus TCP acquisition, alarming and telemetry API.",
    )

    @app.middleware("http")
    async def request_log(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID", uuid.uuid4().hex)
        start = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        log.info(
            "request",
            extra=log_extra(
                method=request.method,
                path=request.url.path,
                status=response.status_code,
                ms=round((time.perf_counter() - start) * 1000, 2),
                request_id=request_id,
            ),
        )
        return response

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        log.exception("unhandled error", extra=log_extra(path=request.url.path))
        return JSONResponse({"detail": "internal server error"}, status_code=500)

    app.include_router(health.router)
    secured = [Depends(require_api_key)]
    app.include_router(devices.router, dependencies=secured)
    app.include_router(tags.router, dependencies=secured)
    return app


app = create_app()

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from explicame.config import ROOT, default_data_dir
from backend.api.projects import FormError, router
from backend.services.store import Store
from backend.services.uploads import REQUEST_LIMIT

FRONTEND = ROOT / "frontend"


class LocalRequests:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request = Request(scope)
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = request.headers.get("origin")
            proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
            fwd_host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip()
            valid_origins = {
                f"{request.url.scheme}://{request.headers.get('host')}",
                f"{proto}://{fwd_host}",
            }
            if origin and origin not in valid_origins:
                response = JSONResponse({"detail": "Abre ExplicaMe para enviar una solicitud."}, status_code=403)
                return await response(scope, receive, send)
            try:
                size = int(request.headers.get("content-length", 0))
            except ValueError:
                size = -1
            if not 0 <= size <= REQUEST_LIMIT:
                response = JSONResponse({"detail": "Los archivos exceden el tamaño permitido."}, status_code=413)
                return await response(scope, receive, send)

        received = 0

        async def limited_receive():
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > REQUEST_LIMIT:
                raise HTTPException(413, "Los archivos exceden el tamaño permitido.")
            return message

        async def safe_send(message):
            if message["type"] == "http.response.start":
                message["headers"].extend([
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"content-security-policy", b"default-src 'self'; img-src 'self' data:; object-src 'none'; "
                                                 b"base-uri 'none'; frame-ancestors 'none'; form-action 'self'"),
                ])
            await send(message)

        await self.app(scope, limited_receive, safe_send)


def _allowed_hosts() -> list[str]:
    hosts = ["127.0.0.1", "localhost", "testserver", ".onrender.com"]
    if render_host := os.getenv("RENDER_EXTERNAL_HOSTNAME", "").strip():
        hosts.append(render_host)
    if extra := os.getenv("EXPLICAME_ALLOWED_HOSTS", "").strip():
        hosts.extend(h.strip() for h in extra.split(",") if h.strip())
    return list(dict.fromkeys(hosts))


def create_app(data_root: Path | None = None):
    store = Store(data_root or default_data_dir())

    @asynccontextmanager
    async def lifespan(_app):
        store.setup()
        yield

    app = FastAPI(title="ExplicaMe", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.store = store
    app.add_middleware(LocalRequests)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=_allowed_hosts())
    app.include_router(router)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request, _exc):
        return JSONResponse({"detail": "Revisa los datos de la solicitud."}, status_code=422)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_request, exc):
        message = exc.detail
        if exc.status_code == 400 and not isinstance(exc, FormError):
            message = "No se pudo leer la solicitud. Recarga la página e inténtalo de nuevo."
        elif message == "Not Found":
            message = "No encontramos esta página."
        return JSONResponse({"detail": message}, status_code=exc.status_code, headers=exc.headers)

    @app.get("/api/health")
    def health():
        with store.connection() as conn:
            conn.execute("SELECT 1 FROM projects LIMIT 1")
        return {"status": "ok"}

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(FRONTEND / "index.html")

    app.mount("/static", StaticFiles(directory=FRONTEND, check_dir=False), name="static")
    return app


app = create_app()

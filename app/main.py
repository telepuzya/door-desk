import hashlib
import secrets
from contextlib import asynccontextmanager
import time
from pathlib import Path

from fastapi import Depends, FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .container import Container
from .errors import AppError
from .models import CHANNELS, EDIT_MAX, TEXT_MAX, LeadEdit, LeadIn, LeadOut, UiConfig
from .service import Service
from .settings import Settings, load_settings
from .telemetry import log_event, new_request_id, request_id_var

STATIC = Path(__file__).parent / "static"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    container = Container(settings)
    service = Service(container)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        container.shutdown()

    app = FastAPI(title="Door Desk", version=container.version, lifespan=lifespan,
                  docs_url="/docs" if settings.docs_on else None,
                  redoc_url=None, openapi_url="/openapi.json" if settings.docs_on else None)
    app.state.container = container
    app.state.service = service

    if settings.cors_list:
        app.add_middleware(CORSMiddleware, allow_origins=settings.cors_list, allow_methods=["GET", "POST", "PATCH"],
                           allow_headers=["Content-Type", "X-Demo-Token", "Idempotency-Key"])

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        rid = new_request_id()
        token = request_id_var.set(rid)
        started = time.monotonic()
        try:
            response = await call_next(request)
        except Exception:
            log_event("unhandled_error", "ERROR", path=request.url.path, method=request.method, kind="internal")
            response = JSONResponse(AppError("internal").body(rid), status_code=500)
        response.headers["X-Request-ID"] = rid
        if request.url.path.startswith("/api"):
            log_event("http_request", path=request.url.path, method=request.method, http_status=response.status_code,
                      duration_ms=int((time.monotonic() - started) * 1000))
        request_id_var.reset(token)
        return response

    def error_response(exc: AppError) -> JSONResponse:
        headers = {}
        if exc.retry_after is not None:
            headers["Retry-After"] = str(max(1, int(round(exc.retry_after))))
        return JSONResponse(exc.body(request_id_var.get()), status_code=exc.status, headers=headers)

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError):
        return error_response(exc)

    @app.exception_handler(RequestValidationError)
    async def handle_validation(request: Request, exc: RequestValidationError):
        fields = []
        for err in exc.errors():
            loc = [str(p) for p in err["loc"] if p not in ("body", "query", "path")]
            fields.append({"field": ".".join(loc) or "body", "message": str(err.get("msg", "некоректне значення"))})
        return error_response(AppError("validation", fields=fields))

    @app.exception_handler(Exception)
    async def handle_any(request: Request, exc: Exception):
        log_event("unhandled_error", "ERROR", path=request.url.path, kind="internal", reason=type(exc).__name__)
        return error_response(AppError("internal"))

    def owner_of(x_demo_token: str | None = Header(default=None)) -> str:
        expected = settings.demo_token.get_secret_value()
        if not expected:
            return "open"
        if not x_demo_token or not secrets.compare_digest(x_demo_token, expected):
            raise AppError("unauthorized")
        return hashlib.sha256(x_demo_token.encode()).hexdigest()[:12]

    def limited(request: Request, owner: str = Depends(owner_of)) -> str:
        client = request.client.host if request.client else "unknown"
        wait = container.limiter.check(f"{owner}:{client}")
        if wait is not None:
            raise AppError("rate_limited", retry_after=wait)
        return owner

    @app.get("/api/health")
    def health():
        c = container
        storage_ok = c.storage.ping()
        return {
            "status": "ok" if storage_ok else "degraded",
            "ready": storage_ok,
            "version": c.version,
            "provider": {"name": settings.llm_provider, "model": c.gateway.primary.model,
                         "breakers": c.breakers.snapshot()},
            "mode": settings.mode,
            "ai_enabled": settings.ai_enabled,
            "storage": "ok" if storage_ok else "error",
            "extra": {"search": c.searcher.readiness(), "catalog_items": len(c.catalog.items)},
            "templates": {"extract": c.pipeline.extract_template.label, "reply": c.pipeline.reply_template.label},
            "budget": {"spent_usd": round(c.budget.spent(), 4), "limit_usd": settings.budget_daily_usd},
            "uptime_s": int(time.time() - c.started),
        }

    @app.get("/api/ready")
    def ready():
        ok = container.storage.ping()
        return JSONResponse({"ready": ok}, status_code=200 if ok else 503)

    @app.get("/api/version")
    def version():
        return {"version": container.version, "model": container.gateway.primary.model,
                "extract_template": container.pipeline.extract_template.label,
                "reply_template": container.pipeline.reply_template.label, "mode": settings.mode}

    @app.get("/api/ui-config", response_model=UiConfig)
    def ui_config():
        return UiConfig(text_max=TEXT_MAX, edit_max=EDIT_MAX, channels=list(CHANNELS),
                        auth_required=bool(settings.demo_token.get_secret_value()), mode=settings.mode)

    @app.post("/api/leads", status_code=202)
    def create_lead(payload: LeadIn, owner: str = Depends(limited), idempotency_key: str | None = Header(default=None)):
        lead_id, created = service.create(owner, payload, idempotency_key)
        return {"id": lead_id, "status_url": f"/api/leads/{lead_id}", "created": created}

    @app.get("/api/leads", response_model=list[LeadOut])
    def list_leads(owner: str = Depends(owner_of)):
        return service.list(owner)

    @app.get("/api/leads/{lead_id}", response_model=LeadOut)
    def get_lead(lead_id: str, owner: str = Depends(owner_of)):
        return service.view(lead_id, owner)

    @app.post("/api/leads/{lead_id}/cancel", response_model=LeadOut)
    def cancel_lead(lead_id: str, owner: str = Depends(owner_of)):
        return service.cancel(lead_id, owner)

    @app.patch("/api/leads/{lead_id}", response_model=LeadOut)
    def edit_lead(lead_id: str, body: LeadEdit, owner: str = Depends(owner_of)):
        return service.edit(lead_id, owner, body)

    @app.post("/api/leads/{lead_id}/regenerate", response_model=LeadOut)
    def regenerate_lead(lead_id: str, owner: str = Depends(limited)):
        return service.regenerate(lead_id, owner)

    @app.post("/api/leads/{lead_id}/confirm", response_model=LeadOut)
    def confirm_lead(lead_id: str, owner: str = Depends(owner_of)):
        return service.confirm(lead_id, owner)

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    return app

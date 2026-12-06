"""FastAPI dashboard and JSON API."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.responses import Response

from homelab_copilot import __version__
from homelab_copilot.config import Settings, discover_config, env_value, load_settings
from homelab_copilot.models import Alert, Explanation
from homelab_copilot.monitor import Monitor, build_monitor
from homelab_copilot.web.view import present

log = logging.getLogger(__name__)
WEB_DIR = Path(__file__).resolve().parent / "web"
templates = Jinja2Templates(directory=str(WEB_DIR / "templates"))


def create_app(settings: Settings | None = None, monitor: Monitor | None = None) -> FastAPI:
    if monitor is None:
        if settings is None:
            settings = load_settings(discover_config())
        monitor = build_monitor(settings)
    else:
        settings = monitor.settings

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        current: Monitor = app.state.monitor
        await asyncio.to_thread(current.collect_once)
        stop = asyncio.Event()
        task: asyncio.Task[None] | None = None
        interval = current.settings.poll_interval_seconds
        if interval > 0:
            task = asyncio.create_task(_poll(current, interval, stop))
        try:
            yield
        finally:
            stop.set()
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            current.store.close()

    app = FastAPI(title="Homelab Copilot", version=__version__, lifespan=lifespan)
    app.state.monitor = monitor
    app.state.settings = settings
    app.state.auth_token = env_value(settings.auth_token_env)
    app.mount("/static", StaticFiles(directory=str(WEB_DIR / "static")), name="static")

    @app.middleware("http")
    async def api_token(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        expected = request.app.state.auth_token
        if expected and request.url.path.startswith("/api/"):
            header = request.headers.get("authorization", "")
            supplied = header[7:].strip() if header.lower().startswith("bearer ") else ""
            if not _token_ok(supplied, str(expected)):
                return JSONResponse({"detail": "unauthorized"}, status_code=401)
        return await call_next(request)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/", response_class=HTMLResponse)
    def dashboard(request: Request) -> Response:
        return _html(request, "dashboard.html", page="dashboard")

    @app.get("/history", response_class=HTMLResponse)
    def history(request: Request) -> Response:
        return _html(request, "history.html", page="history")

    @app.get("/partials/status", response_class=HTMLResponse)
    def partial_status(request: Request) -> Response:
        return _html(request, "partials/status.html", page="dashboard")

    @app.get("/partials/alerts", response_class=HTMLResponse)
    def partial_alerts(request: Request) -> Response:
        return _html(request, "partials/alerts.html", page="dashboard")

    @app.post("/partials/alerts/{alert_id}/explain", response_class=HTMLResponse)
    def partial_explain(request: Request, alert_id: int) -> Response:
        explanation = _explain(request, alert_id)
        return _html(request, "partials/explain.html", page="dashboard", explanation=explanation)

    @app.post("/partials/chat", response_class=HTMLResponse)
    async def partial_chat(request: Request) -> Response:
        reply = _ask(request, await _read_message(request))
        return _html(request, "partials/chat.html", page="dashboard", reply=reply)

    @app.get("/api/snapshot")
    def api_snapshot(request: Request) -> dict[str, object]:
        current = _monitor(request)
        if current.latest is None:
            return {"snapshot": None}
        return {"snapshot": current.latest.to_dict(), "ai": current.ai.badge}

    @app.get("/api/alerts")
    def api_alerts(request: Request) -> dict[str, object]:
        return {
            "alerts": [_public_alert(alert) for alert in _monitor(request).store.recent_alerts()]
        }

    @app.get("/api/alerts/{alert_id}")
    def api_alert(request: Request, alert_id: int) -> dict[str, object]:
        alert = _monitor(request).store.get_alert(alert_id)
        if alert is None:
            raise HTTPException(status_code=404, detail="alert not found")
        return _public_alert(alert)

    @app.post("/api/alerts/{alert_id}/explain")
    def api_explain(request: Request, alert_id: int) -> dict[str, object]:
        return _explain(request, alert_id).to_dict()

    @app.post("/api/chat")
    async def api_chat(request: Request) -> dict[str, str]:
        return {
            "reply": _ask(request, await _read_message(request)),
            "ai": _monitor(request).ai.badge,
        }

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> Response:
        if request.url.path.startswith("/api/") or request.url.path == "/healthz":
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        if exc.status_code == 404:
            return _html(request, "404.html", page="missing", status_code=404)
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)

    return app


def _html(
    request: Request, name: str, *, page: str, status_code: int = 200, **extra: object
) -> Response:
    context = present(_monitor(request))
    context["page"] = page
    context.update(extra)
    return templates.TemplateResponse(request, name, context, status_code=status_code)


def _monitor(request: Request) -> Monitor:
    monitor = request.app.state.monitor
    if not isinstance(monitor, Monitor):
        raise HTTPException(status_code=500, detail="monitor is not ready")
    return monitor


def _explain(request: Request, alert_id: int) -> Explanation:
    monitor = _monitor(request)
    alert = monitor.store.get_alert(alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail="alert not found")
    return monitor.explain_alert(alert)


def _ask(request: Request, message: str) -> str:
    if not message:
        raise HTTPException(status_code=400, detail="message is required")
    if len(message) > 500:
        raise HTTPException(status_code=400, detail="message is too long")
    return _monitor(request).ask(message)


async def _read_message(request: Request) -> str:
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        payload = await request.json()
        if isinstance(payload, dict):
            return str(payload.get("message") or "").strip()
        return ""
    form = await request.form()
    return str(form.get("message") or "").strip()


def _public_alert(alert: Alert) -> dict[str, object]:
    return {
        "id": alert.id,
        "rule_id": alert.rule_id,
        "severity": alert.severity,
        "status": alert.status,
        "title": alert.title,
        "message": alert.message,
        "subject": alert.subject,
        "occurrences": alert.occurrences,
        "first_seen": alert.first_seen.isoformat(),
        "last_seen": alert.last_seen.isoformat(),
        "resolved_at": alert.resolved_at.isoformat() if alert.resolved_at else None,
    }


def _token_ok(supplied: str, expected: str) -> bool:
    return hmac.compare_digest(
        hashlib.sha256(supplied.encode()).digest(),
        hashlib.sha256(expected.encode()).digest(),
    )


async def _poll(monitor: Monitor, interval: int, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
            return
        except TimeoutError:
            pass
        try:
            await asyncio.to_thread(monitor.collect_once)
        except Exception:
            log.exception("scheduled collection failed")

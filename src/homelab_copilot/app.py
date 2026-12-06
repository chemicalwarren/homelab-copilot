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
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, StreamingResponse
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
        path = request.url.path
        protected = path.startswith("/api/") or path == "/metrics"
        if expected and protected:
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

    @app.get("/triage", response_class=HTMLResponse)
    def triage_page(request: Request) -> Response:
        from homelab_copilot.triage import triage as build_triage

        return _html(request, "triage.html", page="triage", triage=build_triage(_monitor(request)))

    @app.get("/digest", response_class=HTMLResponse)
    def digest_page(request: Request) -> Response:
        from homelab_copilot.digest import weekly_digest

        return _html(
            request,
            "digest.html",
            page="digest",
            digest_markdown=weekly_digest(_monitor(request)),
        )

    @app.get("/audit", response_class=HTMLResponse)
    def audit_page(request: Request) -> Response:
        return _html(
            request,
            "audit.html",
            page="audit",
            audit_rows=_monitor(request).store.audit_entries(),
        )

    @app.get("/metrics")
    def metrics(request: Request) -> PlainTextResponse:
        from homelab_copilot.metrics_prom import render_prometheus

        monitor = _monitor(request)
        body = render_prometheus(monitor.latest, monitor.open_alerts())
        return PlainTextResponse(body, media_type="text/plain; version=0.0.4; charset=utf-8")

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

    @app.post("/partials/alerts/{alert_id}/investigate", response_class=HTMLResponse)
    def partial_investigate(request: Request, alert_id: int) -> Response:
        runbook = _investigate(request, alert_id)
        return _html(
            request,
            "partials/runbook.html",
            page="dashboard",
            runbook=runbook,
            alert_id=alert_id,
        )

    @app.post("/partials/alerts/{alert_id}/recap", response_class=HTMLResponse)
    def partial_recap(request: Request, alert_id: int) -> Response:
        from homelab_copilot.recap import incident_recap

        monitor = _monitor(request)
        alert = monitor.store.get_alert(alert_id)
        if alert is None:
            raise HTTPException(status_code=404, detail="alert not found")
        return _html(
            request,
            "partials/recap.html",
            page="dashboard",
            recap_text=incident_recap(monitor, alert),
        )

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

    @app.get("/api/alerts/{alert_id}/explain/stream")
    def api_explain_stream(request: Request, alert_id: int) -> StreamingResponse:
        return StreamingResponse(
            _explain_chunks(request, alert_id),
            media_type="text/event-stream",
        )

    @app.post("/api/alerts/{alert_id}/investigate")
    def api_investigate(request: Request, alert_id: int) -> dict[str, object]:
        body: dict[str, object] = _investigate(request, alert_id).to_dict()
        return body

    @app.post("/api/alerts/{alert_id}/approve")
    async def api_approve(request: Request, alert_id: int) -> dict[str, str]:
        step = await _read_step(request)
        monitor = _monitor(request)
        alert = monitor.store.get_alert(alert_id)
        if alert is None:
            raise HTTPException(status_code=404, detail="alert not found")
        from homelab_copilot.agent.runner import Investigator

        try:
            return Investigator(monitor).approve(alert, step)
        except IndexError as exc:
            raise HTTPException(status_code=404, detail="step not found") from exc

    @app.post("/api/alerts/{alert_id}/recap")
    def api_recap(request: Request, alert_id: int) -> dict[str, str]:
        from homelab_copilot.recap import incident_recap

        monitor = _monitor(request)
        alert = monitor.store.get_alert(alert_id)
        if alert is None:
            raise HTTPException(status_code=404, detail="alert not found")
        return {"text": incident_recap(monitor, alert), "posted": "false"}

    @app.post("/api/diagnose")
    async def api_diagnose(request: Request) -> dict[str, object]:
        from homelab_copilot.diagnose import diagnose_image

        form = await request.form()
        upload = form.get("image")
        if upload is None or not hasattr(upload, "read"):
            raise HTTPException(status_code=400, detail="image is required")
        data = await upload.read()
        name = str(getattr(upload, "filename", "") or "shot.png")
        suffix = "." + name.rsplit(".", 1)[-1] if "." in name else ".png"
        try:
            return diagnose_image(_monitor(request), data, suffix=suffix)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/chat")
    async def api_chat(request: Request) -> dict[str, str]:
        return {
            "reply": _ask(request, await _read_message(request)),
            "ai": _monitor(request).ai.badge,
        }

    @app.post("/api/chat/stream")
    async def api_chat_stream(request: Request) -> StreamingResponse:
        message = await _read_message(request)
        return StreamingResponse(
            _chat_chunks(request, message),
            media_type="text/event-stream",
        )

    @app.post("/api/alerts/{alert_id}/investigate/stream")
    def api_investigate_stream(request: Request, alert_id: int) -> StreamingResponse:
        return StreamingResponse(
            _investigate_chunks(request, alert_id),
            media_type="text/event-stream",
        )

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


def _investigate(request: Request, alert_id: int):  # type: ignore[no-untyped-def]
    from homelab_copilot.agent.runner import Investigator

    monitor = _monitor(request)
    alert = monitor.store.get_alert(alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail="alert not found")
    return Investigator(monitor).investigate(alert)


def _chat_chunks(request: Request, message: str):  # type: ignore[no-untyped-def]
    monitor = _monitor(request)
    if not message:
        yield "data: message is required\n\n"
        return
    if monitor.ai.mode != "grok":
        text = monitor.ask(message)
        monitor.transcript.append({"role": "assistant", "content": text})
        for word in text.split(" "):
            if word:
                yield f"data: {word} \n\n"
        return
    from homelab_copilot.ai.grok import GrokClient
    from homelab_copilot.ai.redact import Redactor
    from homelab_copilot.config import env_value

    monitor.transcript.append({"role": "user", "content": Redactor().redact(message)})
    client = GrokClient(monitor.settings, env_value("XAI_API_KEY") or "")
    try:
        for event in client.iter_events(monitor.transcript):
            if str(event.get("type") or "") == "response.output_text.delta":
                chunk = str(event.get("delta") or "")
                if chunk:
                    yield f"data: {chunk}\n\n"
            elif str(event.get("type") or "") in {"response.completed", "response.incomplete"}:
                response = event.get("response")
                output = response.get("output") if isinstance(response, dict) else None
                if isinstance(output, list):
                    monitor.transcript.extend(item for item in output if isinstance(item, dict))
    except Exception:
        yield "data: stream failed\n\n"


def _investigate_chunks(request: Request, alert_id: int):  # type: ignore[no-untyped-def]
    from homelab_copilot.agent.runner import Investigator

    monitor = _monitor(request)
    alert = monitor.store.get_alert(alert_id)
    if alert is None:
        yield "event: token\ndata: alert not found\n\n"
        return
    try:
        for item in Investigator(monitor).iter_events(alert):
            yield f"event: {item['event']}\ndata: {item['data']}\n\n"
    except Exception:
        yield "event: token\ndata: stream failed\n\n"


def _explain_chunks(request: Request, alert_id: int):  # type: ignore[no-untyped-def]
    monitor = _monitor(request)
    alert = monitor.store.get_alert(alert_id)
    if alert is None:
        yield "data: alert not found\n\n"
        return
    if monitor.ai.mode != "grok":
        text = monitor.explain_alert(alert).summary
        for word in text.split(" "):
            yield f"data: {word} \n\n"
        return
    from homelab_copilot.ai.grok import GrokClient
    from homelab_copilot.ai.prompts import SYSTEM_EXPLAIN, build_context, explain_user
    from homelab_copilot.ai.redact import Redactor
    from homelab_copilot.config import env_value

    prompt = Redactor().redact(
        explain_user(alert, build_context(monitor.latest.metrics if monitor.latest else {}, []))
    )
    client = GrokClient(monitor.settings, env_value("XAI_API_KEY") or "")
    try:
        for chunk in client.stream_text(SYSTEM_EXPLAIN, prompt):
            yield f"data: {chunk}\n\n"
    except Exception:
        yield "data: stream failed\n\n"


async def _read_step(request: Request) -> int:
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        payload = await request.json()
        raw = payload.get("step") if isinstance(payload, dict) else 0
    else:
        form = await request.form()
        raw = form.get("step") or 0
    return int(str(raw))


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

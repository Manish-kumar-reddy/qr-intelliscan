"""QR IntelliScan API entry point."""
from __future__ import annotations

import time

_IMPORT_T0 = time.monotonic()        # boot diagnostics (see _boot_timing)

import asyncio  # noqa: E402
import logging  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import traceback
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.exc import TimeoutError as PoolTimeout

from .config import APP_VERSION, BACKEND_DIR, get_settings
from .database import ServerBusy, SessionLocal, create_schema
from .models import User
from .routers import (
    assessments, attendance, auth, collect, company, employee_import, employees, exam, groups, help, intern_attendance, interns, misc,
    onboarding, projector, public, room_entry, rooms, sessions, support, system, users,
)
from .security import verify_password
from .services import health as health_svc
from .services import monitor_sync, monitoring
from .services.ai import AIError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s [%(request_id)s]: %(message)s")
for _h in logging.getLogger().handlers:
    _h.addFilter(monitoring.RequestIdFilter())
log = logging.getLogger("qr_intelliscan")
for _noisy in ("google_genai", "google_genai.models", "httpx"):      # request lines only at WARNING (never keys)
    logging.getLogger(_noisy).setLevel(logging.WARNING)
settings = get_settings()


def bootstrap() -> None:
    from .migrate_legacy import migrate
    from .seed import seed

    create_schema()
    with SessionLocal() as db:
        if settings.legacy_db.exists():
            stats = migrate(db, settings.legacy_db)
            log.info("Legacy migration: %s", stats)
        if settings.should_seed_demo:
            seed(db)
        from .seed import upgrade_demo_intern
        if upgrade_demo_intern(db):           # legacy demo 'student' -> 'intern' + its demo intern record
            db.commit()
        if settings.is_production:
            # The published default demo password, or a short DEMO_PASSWORD, must never protect an admin in
            # production. A long random DEMO_PASSWORD (dummy-data trial deployments) is a real secret and is allowed.
            _check_admin_passwords(db)
    # Monitoring housekeeping is not needed to serve requests: in production it runs in the background just after
    # start-up (see lifespan), so a cold start answers sooner.
    if not settings.is_production:
        startup_housekeeping()
    if not settings.public_app_url:
        log.warning("PUBLIC_APP_URL is not set - QR codes will use the browser origin. Set it before printing QRs.")


def _check_admin_passwords(db) -> None:
    """Refuse to start in production while an admin still uses a known demo password. bcrypt is deliberately slow
    (seconds on a small cloud CPU), so the result is remembered for the exact set of admin password hashes: any
    password change, new admin or different DEMO_PASSWORD runs the full check again."""
    import hashlib

    from .utils import get_setting, set_setting
    admins = list(db.scalars(select(User).where(User.role == "admin", User.is_active.is_(True)).order_by(User.id)))
    known = ["Demo12345"] + ([settings.demo_password] if len(settings.demo_password) < 16 else [])
    fp = hashlib.sha256(("|".join(f"{u.id}:{u.password_hash}" for u in admins) + "|" + "|".join(known)).encode()
                        ).hexdigest()
    if get_setting(db, "admin_password_check") == fp:
        return
    weak = [u.username for u in admins if any(verify_password(pw, u.password_hash) for pw in known)]
    if weak:
        raise RuntimeError(f"Refusing to start in production: admin account(s) {weak} still use the demo "
                           "password. Reset them with `python -m app.manage reset-password <user>`.")
    set_setting(db, "admin_password_check", fp)
    db.commit()


def startup_housekeeping() -> None:
    with SessionLocal() as db:
        # errors stored on disk while the database was unavailable, and outages seen by the independent monitor
        try:
            n = monitoring.import_pending(db)
            m = monitor_sync.sync(db)
            purged = monitoring.purge_old(db)
            db.commit()
            if n or m["imported"]:
                log.warning("Imported %s pending error(s) and %s monitor event(s)", n, m["imported"])
            if any(purged.values()):
                log.info("Retention clean-up: %s", purged)
        except Exception:
            db.rollback()
            log.exception("Startup sync of monitoring data failed")
        # Welcome e-mails interrupted by a restart are marked failed (retried only when an administrator asks).
        try:
            from .services.delivery import recover_interrupted
            n = recover_interrupted(db)
            if n:
                log.warning("Marked %s interrupted e-mail delivery(ies) as failed", n)
        except Exception:
            db.rollback()
            log.exception("Recovery of interrupted deliveries failed")
        # Check the Gmail authorisation once after start (sends nothing), so an expired or revoked authorisation
        # is shown to administrators straight away instead of on the next approval.
        try:
            from .services import mailer
            if mailer.provider() == "gmail_api" and mailer.status()["configured"]:
                import threading
                threading.Thread(target=mailer.check, name="mail-check", daemon=True).start()
        except Exception:
            log.exception("Starting the e-mail connection check failed")


async def _timed_ticker(stop: asyncio.Event) -> None:
    """Advance automatic timed assessments every second, independent of any open browser.
    (Every read and every answer submission also advances them first, so this is a second line of defence.)"""
    def tick() -> float:
        with SessionLocal() as db:
            assessments.advance_due(db)
        return assessments.seconds_until_next_due()
    while not stop.is_set():
        wait = 1.0
        try:
            wait = await asyncio.to_thread(tick)
            health_svc.BACKGROUND["ticker_last"] = time.monotonic()
        except Exception as exc:  # never let the ticker die
            log.exception("Timed assessment ticker failed")
            monitoring.record_error(source="backend", category="background_task", module="timers", severity="high",
                                    message=f"Assessment timer ticker failed: {type(exc).__name__}: {exc}",
                                    stack=traceback.format_exc())
        # Sleep until the next question opens or closes (1 s minimum, 15 s maximum). Results never depend on this
        # interval - every opening time is chained from stored timestamps, and every read and answer advances the
        # assessment first - but idle servers no longer query the database every second.
        try:
            await asyncio.wait_for(stop.wait(), timeout=wait)
        except asyncio.TimeoutError:
            pass


async def _health_loop(stop: asyncio.Event) -> None:
    """Scheduled health checks (no Gemini calls - those are made only by Run diagnostics), import of monitor events,
    and retention clean-up. A failing check opens an incident; recovery is recorded when it passes again."""
    def run() -> None:
        with SessionLocal() as db:
            try:
                health_svc.run_all(db, trigger="scheduled")
                monitor_sync.sync(db)
                monitoring.import_pending(db)
                if int(time.time()) % 3600 < settings.health_interval_s:
                    monitoring.purge_old(db)
                    from .services import support_retention
                    support_retention.purge(db)
                    support_retention.purge_proctoring(db)
                db.commit()
            except Exception:
                db.rollback()
                raise
    # Let a cold-started server answer its first visitors before the (comparatively heavy) checks run.
    await asyncio.sleep(45 if settings.is_production else 5)
    while not stop.is_set():
        try:
            await asyncio.to_thread(run)
        except Exception as exc:
            log.exception("Health monitor loop failed")
            monitoring.record_error(source="backend", category="background_task", module="monitoring",
                                    severity="high", message=f"Health loop failed: {type(exc).__name__}: {exc}",
                                    stack=traceback.format_exc())
        health_svc.BACKGROUND["health_loop_last"] = time.monotonic()
        try:
            await asyncio.wait_for(stop.wait(), timeout=max(15, settings.health_interval_s))
        except asyncio.TimeoutError:
            pass


def _boot_timing(t_boot: float) -> str:
    """'process 1.2 s, imports 3.4 s, start-up 0.5 s' - where a cold start spends its time (Linux only for the first)."""
    parts = []
    try:
        ticks = int(open("/proc/self/stat").read().rsplit(")", 1)[1].split()[19])
        parts.append(f"interpreter start {_IMPORT_T0 - ticks / os.sysconf('SC_CLK_TCK'):.1f} s")
    except (OSError, ValueError, IndexError):
        pass
    parts += [f"app imports {_IMPORTS_DONE - _IMPORT_T0:.1f} s", f"start-up {time.monotonic() - t_boot:.1f} s"]
    return ", ".join(parts)


@asynccontextmanager
async def lifespan(_: FastAPI):
    t_boot = time.monotonic()
    monitoring.configure_logging()
    bootstrap()
    stop = asyncio.Event()
    # Tests freeze the clock per request, so the wall-clock ticker and the health loop are disabled there.
    tasks = [asyncio.create_task(_timed_ticker(stop)), asyncio.create_task(_health_loop(stop))] \
        if settings.app_env.lower() != "test" else []
    if settings.is_production:
        tasks.append(asyncio.create_task(asyncio.to_thread(startup_housekeeping)))
    log.info("QR IntelliScan %s started (%s) - %s", APP_VERSION, settings.app_env, _boot_timing(t_boot))
    yield
    stop.set()
    for task in tasks:
        await task


app = FastAPI(
    docs_url=None if settings.is_production else "/docs", redoc_url=None if settings.is_production else "/redoc",
    openapi_url=None if settings.is_production else "/openapi.json",
    title="QR IntelliScan API",
    version=APP_VERSION,
    description="AI-powered QR identity, attendance, assessments and meeting-room booking. "
                "Authenticate via POST /api/auth/login and use the token with the Authorize button.",
    lifespan=lifespan,
)
_RID = re.compile(r"^[A-Za-z0-9_-]{8,40}$")


@app.middleware("http")
async def observe(request: Request, call_next):
    """Correlation id, response time and capture of unhandled exceptions (answered as a JSON 500 with the
    reference, never a stack trace)."""
    rid = request.headers.get("x-request-id", "")
    rid = rid if _RID.match(rid) else uuid.uuid4().hex[:16]
    token = monitoring.request_id_var.set(rid)
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception as exc:
        category, module, severity = monitoring.classify_exception(exc, request.url.path)
        log.exception("Unhandled %s on %s %s", type(exc).__name__, request.method, request.url.path)
        user_role = None
        rec = await asyncio.to_thread(
            monitoring.record_error, source="backend", category=category, module=module, severity=severity,
            message=f"{type(exc).__name__}: {exc}", stack="".join(traceback.format_exception(exc)), status_code=500,
            method=request.method, path=request.url.path, request_id=rid, user_role=user_role)
        response = JSONResponse({"detail": "The server encountered an error. It was recorded automatically "
                                           f"(reference {rid}).", "reason": "server_error", "request_id": rid,
                                 "incident": rec.get("incident")}, status_code=500)
    finally:
        monitoring.request_id_var.reset(token)
    ms = (time.perf_counter() - started) * 1000
    monitoring.record_request(request.url.path, response.status_code, ms)
    response.headers["X-Request-ID"] = rid
    return response


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("X-Frame-Options", "DENY")
    return response


# Added last, so it is the outermost layer: error answers made by the layers above need these headers as well. Without
# them a browser hides the answer, and the website can only say "cannot reach the server" about a server that answered.
app.add_middleware(CORSMiddleware, allow_origins=settings.origins, allow_credentials=False,
                   allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                   allow_headers=["Authorization", "Content-Type", "X-App-Origin", "X-Request-ID"],
                   expose_headers=["X-Request-ID", "Retry-After"])


# --------------------------------------------------------------------------- consistent error format
@app.exception_handler(ServerBusy)
@app.exception_handler(PoolTimeout)
async def busy(request: Request, exc: Exception):
    log.warning("Busy: %s %s (%s)", request.method, request.url.path, type(exc).__name__)
    return JSONResponse({"detail": "The server is very busy right now. Please try again in a moment.", "reason": "busy"},
                        status_code=503, headers={"Retry-After": "2"})


@app.exception_handler(HTTPException)
async def http_error(_: Request, exc: HTTPException):
    if isinstance(exc.detail, dict):
        body = {"detail": exc.detail.get("message", "Request failed"), **exc.detail}
    else:
        body = {"detail": exc.detail}
    return JSONResponse(body, status_code=exc.status_code, headers=getattr(exc, "headers", None))


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError):
    errors = exc.errors()
    first = errors[0] if errors else {}
    loc = " → ".join(str(x) for x in first.get("loc", []) if x not in ("body", "query", "path"))
    msg = str(first.get("msg", "Invalid input")).removeprefix("Value error, ")
    return JSONResponse({"detail": f"{loc}: {msg}" if loc else msg, "errors": [
        {"loc": e.get("loc"), "msg": e.get("msg")} for e in errors]}, status_code=422)


@app.exception_handler(AIError)
async def ai_error(_: Request, exc: AIError):
    return JSONResponse({"detail": exc.message, "reason": "ai_unavailable"}, status_code=exc.status_code)


# --------------------------------------------------------------------------- routes
for r in (auth, users, employees, employee_import, collect, onboarding, public, company, attendance,
          intern_attendance, interns, groups, sessions, assessments, exam, projector, rooms, room_entry, misc, support, help, system):
    app.include_router(r.router)
app.include_router(collect.public_router)

@app.get("/uploads/{rel:path}", include_in_schema=False)
def uploads(rel: str):
    """Public uploads (approved photos, logos). A file missing on this server's disk (e.g. after a cloud restart)
    is restored from the permanent store. Pending photos live elsewhere and are never served here."""
    from .services import storage
    p = storage.ensure_local(rel, private=False)
    if not p:
        raise HTTPException(404, "Not found")
    return FileResponse(p, headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/health", tags=["Public"], summary="Liveness: the API process answers")
def health():
    return {"status": "ok", "environment": settings.app_env, "version": APP_VERSION}


@app.get("/api/health/ready", tags=["Public"], summary="Readiness: the API can query its database")
def ready():
    """Used by the independent monitor. Reveals only up/down, never configuration."""
    from sqlalchemy import text as sql_text

    from .database import engine
    try:
        with engine.connect() as c:
            c.execute(sql_text("SELECT 1"))
    except Exception:
        return JSONResponse({"status": "degraded", "database": "unavailable", "version": APP_VERSION},
                            status_code=503)
    return {"status": "ok", "database": "ok", "version": APP_VERSION}


# Serve the production frontend build from the same origin when it exists (single-service deploy).
FRONTEND_DIST = (BACKEND_DIR.parent / "frontend" / "dist").resolve()
if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith(("api/", "uploads/", "docs", "openapi.json")):
            raise HTTPException(404, "Not found")
        target = (FRONTEND_DIST / path).resolve()
        if path and FRONTEND_DIST in target.parents and target.is_file():
            return FileResponse(target)
        return FileResponse(FRONTEND_DIST / "index.html")

_IMPORTS_DONE = time.monotonic()

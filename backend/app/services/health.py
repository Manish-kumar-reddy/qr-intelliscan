"""Measured health of every component. Each status comes from a real check made now (or, for Gemini, from real
recent calls), never from a constant:

  operational     the check succeeded within normal limits
  degraded        it works, but with errors, slowness or low capacity
  unavailable     the check failed
  not_configured  the integration is optional and has not been set up
  unknown         no measurement is possible yet (e.g. configured but never used)
"""
from __future__ import annotations

import io
import json
import shutil
import sqlite3
import time
import uuid
from datetime import timedelta
from pathlib import Path

import httpx
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from ..config import APP_VERSION, BACKEND_DIR, get_settings
from ..models import CollectionForm, ErrorEvent, HealthSample, utcnow
from . import monitoring

COMPONENTS = [
    ("frontend", "Frontend application"), ("backend", "FastAPI backend"), ("database", "SQLite database"),
    ("gemini", "Gemini API"), ("google_sheets", "Google Sheets integration"),
    ("google_forms", "Google Forms responses"), ("qr", "QR generation"), ("storage", "File upload & storage"),
    ("background", "Background services"), ("monitor", "Independent server monitor"),
]
NAMES = dict(COMPONENTS)
BACKGROUND = {"ticker_last": None, "health_loop_last": None}       # monotonic timestamps set by main.py


def _result(key: str, status: str, detail: str, latency_ms: float | None = None, **data) -> dict:
    return {"key": key, "name": NAMES[key], "status": status, "detail": detail,
            "latency_ms": None if latency_ms is None else int(round(latency_ms)), "data": data or None}


def _recent_errors(db: Session, *, minutes: int, **where) -> int:
    stmt = select(func.count(ErrorEvent.id)).where(ErrorEvent.occurred_at >= utcnow() - timedelta(minutes=minutes))
    for k, v in where.items():
        col = getattr(ErrorEvent, k)
        stmt = stmt.where(col.in_(v) if isinstance(v, (list, tuple)) else col == v)
    return db.scalar(stmt) or 0


# --------------------------------------------------------------------------- individual checks
def check_frontend(db: Session) -> dict:
    s = get_settings()
    dist = (BACKEND_DIR.parent / "frontend" / "dist" / "index.html")
    renders = _recent_errors(db, minutes=60, source="frontend", category="frontend_render")
    url = s.frontend_health_url.strip()
    if not url:
        from ..utils import public_base_url
        url = public_base_url(None)
    t = time.perf_counter()
    try:
        r = httpx.get(url.rstrip("/") + "/", timeout=4, follow_redirects=True)
        ms = (time.perf_counter() - t) * 1000
        ok = r.status_code == 200 and 'id="root"' in r.text
    except httpx.HTTPError as exc:
        if dist.exists():
            return _result("frontend", "degraded", f"The production build exists but {url} did not answer "
                           f"({type(exc).__name__}).", url=url)
        return _result("frontend", "unavailable", f"{url} did not answer ({type(exc).__name__}). Start the "
                       "frontend (npm run dev) or set FRONTEND_HEALTH_URL.", url=url)
    if not ok:
        return _result("frontend", "unavailable", f"{url} answered HTTP {r.status_code} without the app page.", ms,
                       url=url)
    if renders >= 3:
        return _result("frontend", "degraded", f"Page loads, but {renders} screens failed to render in the last "
                       "hour (see errors).", ms, url=url, render_errors_1h=renders)
    return _result("frontend", "operational", f"App page served by {url} in {int(ms)} ms."
                   + (f" {renders} render error(s) in the last hour." if renders else ""), ms, url=url,
                   render_errors_1h=renders)


def check_backend(db: Session) -> dict:
    m = monitoring.metrics(900)
    crashes = _recent_errors(db, minutes=15, source="backend", category=["backend_exception", "database",
                                                                          "qr_generation", "assessment_submission",
                                                                          "attendance_processing"])
    up = int(time.time() - monitoring.STARTED_AT)
    rate = m["error_rate_pct"]
    if crashes >= 3 or (rate is not None and rate >= 5 and m["requests"] >= 20):
        return _result("backend", "degraded", f"{crashes} unhandled error(s) in 15 min; 5xx rate "
                       f"{rate if rate is not None else 0}% of {m['requests']} requests.", m["p50_ms"],
                       uptime_s=up, **{k: m[k] for k in ("requests", "error_rate_pct", "p95_ms")})
    return _result("backend", "operational", f"Answering requests. Uptime {up // 3600} h {up % 3600 // 60} min; "
                   f"{m['requests']} API requests in the last 15 min, median {m['p50_ms'] or '-'} ms.", m["p50_ms"],
                   uptime_s=up, **{k: m[k] for k in ("requests", "error_rate_pct", "p95_ms")})


def check_database(db: Session, *, deep: bool = False, engine=None) -> dict:
    from ..database import engine as default_engine
    eng = engine or default_engine
    t = time.perf_counter()
    try:
        with eng.connect() as c:
            c.execute(text("SELECT 1")).scalar()
            journal = c.execute(text("PRAGMA journal_mode")).scalar() if eng.url.get_backend_name() == "sqlite" \
                else None
            integrity = c.execute(text("PRAGMA quick_check")).scalar() if deep and journal else None
            pg = {}
            if eng.url.get_backend_name() == "postgresql":
                pg["read_only"] = c.execute(text("SHOW transaction_read_only")).scalar()
                if deep:
                    pg["size_mb"] = round((c.execute(text("SELECT pg_database_size(current_database())")).scalar()
                                           or 0) / 1048576, 2)
        ms = (time.perf_counter() - t) * 1000
    except Exception as exc:
        return _result("database", "unavailable", f"Cannot query the database: {type(exc).__name__}: "
                       f"{str(exc)[:160]}")
    data = {"journal_mode": journal}
    if pg:
        data.update(backend="postgresql", **pg)
        if pg["read_only"] == "on":     # e.g. Supabase switches a project read-only when its disk is full
            return _result("database", "degraded", "Database is in read-only mode; writes will fail.", ms, **data)
    if eng.url.get_backend_name() == "sqlite" and eng.url.database:
        path = Path(eng.url.database)
        data["size_mb"] = round(path.stat().st_size / 1048576, 2) if path.exists() else None
        wal = path.with_name(path.name + "-wal")
        data["wal_mb"] = round(wal.stat().st_size / 1048576, 2) if wal.exists() else 0
        try:                                    # can a writer get the lock right now? (no data is written)
            con = sqlite3.connect(str(path), timeout=2)
            con.execute("BEGIN IMMEDIATE")
            con.execute("ROLLBACK")
            con.close()
            data["write_lock"] = "available"
        except sqlite3.Error as exc:
            data["write_lock"] = f"busy ({exc})"
    if integrity and integrity != "ok":
        return _result("database", "unavailable", f"Integrity check reported: {integrity[:200]}", ms, **data)
    if data.get("write_lock", "available") != "available" or ms > 1000:
        return _result("database", "degraded", f"Reads work ({int(ms)} ms) but {data.get('write_lock')}.", ms,
                       **data)
    return _result("database", "operational", f"SELECT 1 in {ms:.1f} ms; writes not blocked"
                   + ("; integrity ok" if integrity == "ok" else "") + ".", ms, integrity=integrity, **data)


def check_gemini(db: Session, *, live: bool = False) -> dict:
    from . import ai
    st = ai.ai_status()
    s = get_settings()
    if st["provider"] != "gemini" or not s.resolved_gemini_key:
        if st["provider"] == "none" or (st["provider"] == "gemini" and not s.resolved_gemini_key):
            return _result("gemini", "not_configured", "No Gemini API key in backend/.env. The help assistant uses "
                           "the built-in guides instead.")
        return _result("gemini", "not_configured", f"AI provider is {st['provider']}, not Gemini.")
    models = st.get("models") or []
    cooling = [m["model"] for m in models if m.get("cooling_s")]
    if live:
        from pydantic import BaseModel

        class Ping(BaseModel):
            ok: bool
        t = time.perf_counter()
        try:
            r = ai.generate_structured('Health check. Reply with {"ok": true}.', Ping, temperature=0, max_attempts=1)
            ms = (time.perf_counter() - t) * 1000
            return _result("gemini", "operational" if not r.fallback else "degraded",
                           f"Live test answered by {r.model} in {int(ms)} ms"
                           + (" (fallback model)" if r.fallback else "") + ".", ms, model=r.model,
                           free_tier_only=True, live_test=True)
        except ai.AIError as exc:
            return _result("gemini", "degraded" if exc.status_code == 429 else "unavailable",
                           f"Live test failed: {exc.message[:220]}", None, live_test=True)
    o = ai.OUTCOME
    if o.get("last_failure_at") and (not o.get("last_success_at") or o["last_failure_at"] > o["last_success_at"]):
        return _result("gemini", "degraded" if o.get("last_failure_status") == 429 else "unavailable",
                       f"Last call failed: {o.get('last_failure', '')[:200]}", None, cooling=cooling)
    if o.get("last_success_at"):
        ago = int(time.time() - o["last_success_at"])
        return _result("gemini", "degraded" if cooling else "operational",
                       f"Last call succeeded {ago // 60} min ago ({o.get('last_model')})."
                       + (f" Skipping {', '.join(cooling)} for now." if cooling else ""), o.get("last_latency_ms"),
                       cooling=cooling, used_today=(st.get("limits") or {}).get("used_today"))
    return _result("gemini", "unknown", "Key configured; no call since the server started. Use Run diagnostics "
                   "for a live test (uses one free-tier request).", None, cooling=cooling)


def check_google_sheets(db: Session) -> dict:
    from . import google_sheets as gs
    st = gs.status()
    if not st["configured"]:
        return _result("google_sheets", "not_configured", st["hint"] or "No service account configured.")
    fails = _recent_errors(db, minutes=60, module="google")
    t = time.perf_counter()
    try:
        gs._access_token()                     # signs in the service account (cached ~1 h by Google's token)
        ms = (time.perf_counter() - t) * 1000
    except gs.SheetsError as exc:
        return _result("google_sheets", "unavailable", exc.message[:240])
    if fails:
        return _result("google_sheets", "degraded", f"Service account signs in, but {fails} Google request(s) "
                       "failed in the last hour.", ms, account=st["service_account_email"])
    return _result("google_sheets", "operational", f"Service account {st['service_account_email']} signed in.", ms,
                   account=st["service_account_email"])


def check_google_forms(db: Session, sheets: dict) -> dict:
    n = db.scalar(select(func.count(CollectionForm.id)).where(CollectionForm.google_sheet_url.is_not(None),
                                                              CollectionForm.google_sheet_url != "")) or 0
    if not n:
        return _result("google_forms", "not_configured", "No details form is linked to a Google Form response "
                       "sheet.")
    if sheets["status"] in ("not_configured", "unavailable"):
        return _result("google_forms", "unavailable" if sheets["status"] == "unavailable" else "not_configured",
                       f"{n} form(s) linked, but Google Sheets is {sheets['status'].replace('_', ' ')}.")
    fails = _recent_errors(db, minutes=24 * 60, module="google")
    return _result("google_forms", "degraded" if fails else "operational",
                   f"{n} form(s) read their responses from Google Sheets"
                   + (f"; {fails} failure(s) in 24 h." if fails else "."), forms=n)


def check_qr(db: Session) -> dict:
    from PIL import Image

    from .qr import make_png
    t = time.perf_counter()
    try:
        png = make_png("https://qr-intelliscan.health/check", box_size=4)
        img = Image.open(io.BytesIO(png))
        img.load()
        ms = (time.perf_counter() - t) * 1000
        ok = png[:8] == b"\x89PNG\r\n\x1a\n" and img.width > 50
    except Exception as exc:
        return _result("qr", "unavailable", f"QR rendering failed: {type(exc).__name__}: {str(exc)[:160]}")
    fails = _recent_errors(db, minutes=60, category="qr_generation")
    if not ok:
        return _result("qr", "unavailable", "The QR library returned an invalid image.", ms)
    return _result("qr", "degraded" if fails else "operational", f"Rendered and re-opened a {img.width}px QR PNG "
                   f"in {ms:.0f} ms." + (f" {fails} QR error(s) in the last hour." if fails else ""), ms)


def check_storage(db: Session) -> dict:
    s = get_settings()
    t = time.perf_counter()
    folders = {"public uploads": s.upload_path, "private uploads": s.private_upload_path}
    for label, folder in folders.items():
        probe = folder / f".health-{uuid.uuid4().hex}"
        try:
            probe.write_bytes(b"qris-health")
            ok = probe.read_bytes() == b"qris-health"
            probe.unlink()
        except OSError as exc:
            return _result("storage", "unavailable", f"Cannot write to the {label} folder: {exc.strerror}")
        if not ok:
            return _result("storage", "unavailable", f"Read-back mismatch in the {label} folder.")
    ms = (time.perf_counter() - t) * 1000
    du = shutil.disk_usage(s.upload_path)
    free_gb, pct = du.free / 1024 ** 3, 100 * du.free / du.total
    data = {"free_gb": round(free_gb, 1), "free_pct": round(pct, 1), "total_gb": round(du.total / 1024 ** 3, 1)}
    from . import storage
    remote = storage.probe()
    if remote is not None:
        data["permanent_store"] = remote
        bad = {k: v for k, v in remote.items() if v != "ok"}
        if bad:
            return _result("storage", "degraded", "Local folders work, but the permanent file store (Supabase "
                           f"Storage) is not reachable: {bad}. New uploads are refused until it is back.", ms, **data)
    if free_gb < 1 or pct < 5:
        return _result("storage", "degraded", f"Writable, but only {free_gb:.1f} GB ({pct:.0f}%) disk space free.",
                       ms, **data)
    return _result("storage", "operational", f"Public and private folders writable; {free_gb:.0f} GB free "
                   f"({pct:.0f}%)" + ("; permanent store reachable." if remote else "."), ms, **data)


def check_background(db: Session) -> dict:
    s = get_settings()
    if s.app_env.lower() == "test":
        return _result("background", "unknown", "Background tasks are disabled in the test environment.")
    now = time.monotonic()
    tick, loop = BACKGROUND["ticker_last"], BACKGROUND["health_loop_last"]
    problems = []
    if tick is None or now - tick > 15:
        problems.append("assessment timer ticker has not run for "
                        + ("ever" if tick is None else f"{int(now - tick)} s"))
    if loop is None and time.time() - monitoring.STARTED_AT > s.health_interval_s * 2 + 30:
        problems.append("health monitor loop has not run yet")
    elif loop is not None and now - loop > s.health_interval_s * 3 + 30:
        problems.append(f"health monitor loop last ran {int(now - loop)} s ago")
    if problems:
        return _result("background", "degraded", "; ".join(problems).capitalize() + ".")
    return _result("background", "operational", "Assessment timer ticker and health monitor loop are running.",
                   ticker_age_s=None if tick is None else round(now - tick, 1))


def monitor_state() -> dict | None:
    p = get_settings().monitor_path / "state.json"
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None


def check_monitor(db: Session) -> dict:
    st = monitor_state()
    if not st:
        return _result("monitor", "not_configured", "The independent monitor is not running. Start it with "
                       "`python -m monitor start` (see README → Monitoring).")
    age = time.time() - float(st.get("heartbeat_at", 0))
    interval = float(st.get("interval_s", 30))
    if age > interval * 3 + 30:
        return _result("monitor", "unavailable", f"Last heartbeat {int(age)} s ago - the monitor process stopped.",
                       last_heartbeat_age_s=int(age))
    data = {"last_heartbeat_age_s": int(age), "checks": st.get("checks"), "restarts": st.get("restarts_total"),
            "supervisor": st.get("supervisor"), "pid": st.get("pid")}
    return _result("monitor", "operational", f"Heartbeat {int(age)} s ago; checking {st.get('url')} every "
                   f"{int(interval)} s" + (f"; can restart via {st['supervisor']}." if st.get("supervisor") else
                                           "; no restart command configured."), **data)


# --------------------------------------------------------------------------- run all
def run_all(db: Session, *, trigger: str = "scheduled", live_ai: bool = False, deep: bool = False) -> dict:
    started = time.perf_counter()
    results: list[dict] = []
    for key, fn in (("frontend", check_frontend), ("backend", check_backend),
                    ("database", lambda d: check_database(d, deep=deep)),
                    ("gemini", lambda d: check_gemini(d, live=live_ai)),
                    ("google_sheets", check_google_sheets), ("qr", check_qr), ("storage", check_storage),
                    ("background", check_background), ("monitor", check_monitor)):
        try:
            results.append(fn(db))
        except Exception as exc:                          # a broken check is itself a finding, not a crash
            results.append(_result(key, "unknown", f"Health check failed: {type(exc).__name__}: {str(exc)[:160]}"))
    sheets = next(r for r in results if r["key"] == "google_sheets")
    results.insert(5, check_google_forms(db, sheets))
    at = utcnow()
    for r in results:
        r["checked_at"] = at
    _transitions(db, results, trigger)
    core_down = any(r["status"] == "unavailable" for r in results if r["key"] in ("backend", "database", "storage"))
    other_bad = any(r["status"] in ("unavailable", "degraded") for r in results)
    return {"overall": "unavailable" if core_down else "degraded" if other_bad else "operational",
            "components": results, "checked_at": at, "trigger": trigger,
            "duration_ms": int((time.perf_counter() - started) * 1000), "version": APP_VERSION}


def _transitions(db: Session, results: list[dict], trigger: str) -> None:
    """Store the samples; open an incident when a component becomes unavailable, record recovery when it returns."""
    for r in results:
        prev = db.scalar(select(HealthSample.status).where(HealthSample.component == r["key"])
                         .order_by(HealthSample.id.desc()).limit(1))
        db.add(HealthSample(at=r["checked_at"], component=r["key"], status=r["status"], latency_ms=r["latency_ms"],
                            detail=r["detail"][:500], trigger=trigger))
        if r["status"] == "unavailable" and prev != "unavailable" and r["key"] != "frontend":
            monitoring.record_error(source="backend", category=f"{r['key']}_unavailable", force_incident=True,
                                    module={"database": "database", "storage": "storage", "gemini": "ai",
                                            "google_sheets": "google", "google_forms": "google", "qr": "qr",
                                            "monitor": "monitoring", "background": "backend"}.get(r["key"],
                                                                                                  "backend"),
                                    severity="critical" if r["key"] in ("database", "storage") else "high",
                                    message=f"{r['name']} unavailable: {r['detail']}", db=db)
        elif prev == "unavailable" and r["status"] in ("operational", "degraded"):
            monitoring.record_recovery("health_check", r["key"], "recovered", detail=f"{r['name']} is "
                                       f"{r['status']} again: {r['detail']}", db=db)


def last_success(db: Session) -> dict:
    rows = db.execute(select(HealthSample.component, func.max(HealthSample.at))
                      .where(HealthSample.status == "operational").group_by(HealthSample.component)).all()
    return {k: v for k, v in rows}

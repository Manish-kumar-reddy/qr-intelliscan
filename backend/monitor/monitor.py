"""Independent health monitor for the QR IntelliScan API.

Runs as its own process, uses only the Python standard library and never imports the application or opens its
database, so it keeps working when the API, its database or its dependencies are broken.

Every `interval` seconds it calls GET /api/health/ready (the API answers 200 only when it can query its database).
After `failures` consecutive failed checks it records an outage. If a restart command is configured (by default the
launchd agent installed by `python -m monitor install`), it restarts the API - at most `max_restarts` times per
`window` seconds and never twice within `cooldown` seconds - and records whether that worked. When the limit is
reached it stops restarting (alert-only) until the window passes. Recovery without a restart is recorded too.

Everything is written to MONITOR_DIR (default backend/monitor_data):
  state.json    heartbeat and counters (read by the dashboard)
  events.jsonl  outage / restart / recovery events (imported by the API into incidents when it is back)
  monitor.log   the monitor's own log

What it cannot do: it runs on the same computer, so a power cut, a shutdown, a crashed macOS or a lost network
connection stops it as well. Use an external uptime check (see README) for those cases.
"""
from __future__ import annotations

import json
import logging
import os
import shlex
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections import deque
from dataclasses import asdict, dataclass, field
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
VERSION = "1.0"
log = logging.getLogger("qris.monitor")


def state_dir() -> Path:
    d = os.environ.get("MONITOR_DIR", "monitor_data")
    p = Path(d) if Path(d).is_absolute() else BACKEND_DIR / d
    p.mkdir(parents=True, exist_ok=True)
    return p


@dataclass
class Config:
    url: str = "http://127.0.0.1:8000/api/health/ready"
    interval: float = 30.0
    timeout: float = 5.0
    failures: int = 3                 # consecutive failed checks before an outage is declared
    restart_cmd: str | None = None    # None = alert only
    max_restarts: int = 3             # per window
    window: float = 1800.0
    cooldown: float = 120.0           # minimum seconds between two restarts
    grace: float = 20.0               # seconds to wait after a restart before checking again
    restart_timeout: float = 30.0


@dataclass
class State:
    pid: int = field(default_factory=os.getpid)
    started_at: float = field(default_factory=time.time)
    heartbeat_at: float = 0.0
    interval_s: float = 30.0
    url: str = ""
    supervisor: str | None = None
    status: str = "starting"          # up | down | starting
    checks: int = 0
    failed_checks: int = 0
    consecutive_failures: int = 0
    restarts_total: int = 0
    last_ok_at: float | None = None
    last_error: str | None = None
    last_outage_at: float | None = None
    last_restart_at: float | None = None
    version: str = VERSION


class Monitor:
    def __init__(self, cfg: Config, *, directory: Path | None = None, sleep=time.sleep, clock=time.time,
                 check=None, run=None):
        self.cfg = cfg
        self.dir = directory or state_dir()
        self.sleep, self.clock = sleep, clock
        self._check = check or self.http_check
        self._run = run or self.run_restart
        self.state = State(interval_s=cfg.interval, url=cfg.url, supervisor=self._supervisor_label())
        self.restarts: deque[float] = deque()
        self.down_since: float | None = None
        self.gave_up = False
        self.stopping = False

    # ------------------------------------------------------------------ io
    def _supervisor_label(self) -> str | None:
        if not self.cfg.restart_cmd:
            return None
        return "launchd" if "launchctl" in self.cfg.restart_cmd else "custom command"

    def event(self, kind: str, **data) -> None:
        row = {"ts": round(self.clock(), 3), "event": kind, "url": self.cfg.url, **data}
        p = self.dir / "events.jsonl"
        if p.exists() and p.stat().st_size > 5 * 1024 * 1024:          # simple rotation
            p.replace(self.dir / "events.1.jsonl")
        with p.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        log.warning("%s %s", kind, data.get("detail", ""))

    def write_state(self) -> None:
        self.state.heartbeat_at = self.clock()
        tmp = self.dir / "state.json.tmp"
        tmp.write_text(json.dumps(asdict(self.state)))
        tmp.replace(self.dir / "state.json")                          # atomic: readers never see half a file

    # ------------------------------------------------------------------ actions
    def http_check(self) -> tuple[bool, str]:
        try:
            req = urllib.request.Request(self.cfg.url, headers={"User-Agent": "qris-monitor/" + VERSION})
            with urllib.request.urlopen(req, timeout=self.cfg.timeout) as r:
                return (r.status == 200), f"HTTP {r.status}"
        except urllib.error.HTTPError as exc:
            return False, f"HTTP {exc.code}"
        except Exception as exc:                                       # refused, timeout, DNS ...
            return False, f"{type(exc).__name__}: {str(exc)[:160]}"

    def run_restart(self) -> tuple[bool, str]:
        try:
            p = subprocess.run(shlex.split(self.cfg.restart_cmd), capture_output=True, text=True,
                               timeout=self.cfg.restart_timeout)
            return p.returncode == 0, (p.stderr or p.stdout or f"exit {p.returncode}").strip()[:200]
        except Exception as exc:
            return False, f"{type(exc).__name__}: {exc}"[:200]

    def can_restart(self) -> tuple[bool, str]:
        if not self.cfg.restart_cmd:
            return False, "no restart command configured (alert only)"
        now = self.clock()
        while self.restarts and now - self.restarts[0] > self.cfg.window:
            self.restarts.popleft()
        if len(self.restarts) >= self.cfg.max_restarts:
            return False, f"restart limit reached ({self.cfg.max_restarts} per {int(self.cfg.window)} s)"
        if self.restarts and now - self.restarts[-1] < self.cfg.cooldown:
            return False, f"cooling down ({int(self.cfg.cooldown - (now - self.restarts[-1]))} s left)"
        return True, ""

    # ------------------------------------------------------------------ one cycle
    def tick(self) -> None:
        ok, detail = self._check()
        st = self.state
        st.checks += 1
        if ok:
            if st.status == "down" and self.down_since is not None:
                self.event("recovered", detail=f"API answering again ({detail})",
                           downtime_s=round(self.clock() - self.down_since, 1))
            st.status, st.consecutive_failures, st.last_ok_at, st.last_error = "up", 0, self.clock(), None
            self.down_since, self.gave_up = None, False
            self.write_state()
            return
        st.failed_checks += 1
        st.consecutive_failures += 1
        st.last_error = detail
        if st.consecutive_failures == 1:
            self.first_failure = self.clock()
        if st.status != "down" and st.consecutive_failures >= self.cfg.failures:
            st.status, self.down_since, st.last_outage_at = "down", getattr(self, "first_failure", self.clock()), \
                self.clock()
            self.event("outage_detected", detail=f"{st.consecutive_failures} consecutive failed checks: {detail}",
                       consecutive_failures=st.consecutive_failures)
        if st.status == "down":
            allowed, why = self.can_restart()
            if allowed:
                self.restart(detail)
            elif self.cfg.restart_cmd and not self.gave_up and "limit" in why:
                self.gave_up = True
                self.event("gave_up", detail=f"Stopped restarting: {why}. Manual action needed.",
                           attempts=len(self.restarts))
        self.write_state()

    def restart(self, reason: str) -> None:
        st = self.state
        self.restarts.append(self.clock())
        st.restarts_total += 1
        st.last_restart_at = self.clock()
        attempt = len(self.restarts)
        self.event("restart_attempted", detail=f"Restarting the API ({reason})", attempts=attempt)
        ran, out = self._run()
        if not ran:
            self.event("restart_failed", detail=f"Restart command failed: {out}", attempts=attempt)
            return
        self.sleep(self.cfg.grace)
        ok, detail = self._check()
        st.checks += 1
        if ok:
            downtime = self.clock() - (self.down_since or self.clock())
            self.event("restart_succeeded", detail=f"API answering after restart ({detail})", attempts=attempt,
                       downtime_s=round(downtime, 1))
            st.status, st.consecutive_failures, st.last_ok_at, st.last_error = "up", 0, self.clock(), None
            self.down_since = None
        else:
            self.event("restart_failed", detail=f"Still not answering after restart: {detail}", attempts=attempt)

    def loop(self) -> None:
        self.event("monitor_started", detail=f"checking every {self.cfg.interval:g} s; restart: "
                   f"{self.cfg.restart_cmd or 'off (alert only)'}")
        self.write_state()
        while not self.stopping:
            started = self.clock()
            try:
                self.tick()
            except Exception:                                  # the monitor itself must not die
                log.exception("monitor tick failed")
            self.sleep(max(1.0, self.cfg.interval - (self.clock() - started)))
        self.event("monitor_stopped", detail="stopped by signal")
        self.state.status = "stopped"
        self.write_state()


def default_restart_cmd() -> str | None:
    """Use the launchd agent when it is installed and loaded; otherwise alert only."""
    if sys.platform != "darwin":
        return None
    label = "com.qrintelliscan.backend"
    try:
        r = subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/{label}"], capture_output=True, timeout=5)
    except Exception:
        return None
    return f"launchctl kickstart -k gui/{os.getuid()}/{label}" if r.returncode == 0 else None


def run_forever(cfg: Config) -> None:
    d = state_dir()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.FileHandler(d / "monitor.log"), logging.StreamHandler()])
    m = Monitor(cfg, directory=d)

    def stop(*_):
        m.stopping = True
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    (d / "monitor.pid").write_text(str(os.getpid()))
    try:
        m.loop()
    finally:
        try:
            if (d / "monitor.pid").read_text().strip() == str(os.getpid()):
                (d / "monitor.pid").unlink()
        except OSError:
            pass

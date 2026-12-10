"""Command line for the independent monitor.

  cd backend
  .venv/bin/python -m monitor status                 # is it running? last heartbeat, outages, launchd agents
  .venv/bin/python -m monitor check                  # one health check now
  .venv/bin/python -m monitor start                  # run in the background (alert-only unless launchd is installed)
  .venv/bin/python -m monitor stop
  .venv/bin/python -m monitor run                    # foreground (what launchd runs)
  .venv/bin/python -m monitor install [--with-backend] [--port 8000]   # macOS launchd agents (optional supervisor)
  .venv/bin/python -m monitor uninstall
  .venv/bin/python -m monitor events [-n 20]

Options for run/start: --url, --interval, --failures, --restart-cmd, --max-restarts, --window, --cooldown, --grace.
"""
from __future__ import annotations

import argparse
import json
import os
import plistlib
import signal
import subprocess
import sys
import time
from pathlib import Path

from .monitor import BACKEND_DIR, Config, Monitor, default_restart_cmd, run_forever, state_dir

AGENTS = Path.home() / "Library" / "LaunchAgents"

# macOS privacy protection (TCC): programs started by launchd may not read these folders unless the Python binary
# was given access in System Settings. Without it the process blocks forever on its first file read (verified:
# uvicorn hung in open() of .venv/pyvenv.cfg when the project was in ~/Downloads).
PROTECTED = ("Desktop", "Documents", "Downloads", "Library/Mobile Documents")


def protected_location(path: Path, home: Path | None = None) -> str | None:
    home = (home or Path.home()).resolve()
    p = path.resolve()
    for name in PROTECTED:
        root = home / name
        if p == root or root in p.parents:
            return str(root).replace(str(home), "~", 1)
    return None
BACKEND_LABEL = "com.qrintelliscan.backend"
MONITOR_LABEL = "com.qrintelliscan.monitor"


def _cfg(a) -> Config:
    restart = a.restart_cmd if a.restart_cmd is not None else default_restart_cmd()
    if restart in ("", "none", "off"):
        restart = None
    return Config(url=a.url, interval=a.interval, failures=a.failures, restart_cmd=restart,
                  max_restarts=a.max_restarts, window=a.window, cooldown=a.cooldown, grace=a.grace)


def _args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--url", default=os.environ.get("MONITOR_URL", "http://127.0.0.1:8000/api/health/ready"))
    p.add_argument("--interval", type=float, default=float(os.environ.get("MONITOR_INTERVAL", 30)))
    p.add_argument("--failures", type=int, default=3)
    p.add_argument("--restart-cmd", default=os.environ.get("MONITOR_RESTART_CMD"),
                   help='Command that restarts the API, e.g. "launchctl kickstart -k gui/501/com.qrintelliscan.backend".'
                        ' Default: the launchd agent if installed, otherwise alert only. "none" disables restarts.')
    p.add_argument("--max-restarts", type=int, default=3)
    p.add_argument("--window", type=float, default=1800)
    p.add_argument("--cooldown", type=float, default=120)
    p.add_argument("--grace", type=float, default=20)


def _pid() -> int | None:
    try:
        pid = int((state_dir() / "monitor.pid").read_text().strip())
        os.kill(pid, 0)
        return pid
    except (OSError, ValueError):
        return None


def _launchd(label: str) -> str | None:
    if sys.platform != "darwin":
        return None
    r = subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/{label}"], capture_output=True, text=True)
    if r.returncode != 0:
        return None
    state = next((ln.split("=", 1)[1].strip() for ln in r.stdout.splitlines() if ln.strip().startswith("state =")),
                 "loaded")
    pid = next((ln.split("=", 1)[1].strip() for ln in r.stdout.splitlines() if ln.strip().startswith("pid =")), None)
    return f"{state}" + (f" (pid {pid})" if pid else "")


def cmd_status(a) -> int:
    d = state_dir()
    pid = _pid()
    print(f"Monitor process : {'running (pid %s)' % pid if pid else 'not running'}")
    try:
        st = json.loads((d / "state.json").read_text())
        age = time.time() - st.get("heartbeat_at", 0)
        print(f"Last heartbeat  : {int(age)} s ago  ·  API {st.get('status')}  ·  {st.get('url')}")
        print(f"Checks          : {st.get('checks')} ({st.get('failed_checks')} failed)  ·  restarts {st.get('restarts_total')}")
        print(f"Restarts via    : {st.get('supervisor') or 'none (alert only)'}")
        if st.get("last_error"):
            print(f"Last error      : {st['last_error']}")
    except (OSError, ValueError):
        print("Last heartbeat  : none (never started)")
    for label in (BACKEND_LABEL, MONITOR_LABEL):
        print(f"launchd {label.split('.')[-1]:<8}: {_launchd(label) or 'not installed'}")
    print(f"Data folder     : {d}")
    return 0


def cmd_check(a) -> int:
    ok, detail = Monitor(_cfg(a), directory=state_dir()).http_check()
    print(("UP   " if ok else "DOWN ") + f"{a.url} -> {detail}")
    return 0 if ok else 1


def cmd_start(a) -> int:
    if _pid():
        print(f"Already running (pid {_pid()}).")
        return 0
    argv = [sys.executable, "-m", "monitor", "run", "--url", a.url, "--interval", str(a.interval), "--failures",
            str(a.failures), "--max-restarts", str(a.max_restarts), "--window", str(a.window), "--cooldown",
            str(a.cooldown), "--grace", str(a.grace)]
    if a.restart_cmd is not None:
        argv += ["--restart-cmd", a.restart_cmd]
    log = open(state_dir() / "monitor.out.log", "a")
    p = subprocess.Popen(argv, cwd=BACKEND_DIR, stdout=log, stderr=log, stdin=subprocess.DEVNULL,
                         start_new_session=True)
    time.sleep(1.5)
    if p.poll() is not None:
        print("The monitor exited immediately - see", state_dir() / "monitor.out.log")
        return 1
    print(f"Monitor started (pid {p.pid}). Restarts: {_cfg(a).restart_cmd or 'off (alert only)'}")
    return 0


def cmd_stop(a) -> int:
    pid = _pid()
    if not pid:
        print("Not running.")
        return 0
    if _launchd(MONITOR_LABEL):
        print("The monitor is managed by launchd - use `python -m monitor uninstall` to stop it permanently.")
    os.kill(pid, signal.SIGTERM)
    for _ in range(20):
        time.sleep(0.25)
        if not _pid():
            break
    print("Stopped." if not _pid() else "Sent SIGTERM; still shutting down.")
    return 0


def _plist(label: str, args: list[str], log_name: str, keep_alive) -> dict:
    logs = BACKEND_DIR / "logs"
    logs.mkdir(exist_ok=True)
    return {"Label": label, "ProgramArguments": args, "WorkingDirectory": str(BACKEND_DIR), "RunAtLoad": True,
            "KeepAlive": keep_alive, "ThrottleInterval": 30, "ProcessType": "Background",
            "StandardOutPath": str(logs / f"{log_name}.out.log"), "StandardErrorPath": str(logs / f"{log_name}.err.log"),
            "EnvironmentVariables": {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin"}}


def cmd_install(a) -> int:
    if sys.platform != "darwin":
        print("launchd agents are macOS only. On Linux use the systemd units described in the README.")
        return 1
    where = protected_location(BACKEND_DIR)
    if where and not a.allow_protected_folder:
        print(f"The project is inside {where}, a folder macOS protects from background programs.\n"
              "A launchd agent started from here would hang on its first file read (no error is shown).\n\n"
              "Do one of these, then run install again:\n"
              "  1. Move the project to a folder such as ~/qr-intelliscan or ~/Developer/qr-intelliscan (recommended), or\n"
              "  2. Give Python Full Disk Access (System Settings → Privacy & Security → Full Disk Access) and add\n"
              "     --allow-protected-folder. Check afterwards with: python -m monitor status\n\n"
              "Until then you can run the monitor in a terminal with:  .venv/bin/python -m monitor start")
        return 2
    AGENTS.mkdir(parents=True, exist_ok=True)
    py = str(BACKEND_DIR / ".venv" / "bin" / "python")
    uid = os.getuid()
    restart = None
    if a.with_backend:
        # The backend agent starts the API at login. It is NOT KeepAlive: every restart goes through the monitor,
        # which applies the retry limit and cooldown (launchd alone would restart a crash loop forever).
        args = [py, "-m", "uvicorn", "main:app", "--host", a.host, "--port", str(a.port)]
        _write_and_load(BACKEND_LABEL, _plist(BACKEND_LABEL, args, "backend", False), uid)
        restart = f"launchctl kickstart -k gui/{uid}/{BACKEND_LABEL}"
    margs = [py, "-m", "monitor", "run", "--url", f"http://127.0.0.1:{a.port}/api/health/ready",
             "--restart-cmd", restart or "none"]
    _write_and_load(MONITOR_LABEL, _plist(MONITOR_LABEL, margs, "monitor", True), uid)
    print("Installed:", MONITOR_LABEL, "and " + BACKEND_LABEL if a.with_backend else "(alert only - add "
          "--with-backend to let launchd start the API and the monitor restart it)")
    return 0


def _write_and_load(label: str, plist: dict, uid: int) -> None:
    path = AGENTS / f"{label}.plist"
    subprocess.run(["launchctl", "bootout", f"gui/{uid}/{label}"], capture_output=True)
    with path.open("wb") as f:
        plistlib.dump(plist, f)
    r = subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(path)], capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"launchctl bootstrap {label} failed: {r.stderr.strip()}")


def cmd_uninstall(a) -> int:
    uid = os.getuid()
    for label in (MONITOR_LABEL, BACKEND_LABEL):
        subprocess.run(["launchctl", "bootout", f"gui/{uid}/{label}"], capture_output=True)
        p = AGENTS / f"{label}.plist"
        if p.exists():
            p.unlink()
            print("Removed", label)
    return 0


def cmd_events(a) -> int:
    p = state_dir() / "events.jsonl"
    if not p.exists():
        print("No events yet.")
        return 0
    for ln in p.read_text().splitlines()[-a.n:]:
        e = json.loads(ln)
        print(time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(e["ts"])), f"{e['event']:<18}", e.get("detail", ""))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m monitor", description="QR IntelliScan independent monitor")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("run", "start", "check"):
        _args(sub.add_parser(name))
    sub.add_parser("status")
    sub.add_parser("stop")
    sub.add_parser("uninstall")
    ev = sub.add_parser("events")
    ev.add_argument("-n", type=int, default=20)
    ins = sub.add_parser("install")
    ins.add_argument("--with-backend", action="store_true")
    ins.add_argument("--port", type=int, default=8000)
    ins.add_argument("--host", default="0.0.0.0")
    ins.add_argument("--allow-protected-folder", action="store_true",
                     help="Install even though the project is in Desktop/Documents/Downloads (only after granting "
                          "the Python program Full Disk Access)")
    a = ap.parse_args(argv)
    if a.cmd == "run":
        run_forever(_cfg(a))
        return 0
    return {"status": cmd_status, "check": cmd_check, "start": cmd_start, "stop": cmd_stop, "install": cmd_install,
            "uninstall": cmd_uninstall, "events": cmd_events}[a.cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())

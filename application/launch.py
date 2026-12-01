"""One-command launcher for the LogSight application.

Called by run.bat (Windows) and run.sh (Linux/macOS) with the interpreter of
application/.venv. It makes sure everything the app needs is in place, then
starts it:

1. Python packages: every pin in requirements.txt is installed at that version
   (pip runs only when something is missing or at the wrong version).
2. Dashboard: frontend/dist is (re)built with npm when it is missing or older
   than the frontend sources. Without Node.js an existing build is used as is.
3. Server: the API and the dashboard are served together by uvicorn at
   http://127.0.0.1:<port>, and the browser is opened once it answers.

Options: --port N, --host H, --no-browser, --skip-build, --check (prepare
everything, then exit without starting the server).
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
REQUIREMENTS = ROOT / "requirements.txt"
API_PREFIX = os.environ.get("LOGSIGHT_API_PREFIX", "/api/v1")
FRONTEND_INPUTS = ("src", "public", "index.html", "package.json", "package-lock.json",
                   "vite.config.ts", "tsconfig.json", "tsconfig.app.json", "tsconfig.node.json")


def say(msg: str) -> None:
    print(f"[logsight] {msg}", flush=True)


# --------------------------------------------------------------------------- python

def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def missing_requirements() -> list[str]:
    """Pins from requirements.txt that are absent or installed at another version."""
    from importlib import metadata

    installed = {_norm(d.metadata["Name"]): d.version for d in metadata.distributions()
                 if d.metadata["Name"]}
    missing = []
    for raw in REQUIREMENTS.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        match = re.match(r"^([A-Za-z0-9_.\-]+)\s*==\s*([^\s;]+)", line)
        if not match:
            continue
        name, version = match.groups()
        have = installed.get(_norm(name))
        # torch wheels report local versions such as 2.14.0+cpu
        if have is None or have.split("+")[0] != version:
            missing.append(f"{name}=={version} (installed: {have or 'none'})")
    return missing


def ensure_python_packages() -> None:
    if sys.version_info[:2] != (3, 10):
        say(f"warning: Python {sys.version.split()[0]} detected; the pins are tested on 3.10.")
    missing = missing_requirements()
    if not missing:
        say("Python packages: all requirements satisfied.")
        return
    say(f"Python packages: installing {len(missing)} missing/mismatched package(s)...")
    for item in missing[:10]:
        say(f"  - {item}")
    if len(missing) > 10:
        say(f"  ... and {len(missing) - 10} more")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--upgrade", "pip"])
    subprocess.check_call([sys.executable, "-m", "pip", "install", "-r", str(REQUIREMENTS)])


# --------------------------------------------------------------------------- frontend

def _newest_mtime(paths) -> float:
    newest = 0.0
    for p in paths:
        if p.is_file():
            newest = max(newest, p.stat().st_mtime)
        elif p.is_dir():
            for f in p.rglob("*"):
                if f.is_file():
                    newest = max(newest, f.stat().st_mtime)
    return newest


def _npm(*args: str) -> None:
    npm = shutil.which("npm")
    # npm is a .cmd script on Windows, which needs the shell to run.
    subprocess.check_call([npm, *args], cwd=FRONTEND, shell=(os.name == "nt"))


def ensure_dashboard(skip_build: bool) -> None:
    index = FRONTEND / "dist" / "index.html"
    have_build = index.is_file()
    stale = (not have_build) or _newest_mtime(FRONTEND / p for p in FRONTEND_INPUTS) > index.stat().st_mtime
    if skip_build or not stale:
        say("Dashboard: using the existing build in frontend/dist." if have_build
            else "Dashboard: no build found and --skip-build given; only the API will be served.")
        return
    if shutil.which("npm") is None:
        if have_build:
            say("Dashboard: sources changed but Node.js/npm is not installed; serving the existing build.")
            return
        raise SystemExit("[logsight] The dashboard is not built and npm was not found. "
                         "Install Node.js 22 (https://nodejs.org) and run again.")
    lock_marker = FRONTEND / "node_modules" / ".package-lock.json"
    lock = FRONTEND / "package-lock.json"
    if not lock_marker.is_file() or lock.stat().st_mtime > lock_marker.stat().st_mtime:
        say("Dashboard: installing frontend packages (npm ci)...")
        _npm("ci")
    say("Dashboard: building (npm run build)...")
    _npm("run", "build")


# --------------------------------------------------------------------------- server

def _port_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, port))
            return True
        except OSError:
            return False


def _open_when_ready(url: str, health: str) -> None:
    for _ in range(240):
        try:
            with urllib.request.urlopen(health, timeout=1):
                webbrowser.open(url)
                return
        except Exception:
            time.sleep(0.5)


def serve(host: str, port: int, browser: bool) -> int:
    if not _port_free(host, port):
        original = port
        while not _port_free(host, port) and port < original + 20:
            port += 1
        say(f"Port {original} is busy; using {port}.")
    url = f"http://{host}:{port}/"
    say(f"Starting LogSight at {url}  (API docs: {url}docs). Press Ctrl+C to stop.")
    say("The first analysis downloads the Sentence-BERT model (~90 MB) once; "
        "after that the app works offline.")
    if browser:
        threading.Thread(target=_open_when_ready,
                         args=(url, f"{url.rstrip('/')}{API_PREFIX}/health"), daemon=True).start()
    try:
        return subprocess.call([sys.executable, "-m", "uvicorn", "app.main:app",
                                "--host", host, "--port", str(port)], cwd=BACKEND)
    except KeyboardInterrupt:
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--skip-build", action="store_true", help="never run npm")
    parser.add_argument("--check", action="store_true", help="prepare everything, do not start")
    args = parser.parse_args()

    os.chdir(ROOT)
    ensure_python_packages()
    ensure_dashboard(args.skip_build)
    if args.check:
        say("Everything is in place.")
        return 0
    return serve(args.host, args.port, not args.no_browser)


if __name__ == "__main__":
    sys.exit(main())

"""Foreground dashboard process. A per-user lock and stop request avoid signalling PIDs."""
import errno
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

import click
from filelock import FileLock, Timeout

from .branding import greet, print_header
from .installation import current
from .paths import DASHBOARD, data_dir, read_state, write_state


def runtime():
    path = data_dir() / "runtime"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def database_path():
    return Path(os.getenv("DEPLOYR_DB_PATH") or data_dir() / "deployr.db").expanduser().absolute()


def ready(url):
    try:
        with build_opener(ProxyHandler({})).open(url + "/api", timeout=1) as response:
            return json.load(response).get("status") == "ok"
    except (OSError, ValueError, AttributeError):
        return False


def running(*, starting=False):
    folder = runtime()
    try:
        with FileLock(str(folder / "server.lock"), timeout=0):
            return None
    except Timeout:
        state = read_state(folder / "server.json")
        port = state.get("port")
        if isinstance(port, int) and 0 < port < 65536:
            url = f"http://127.0.0.1:{port}"
            if ready(url):
                return dict(state, url=url)
        if starting:
            return None
        raise click.ClickException("Dashboard is busy or starting. Retry deployr status.") from None


def stop_dashboard():
    state = running()
    if not state:
        return False
    folder = runtime()
    write_state(folder / "stop.json", {"instance": state["instance"]})
    try:
        with FileLock(str(folder / "server.lock"), timeout=10):
            return True
    except Timeout as exc:
        raise click.ClickException("Dashboard did not stop within 10 seconds.") from exc


def open_default_browser(url):
    """Hand the URL to the desktop without trying browsers by name."""
    if sys.platform == "win32":
        os.startfile(url)
        return
    if sys.platform == "darwin":
        command = ["open", url]
    elif shutil.which("gio"):
        command = ["gio", "open", url]
    else:
        command = ["xdg-open", url]
    subprocess.run(command, check=True, timeout=5, stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def show(url, no_browser, logo):
    if logo:
        print_header()
    try:
        greet(current())
    except OSError:
        click.echo("Could not record the first-launch greeting.", err=True)
    click.echo(f"Dashboard: {url}")
    if no_browser or (sys.platform.startswith("linux") and not
                      (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY"))):
        return
    try:
        open_default_browser(url)
    except (OSError, subprocess.SubprocessError):
        click.echo("Open the local URL in your browser.", err=True)


def launch_dashboard(port, no_browser, *, logo=False):
    if not (DASHBOARD / "app.py").is_file():
        raise click.ClickException("Missing dashboard files. Reinstall Deployr.")
    # Only the dashboard process changes import paths and cwd. Leave CLI invocations untouched.
    env = dict(os.environ, DEPLOYR_DB_PATH=str(database_path()), PYTHONDONTWRITEBYTECODE="1")
    flags = ["-I"] if sys.flags.isolated else []
    args = [sys.executable, *flags, "-B", "-m", "deployr.server", str(port or 0), str(int(no_browser))]
    if logo:
        args.append("--logo")
    if os.name == "nt":
        raise SystemExit(subprocess.call(args, cwd=DASHBOARD, env=env))
    os.chdir(DASHBOARD)
    os.execve(sys.executable, args, env)


def application():
    sys.path.insert(0, str(DASHBOARD))
    from app import app
    import db
    from routes import tools
    from sqlalchemy.exc import SQLAlchemyError

    with app.app_context():
        try:
            db.init_db()
        except SQLAlchemyError as exc:
            tools.DB_OK = False
            raise click.ClickException("Database unavailable. Check configuration and access.") from exc
        tools.DB_OK = True
    return app


def serve(folder, port, no_browser, logo):
    from waitress import create_server
    app = application()
    try:
        http = create_server(app, host="127.0.0.1", port=port or 8765)
    except OSError as exc:
        if exc.errno != errno.EADDRINUSE:
            raise
        if port:
            raise click.ClickException(f"Port {port} is in use. Choose another --port.") from exc
        http = create_server(app, host="127.0.0.1", port=0)
    instance = uuid.uuid4().hex
    url = f"http://127.0.0.1:{http.effective_port}"
    thread = threading.Thread(target=http.run, daemon=True)
    thread.start()
    try:
        if not ready(url):
            raise click.ClickException("Dashboard readiness check failed.")
        write_state(folder / "server.json", {"port": int(http.effective_port), "instance": instance})
        show(url, no_browser, logo)
        while read_state(folder / "stop.json").get("instance") != instance:
            if not thread.is_alive():
                raise click.ClickException("Dashboard server stopped unexpectedly.")
            time.sleep(0.2)
    finally:
        http.task_dispatcher.shutdown()
        http.close()
        for name in ("server.json", "stop.json"):
            (folder / name).unlink(missing_ok=True)


def run(port, no_browser, logo):
    folder = runtime()
    try:
        with FileLock(str(folder / "server.lock"), timeout=0):
            (folder / "server.json").unlink(missing_ok=True)
            serve(folder, port, no_browser, logo)
    except Timeout:
        for _ in range(100):
            state = running(starting=True)
            if state:
                if port and port != state["port"]:
                    raise click.ClickException("Dashboard already running. Use deployr restart --port.")
                show(state["url"], no_browser, logo)
                return
            time.sleep(0.1)
        raise click.ClickException("Dashboard is busy. Retry deployr status.")


if __name__ == "__main__":
    try:
        run(int(sys.argv[1]), bool(int(sys.argv[2])), "--logo" in sys.argv[3:])
    except click.ClickException as error:
        error.show()
        sys.exit(error.exit_code)
    except KeyboardInterrupt:
        sys.exit(0)

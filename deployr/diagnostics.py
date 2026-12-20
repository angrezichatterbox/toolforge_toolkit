"""Read-only, local prerequisite checks."""
import importlib.util
import os
import shutil
import sys
from pathlib import Path

from .paths import DASHBOARD, data_dir, read_state


def checks():
    yield "Python", sys.version.split()[0], sys.version_info >= (3, 10), "Use Python 3.10+ for the dashboard."
    for name in ("pip", "venv", "sqlite3", "flask", "waitress"):
        yield name, "", importlib.util.find_spec(name) is not None, f"Check {name} in the active Python environment."
    files = ("app.py", "frontend/index.html", "frontend/app.js", "frontend/styles.css", "frontend/static/toolforge.png")
    yield "Resources", "", all((DASHBOARD / f).is_file() for f in files), "Reinstall Deployr."
    path = data_dir()
    while not path.exists() and path != path.parent:
        path = path.parent
    yield "Data directory", "", path.is_dir() and os.access(path, os.W_OK), "Check user directory permissions."
    for tool in ("git", "ssh", "scp", "ssh-keygen"):
        yield tool, "", bool(shutil.which(tool)), f"Install {'Git' if tool == 'git' else 'OpenSSH'} for remote actions."
    try:
        config = read_state(Path.home() / ".toolforge_config.json")
    except OSError:
        config = {}
    yield "Toolforge settings", "", bool(config.get("username")), "Run deployr configure."

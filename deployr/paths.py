"""User data lives outside the launcher, its environments and its working directory."""
import json
import os
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

DASHBOARD = Path(__file__).resolve().parent / "_dashboard"


def data_dir():
    if sys.platform == "win32":
        return Path(os.getenv("LOCALAPPDATA") or Path.home() / "AppData/Local") / "Deployr/data"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/Deployr"
    return Path.home() / ".local/share/deployr"


def read_state(path):
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        return state if isinstance(state, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}


def write_state(path, state):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False, encoding="utf-8") as tmp:
        json.dump(state, tmp)
    os.replace(tmp.name, path)

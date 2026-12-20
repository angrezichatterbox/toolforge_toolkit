"""Installer identity and display-only upgrade commands."""
import hashlib
import os
import shlex
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from . import installed_version
from .paths import data_dir

NPM_PACKAGE = "@deployr-team/deployr"


@dataclass(frozen=True)
class Installation:
    method: str
    version: str
    directory: Path

    @property
    def cache(self):
        return self.directory / "updates.json"

    def command(self, pin=None):
        if self.method in ("npm", "npx"):
            prefix = "npx" if self.method == "npx" else "npm install -g"
            return f"{prefix} {NPM_PACKAGE}@{pin or 'latest'}"
        if self.method == "pipx":
            return f'pipx install --force "deployr=={pin}"' if pin else "pipx upgrade deployr"
        if self.method == "uv":
            return f'uv tool install --force "deployr=={pin}"' if pin else "uv tool upgrade deployr"
        if self.method == "pip":
            args = [sys.executable, "-m", "pip", "install", "--upgrade",
                    "deployr" + (f"=={pin}" if pin else "")]
            return subprocess.list2cmdline(args) if os.name == "nt" else shlex.join(args)
        return "See the Deployr installation guide to select your package manager."


def current():
    prefix = Path(sys.prefix)
    wrapper = os.environ.get("DEPLOYR_INSTALLER")
    if wrapper in ("npm", "npx") and os.environ.get("DEPLOYR_NPM_VERSION") == installed_version():
        method = wrapper
        identity = NPM_PACKAGE
    else:
        identity = str(prefix)
        if (prefix / "pipx_metadata.json").exists():
            method = "pipx"
        elif (prefix / "uv-receipt.toml").exists():
            method = "uv"
        else:
            from importlib.metadata import distribution
            installer = (distribution("deployr").read_text("INSTALLER") or "").strip()
            method = "pip" if installer in ("pip", "uv") else "unknown"
    key = hashlib.sha256(f"{method}:{identity}".encode()).hexdigest()[:20]
    return Installation(method, installed_version(), data_dir() / "installations" / key)

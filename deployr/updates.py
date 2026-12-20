"""Registry checks for the interactive menu. No installer commands are executed."""
import json
import os
import platform
import re
import subprocess
import threading
import time
from urllib.request import urlopen

from filelock import FileLock, Timeout
from packaging.specifiers import SpecifierSet
from packaging.version import Version

from .installation import NPM_PACKAGE
from .paths import read_state, write_state

DAY = 86400
STABLE = re.compile(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)")


def compatible(spec, runtime):
    try:
        return runtime in SpecifierSet(spec or "")
    except (TypeError, ValueError):
        return False


def latest_python(releases):
    candidates = [v for v, files in releases.items() if STABLE.fullmatch(v)
                  and any(not f.get("yanked") and compatible(f.get("requires_python"), platform.python_version())
                          for f in files)]
    return max(candidates, key=Version)


def latest_node(versions, node):
    candidates = {
        v: meta.get("engines", {}).get("node", "*")
        for v, meta in versions.items()
        if STABLE.fullmatch(v) and not meta.get("deprecated")
        and compatible(meta.get("deployrPython"), platform.python_version())
    }
    result = subprocess.run(
        [os.environ["DEPLOYR_NODE"], os.environ["DEPLOYR_SEMVER_HELPER"]],
        input=json.dumps({"node": node, "candidates": candidates}),
        capture_output=True, text=True, check=True, timeout=4,
    )
    version = result.stdout.strip()
    if version not in candidates:
        raise ValueError("No compatible npm release")
    return version


def lookup(install):
    node = install.method in ("npm", "npx")
    url = ("https://registry.npmjs.org/" + NPM_PACKAGE.replace("/", "%2F")
           if node else "https://pypi.org/pypi/deployr/json")
    with urlopen(url, timeout=4) as response:
        data = json.loads(response.read(8 * 1024 * 1024))
    if node:
        latest = latest_node(data["versions"], os.environ["DEPLOYR_NODE_VERSION"])
        default = data.get("dist-tags", {}).get("latest")
    else:
        latest = latest_python(data["releases"])
        default = data["info"]["version"]
    return latest, default != latest


def cached(install):
    state = read_state(install.cache)
    if not isinstance(state.get("latest"), str) or not STABLE.fullmatch(state["latest"]):
        return {"enabled": state.get("enabled") is not False}
    for key in ("checked", "shown_at"):
        value = state.get(key)
        if not isinstance(value, (int, float)) or not 0 < value <= time.time():
            state.pop(key, None)
    return state


def lock(install):
    install.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    return FileLock(str(install.cache.with_suffix(".lock")), timeout=1)


def preference(install, enabled):
    with lock(install):
        state = cached(install)
        state["enabled"] = enabled
        write_state(install.cache, state)


def due(state):
    return state.get("enabled", True) and time.time() - state.get("checked", 0) >= DAY


def refresh(install, force=False):
    # Serialize checks separately so reading a cached hint never waits on a network call.
    install.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with FileLock(str(install.cache.with_suffix(".checking")), timeout=0):
        state = cached(install)
        if not force and not due(state):
            return state.get("latest")
        latest, pin = lookup(install)
        with lock(install):
            state = cached(install)
            state.update(latest=latest, pin=pin, checked=time.time())
            write_state(install.cache, state)
        return latest


def command(install, state):
    version = state.get("latest", "")
    if state.get("pin") and STABLE.fullmatch(version) and Version(version) > Version(install.version):
        return install.command(version)
    return install.command()


def take_notice(install):
    with lock(install):
        state = cached(install)
        version = state.get("latest", "")
        if not state.get("enabled", True) or not STABLE.fullmatch(version):
            return None
        if Version(version) <= Version(install.version):
            if "shown" in state:
                state.pop("shown")
                state.pop("shown_at", None)
                write_state(install.cache, state)
            return None
        if due(state):
            return None
        if state.get("shown") == version and time.time() - state.get("shown_at", 0) < DAY:
            return None
        state.update(shown=version, shown_at=time.time())
        write_state(install.cache, state)
        return f"Deployr {install.version} -> {version} available\nRun: {command(install, state)}"


CHECK_ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, Timeout, subprocess.SubprocessError)


def start_background(install):
    def check():
        try:
            refresh(install)
        except CHECK_ERRORS:
            # Automatic checks are best-effort. Explicit checks report failures.
            return

    if due(cached(install)):
        threading.Thread(target=check, daemon=True).start()

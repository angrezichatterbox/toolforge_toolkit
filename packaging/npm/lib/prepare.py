"""Prepare a private environment and return its absolute executable as JSON."""
import errno
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def bundled_wheel(version):
    vendor = Path(__file__).resolve().parents[1] / "vendor"
    filename = f"deployr-{version}-py3-none-any.whl"
    wheel = vendor / filename
    try:
        manifest = json.loads((vendor / "checksums.json").read_text(encoding="utf-8"))
        checksum = hashlib.sha256(wheel.read_bytes()).hexdigest()
        if isinstance(manifest, dict) and manifest.get(filename) == checksum:
            return wheel, checksum
    except (ValueError, OSError) as error:
        raise SystemExit("Missing or invalid Deployr bundle. Reinstall the npm package.") from error
    raise SystemExit("Deployr wheel checksum mismatch. Reinstall the npm package.")


def cache_directory(version, checksum):
    home = Path.home()
    if sys.platform == "win32":
        root = Path(os.getenv("LOCALAPPDATA") or home / "AppData/Local") / "Deployr"
    elif sys.platform == "darwin":
        root = home / "Library/Caches/Deployr"
    else:
        cache = Path(os.getenv("XDG_CACHE_HOME", ""))
        root = (cache if cache.is_absolute() else home / ".cache") / "deployr"
    identity = [sys.executable, sys.version, platform.machine(), checksum]
    key = hashlib.sha256(json.dumps(identity).encode()).hexdigest()[:32]
    directory = root / "npm" / f"{version}-{key}"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = directory.lstat()
    if directory.is_symlink() or (os.name == "posix" and
                                  (info.st_uid != os.getuid() or info.st_mode & 0o077)):
        raise SystemExit("Unsafe Deployr cache. Use a private cache directory.")
    return directory


def progress(message):
    print(message, file=sys.stderr, flush=True)


def lock_installation(stream):
    # Both locks release automatically on close, even after a killed installer.
    if os.name != "nt":
        import fcntl
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            progress("Waiting for another Deployr setup to finish...")
            fcntl.flock(stream, fcntl.LOCK_EX)
        return
    import msvcrt
    waiting = False
    while True:
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            return
        except PermissionError:
            if not waiting:
                progress("Waiting for another Deployr setup to finish...")
                waiting = True
            time.sleep(0.2)


def succeeds(python, *args):
    try:
        result = subprocess.run([python, "-I", *args], stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
    except OSError:
        return False
    return result.returncode == 0


def support_hint(module):
    if sys.platform.startswith("linux") and Path("/etc/debian_version").exists():
        fix = "Run: sudo apt install python3-venv"
    elif sys.platform.startswith("linux") and Path("/etc/fedora-release").exists():
        fix = "Run: sudo dnf install python3 python3-pip"
    elif module == "pip":
        command = "py -3" if os.name == "nt" else "python3"
        fix = f"For user-managed Python, run: {command} -m ensurepip --upgrade"
    else:
        fix = "Install Python with venv and pip from https://www.python.org/downloads/"
    return f"Python {module} is missing.\n{fix}"


def executable(directory):
    return directory / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def verified(python, version):
    check = ("import sys, deployr.launcher; "
             "sys.exit(sys.prefix == sys.base_prefix or deployr.installed_version() != sys.argv[1])")
    return succeeds(python, "-c", check, version)


def failure_hint(stderr, fallback=None):
    # Never echo raw pip errors. Index URLs can include credentials.
    message = stderr.lower()
    if b"no space left" in message or b"disk full" in message:
        return "Not enough disk space. Free space in your user cache."
    if b"permission denied" in message or b"access is denied" in message:
        return "Cannot write to the Deployr cache. Check your user directory permissions."
    if any(text in message for text in (b"network", b"name resolution", b"could not fetch url",
                                        b"connection", b"timed out", b"certificate verify failed")):
        return "Cannot reach the Python package index. Check your connection and index settings."
    return fallback or "Cannot install Deployr dependencies. Check your Python package index."


def install(directory, wheel, version):
    progress(f"Creating Deployr {version} environment with Python {platform.python_version()}...")
    creation = subprocess.run([sys.executable, "-I", "-m", "venv", directory], capture_output=True)
    if creation.returncode:
        raise SystemExit(failure_hint(creation.stderr, support_hint("venv")))
    python = executable(directory)
    if not succeeds(python, "-m", "pip", "--version"):
        raise SystemExit(support_hint("pip"))
    # Ignore user pip destinations. Keep index and local wheelhouse settings.
    for key in ("PIP_TARGET", "PIP_PREFIX", "PIP_ROOT", "PIP_USER", "PIP_PYTHON"):
        os.environ.pop(key, None)
    os.environ["PIP_CONFIG_FILE"] = os.devnull
    pip = ["-m", "pip", "--require-virtualenv", "--disable-pip-version-check", "--no-input"]
    progress("Installing Python dependencies... First setup may take a minute.")
    result = subprocess.run([python, "-I", *pip, "install", wheel], capture_output=True)
    if result.returncode:
        raise SystemExit(failure_hint(result.stderr))
    progress("Verifying Deployr...")
    if not succeeds(python, *pip, "check") or not verified(python, version):
        raise SystemExit("Deployr verification failed. Reinstall the npm package.")


def prepared_python(cache, version):
    try:
        name = (cache / "ready").read_text(encoding="utf-8")
    except (FileNotFoundError, UnicodeDecodeError):
        return None
    if not re.fullmatch(r"env-[a-z0-9_]+", name):
        return None
    python = executable(cache / name)
    return python if verified(python, version) else None


def prepare(version):
    wheel, checksum = bundled_wheel(version)
    cache = cache_directory(version, checksum)
    marker = cache / "ready"
    with (cache / "install.lock").open("a+b") as stream:
        stream.seek(0)
        lock_installation(stream)
        python = prepared_python(cache, version)
        if python:
            return python

        # A venv contains absolute paths. Publish its name instead of moving it.
        directory = Path(tempfile.mkdtemp(prefix="env-", dir=cache))
        try:
            install(directory, wheel, version)
        except (SystemExit, OSError, KeyboardInterrupt):
            shutil.rmtree(directory, ignore_errors=True)
            raise
        pending = cache / "pending"
        pending.write_text(directory.name, encoding="utf-8")
        pending.replace(marker)
        return executable(directory)


if __name__ == "__main__":
    try:
        print(json.dumps(str(prepare(sys.argv[1]))))
    except SystemExit as error:
        print(error)
        sys.exit(1)
    except OSError as error:
        if error.errno == errno.ENOSPC:
            print("Not enough disk space. Free space in your user cache.")
        elif isinstance(error, PermissionError):
            print("Cannot write to the Deployr cache. Check your user directory permissions.")
        else:
            print("Cannot prepare the Deployr cache. Check free space and directory permissions.")
        sys.exit(1)

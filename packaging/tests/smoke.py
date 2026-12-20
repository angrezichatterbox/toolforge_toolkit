"""Test installed archives in a temporary home, always outside the checkout."""
import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "dist"
WINDOWS = os.name == "nt"


def dashboard_browser(url, executable):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=executable)
        page = browser.new_page()
        page.set_default_timeout(8000)
        page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url)
                   else route.abort())
        page.goto(url)
        assert page.title() == "Deployr"
        page.locator("#settingsBtn").click()
        page.locator("#settingsModal").wait_for(state="visible")
        browser.close()


def request(url, payload=None):
    data = json.dumps(payload).encode() if payload else None
    req = urllib.request.Request(url, data, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as response:
        return json.load(response)


def check_dashboard(run, command, expected_tool, browser, executable):
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    process = subprocess.Popen([command, "--no-browser", "--port", str(port)])
    try:
        for _ in range(200):
            if process.poll() is not None:
                raise RuntimeError(f"Server exited before readiness: {process.returncode}")
            try:
                if request(url + "/api")["status"] == "ok":
                    break
            except OSError:
                time.sleep(0.1)
        else:
            raise TimeoutError("No local dashboard response")
        assert url in run(command, "status")
        assert url in run(command, "--no-browser")
        assert "Goodbye" in run(command, "cli", input="8\n")
        for path in ["/", "/styles.css", "/app.js", "/static/toolforge.png"]:
            with urllib.request.urlopen(url + path, timeout=5) as response:
                assert response.status == 200 and response.read(1)
        tools = request(url + "/api/tools")
        assert "error" not in tools, tools
        if expected_tool:
            assert [t["id"] for t in tools["tools"]] == [expected_tool]
            return expected_tool
        assert tools["tools"] == []
        if browser:
            dashboard_browser(url, executable)
        saved = request(url + "/api/tools", {"git_url": "https://example.org/demo/sample.git", "tool": "demo"})
        assert saved["success"]
        return saved["tool"]["id"]
    finally:
        try:
            run(command, "stop")
            process.wait(timeout=15)
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)


def upgrade_bundle(directory, version):
    """Create a local patch candidate. Never upload or use it as a release artifact."""
    base, patch = version.rsplit(".", 1)
    target = f"{base}.{int(patch) + 1}"
    subprocess.run([sys.executable, "packaging/build/artifacts.py", "--out", directory,
                    "--version", target], cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
    return target


def smoke(root, options):
    def run(*args, input=""):
        return subprocess.run(args, input=input, check=True, text=True,
                              stdout=subprocess.PIPE, timeout=240).stdout

    version = json.loads((DIST / "release-manifest.json").read_text())["version"]
    patch = root / "upgrade"
    if options.upgrade:
        upgraded = upgrade_bundle(patch, version)

    if options.browser and not options.chromium:
        if WINDOWS:
            cache = Path(os.environ["LOCALAPPDATA"])
        elif sys.platform == "darwin":
            cache = Path.home() / "Library/Caches"
        else:
            cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(cache / "ms-playwright"))
    os.chdir(root)
    os.environ.update(HOME=str(root), USERPROFILE=str(root), LOCALAPPDATA=str(root / "Local"),
                      XDG_CACHE_HOME=str(root / "cache"), npm_config_cache=str(root / "npm-cache"), npm_config_audit="false",
                      npm_config_fund="false", PYTHONUTF8="1", PIP_DISABLE_PIP_VERSION_CHECK="1")
    for key in list(os.environ):
        if key.startswith(("DEPLOYR_", "TOOLFORGE_")) or key in ("PYTHONPATH", "GITHUB_TOKEN"):
            del os.environ[key]
    settings = root / ".toolforge_config.json"
    seed = json.dumps({"username": "sample", "bastion_host": "example.org", "tool_name": "demo"})
    settings.write_text(seed)
    wheel, = DIST.glob("*.whl")
    tgz, = DIST.glob("*.tgz")
    run(sys.executable, "-m", "venv", "pip-env")
    bindir = root / "pip-env" / ("Scripts" if WINDOWS else "bin")
    install = [bindir / ("python.exe" if WINDOWS else "python"), "-m", "pip", "install"]
    pip = bindir / ("deployr.exe" if WINDOWS else "deployr")
    if options.upgrade:
        run(*install, "click>=8.1")
        run(*install, "--no-deps", "--only-binary=:all:", "--require-hashes", "-r",
            ROOT / "packaging/tests/legacy.txt")
        assert "Goodbye" in run(pip, input="8\n")
    run(*install, "--upgrade", wheel)
    expected = "deployr, version " + version
    assert run(pip, "--version").strip() == expected
    assert "Resources" in run(pip, "doctor")
    saved = check_dashboard(run, pip, None, options.browser, options.chromium)
    prefix = root / "node"
    npm_install = [shutil.which("npm"), "install", "-g", "--prefix", prefix, "--ignore-scripts"]
    run(*npm_install, tgz)
    npm = prefix / ("deployr.cmd" if WINDOWS else "bin/deployr")
    assert run(npm, "--version").strip() == expected
    if options.upgrade:
        run(*install, "--upgrade", *patch.glob("*.whl"))
        assert run(pip, "--version").strip() == f"deployr, version {upgraded}"
        check_dashboard(run, pip, saved, False, None)
        check_dashboard(run, npm, saved, False, None)
        run(*npm_install, *patch.glob("*.tgz"))
        assert run(npm, "--version").strip() == f"deployr, version {upgraded}"
    os.environ["PIP_NO_INDEX"] = "1"
    os.environ.pop("PIP_FIND_LINKS", None)
    (root / "deployr.py").write_text('raise RuntimeError("Untrusted import path")')
    os.environ["PYTHONPATH"] = str(root)
    check_dashboard(run, npm, saved, False, None)
    assert run(shutil.which("npx"), "--yes", f"--package={tgz}", "deployr", "--version").strip() == expected
    assert settings.read_text() == seed
    print(f"Verified {version} via pip, npm and npx. Dashboard and CLI shared user data.")
    if options.upgrade:
        print(f"Verified pip 1.1.1 -> {version} -> {upgraded} and npm {version} -> {upgraded}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", action="store_true")
    parser.add_argument("--upgrade", action="store_true", help="Test legacy and patch upgrades")
    parser.add_argument("--chromium", help="Optional local Chromium executable")
    args = parser.parse_args()
    previous = Path.cwd()
    with TemporaryDirectory(prefix="Deployr ü ") as folder:
        try:
            smoke(Path(folder), args)
        finally:
            os.chdir(previous)

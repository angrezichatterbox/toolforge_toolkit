from pathlib import Path

import pytest

from deployr import server


def test_stale_instance_is_not_stopped(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "runtime", lambda: tmp_path)
    server.write_state(tmp_path / "server.json", {"url": "http://127.0.0.1:8765", "pid": 1})
    assert not server.running()
    assert not server.stop_dashboard()


def test_relative_database_path_resolved_before_launch(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DEPLOYR_DB_PATH", "local.sqlite")
    assert Path(server.database_path()) == tmp_path / "local.sqlite"


def test_isolated_dashboard_preserves_isolation(monkeypatch, tmp_path):
    from types import SimpleNamespace
    (tmp_path / "app.py").touch()
    monkeypatch.setattr(server, "DASHBOARD", tmp_path)
    monkeypatch.setattr(server.sys, "flags", SimpleNamespace(isolated=True))
    monkeypatch.setattr(server.os, "chdir", lambda p: None)
    observed = []
    monkeypatch.setattr(server.os, "execve", lambda path, argv, env: observed.extend(argv))
    monkeypatch.setattr(server.subprocess, "call",
                        lambda argv, **kwargs: observed.extend(argv) or 0)
    try:
        server.launch_dashboard(8765, True)
    except SystemExit as error:
        assert error.code == 0
    assert observed[1:5] == ["-I", "-B", "-m", "deployr.server"]


def test_locked_dashboard_is_not_reported_stopped(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "runtime", lambda: tmp_path)
    monkeypatch.setattr(server, "ready", lambda url: False)
    server.write_state(tmp_path / "server.json", {"port": 8765, "instance": "running"})
    with server.FileLock(str(tmp_path / "server.lock")):
        with pytest.raises(server.click.ClickException, match="busy"):
            server.stop_dashboard()


@pytest.mark.parametrize("platform,has_gio,opener", [
    ("linux", True, ["gio", "open"]),
    ("linux", False, ["xdg-open"]),
    ("darwin", True, ["open"]),
    ("win32", False, []),
])
def test_default_browser_uses_system_handler(monkeypatch, platform, has_gio, opener):
    calls = []
    url = "http://127.0.0.1:8765"
    monkeypatch.setattr(server.sys, "platform", platform)
    monkeypatch.setenv("BROWSER", "firefox")
    monkeypatch.setattr(server.shutil, "which", lambda name: name if has_gio else None)
    monkeypatch.setattr(server.subprocess, "run", lambda args, **kw: calls.append(args))
    monkeypatch.setattr(server.os, "startfile", lambda path: calls.append([path]), raising=False)
    server.open_default_browser(url)
    assert calls == [[*opener, url]]


@pytest.mark.parametrize("display,no_browser", [(False, False), (True, True), (True, False)])
def test_browser_launch_respects_headless_mode_and_reports_failure(
        monkeypatch, capsys, display, no_browser):
    url = "http://127.0.0.1:8765"
    calls = []

    def unavailable(target):
        calls.append(target)
        raise FileNotFoundError

    monkeypatch.setattr(server.sys, "platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0" if display else "")
    monkeypatch.setattr(server, "open_default_browser", unavailable)
    server.show(url, no_browser=no_browser, logo=False)
    output = capsys.readouterr()
    assert url in output.out
    expected = display and not no_browser
    assert calls == ([url] if expected else [])
    assert ("Open the local URL" in output.err) == expected

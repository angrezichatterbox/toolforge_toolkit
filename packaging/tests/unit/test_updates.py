import shutil
from pathlib import Path
from unittest.mock import Mock

import pytest
from click.testing import CliRunner

from deployr import updates
from deployr.installation import Installation
from deployr.paths import read_state, write_state


@pytest.fixture
def node_helper(monkeypatch):
    helper = Path(__file__).resolve().parents[2] / "npm/lib/compatible.js"
    monkeypatch.setenv("DEPLOYR_NODE", shutil.which("node"))
    monkeypatch.setenv("DEPLOYR_SEMVER_HELPER", str(helper))


@pytest.fixture
def install(tmp_path):
    return Installation("pip", "2.0.9", tmp_path)


def test_pypi_stable_compatible_not_yanked():
    releases = {
        "2.0.10": [{"requires_python": ">=3.9"}],
        "2.0.9": [{}],
        "3.0.0": [{"yanked": True}],
        "4.0.0a1": [{}],
        "5.0.0": [{"requires_python": ">=100"}],
        "bogus": [{}],
    }
    assert updates.latest_python(releases) == "2.0.10"


def test_npm_stable_compatible(node_helper):
    versions = {"2.1.0": {}, "3.0.0": {"engines": {"node": ">=99"}},
                "3.0.1": {"deprecated": "withdrawn"}, "3.0.2-beta": {}}
    assert updates.latest_node(versions, "22.14.0") == "2.1.0"


def test_notice_and_manual_refresh(install, monkeypatch):
    remote = Mock(return_value=("2.0.10", False))
    monkeypatch.setattr(updates, "lookup", remote)
    assert updates.refresh(install) == "2.0.10"
    updates.refresh(install)
    remote.assert_called_once()
    assert "2.0.10" in updates.take_notice(install)
    assert not updates.take_notice(install)
    updates.preference(install, False)
    updates.refresh(install)
    remote.assert_called_once()
    updates.refresh(install, force=True)
    assert remote.call_count == 2
    remote.side_effect = OSError("offline")
    with pytest.raises(OSError):
        updates.refresh(install, force=True)
    assert read_state(install.cache)["latest"] == "2.0.10"


@pytest.mark.parametrize("method, command", [
    ("pip", "-m pip install --upgrade deployr"),
    ("pipx", "pipx upgrade deployr"), ("uv", "uv tool upgrade deployr"),
    ("npm", "npm install -g @deployr-team/deployr@latest"),
    ("npx", "npx @deployr-team/deployr@latest"),
])
def test_guidance(method, command, tmp_path):
    assert command in Installation(method, "2.0.0", tmp_path).command()


def test_noninteractive_menu_silent(monkeypatch, tmp_path):
    from deployr.launcher import main
    monkeypatch.setattr("deployr.cli.get_config_path", lambda: tmp_path / "config")
    write_state(tmp_path / "config", {"username": "test", "bastion_host": "test"})
    remote = Mock(side_effect=AssertionError("unexpected registry lookup"))
    monkeypatch.setattr(updates, "lookup", remote)
    result = CliRunner().invoke(main, ["cli"], input="8\n")
    assert result.exit_code == 0, result.output
    assert "upgrade deployr" not in result.output
    remote.assert_not_called()


def test_interactive_menu_once_and_no_network_when_cached(install, monkeypatch, tmp_path):
    from deployr.launcher import main
    monkeypatch.setattr("deployr.cli.get_config_path", lambda: tmp_path / "config")
    monkeypatch.setattr("deployr.cli.interactive", lambda: True)
    monkeypatch.setattr("deployr.cli.current", lambda: install)
    monkeypatch.setattr("deployr.branding.interactive", lambda: True)
    write_state(tmp_path / "config", {"username": "demo", "bastion_host": "example.org"})
    write_state(install.cache, {"latest": "2.1.0", "checked": updates.time.time()})
    remote = Mock(side_effect=AssertionError("unexpected registry lookup"))
    monkeypatch.setattr(updates, "lookup", remote)
    runner = CliRunner()
    first = runner.invoke(main, ["cli"], input="8\n")
    assert first.exit_code == 0, first.output
    assert first.output.index("2.0.9 -> 2.1.0 available") < first.output.index("Choose")
    assert "-m pip install --upgrade deployr" in first.output
    second = runner.invoke(main, ["cli"], input="8\n")
    assert second.exit_code == 0 and "2.1.0 available" not in second.output
    remote.assert_not_called()


def test_first_manual_update_when_directory_missing(tmp_path, monkeypatch):
    from deployr.launcher import main
    install = Installation("npm", "2.0.0", tmp_path / "uncreated")
    monkeypatch.setattr("deployr.launcher.current", lambda: install)
    monkeypatch.setattr(updates, "lookup", lambda i: ("2.0.10", True))
    result = CliRunner().invoke(main, ["update", "--check"])
    assert result.exit_code == 0, result.output
    assert "npm install -g @deployr-team/deployr@2.0.10" in result.output


def test_expired_cache_and_disabled(install, monkeypatch):
    monkeypatch.setattr(updates.time, "time", lambda: 3 * updates.DAY)
    write_state(install.cache, {"latest": "2.1.0", "checked": updates.DAY})
    assert updates.take_notice(install) is None
    updates.preference(install, False)
    assert not updates.due(read_state(install.cache))


def test_stale_notice_cleared_after_upgrade(install):
    write_state(install.cache, {"latest": install.version, "checked": updates.time.time(),
                               "shown": install.version, "shown_at": 1})
    assert updates.take_notice(install) is None
    assert "shown" not in read_state(install.cache)


def test_installed_terminal_with_cached_release(tmp_path):
    """Drive a real terminal so the isatty checks, clearing and menu boundary are exercised."""
    import os
    import select
    import shutil
    import subprocess
    import sys
    import time

    pty = pytest.importorskip("pty")
    tty, terminal = pty.openpty()
    env = dict(os.environ, HOME=str(tmp_path), XDG_CACHE_HOME=str(tmp_path), TERM="dumb", COLUMNS="68")
    for key in ("PYTHONPATH", "DEPLOYR_INSTALLER", "DEPLOYR_NPM_VERSION"):
        env.pop(key, None)
    write_state(tmp_path / ".toolforge_config.json", {"username": "demo", "bastion_host": "example.org"})
    seed = ("from deployr.installation import current; from deployr.paths import write_state; "
            f"write_state(current().cache, {{'latest':'99.0.0','checked':{time.time()}}})")
    subprocess.run([sys.executable, "-c", seed], cwd=tmp_path, env=env, check=True)
    try:
        for expected in (True, False):
            proc = subprocess.Popen([shutil.which("deployr"), "cli"], stdin=terminal, stdout=terminal,
                                    stderr=terminal, cwd=tmp_path, env=env)
            os.write(tty, b"8\n")
            try:
                assert proc.wait(timeout=8) == 0
                output = b""
                while select.select([tty], [], [], 0.1)[0]:
                    output += os.read(tty, 4096)
                assert (b"99.0.0 available" in output) == expected
                assert b"Goodbye" in output
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
    finally:
        os.close(terminal)
        os.close(tty)


@pytest.mark.parametrize("method", ["pip", "npm"])
def test_cli_notice_selects_outer_registry(install, monkeypatch, method, node_helper):
    import io
    import json

    requested = []
    def respond(url, timeout):
        requested.append(url)
        if method == "pip":
            payload = {"info": {"version": "2.0.11"},
                       "releases": {"2.0.11": [{"requires_python": ">=99"}], "2.0.10": [{}]}}
        else:
            payload = {"dist-tags": {"latest": "2.0.11"}, "versions": {
                "2.0.10": {"engines": {"node": ">=22"}},
                "2.0.11": {"engines": {"node": ">=99"}}}}
        return io.BytesIO(json.dumps(payload).encode())
    monkeypatch.setattr(updates, "urlopen", respond)
    monkeypatch.setenv("DEPLOYR_NODE_VERSION", "22.15.0")
    selected = Installation(method, install.version, install.directory)
    assert updates.refresh(selected, force=True) == "2.0.10"
    notice = updates.take_notice(selected)
    if method == "pip":
        assert "deployr==2.0.10" in notice
        assert requested == ["https://pypi.org/pypi/deployr/json"]
    else:
        assert "deployr@2.0.10" in notice
        assert requested == ["https://registry.npmjs.org/@deployr-team%2Fdeployr"]


@pytest.mark.parametrize("engine,node,expected", [
    (">=22", "22.14.0", "2.1.0"),
    ("^22.0.0", "22.14.0", "2.1.0"),
    ("^22.0.0", "24.0.0", "2.0.0"),
    (">=22 <25", "24.0.0", "2.1.0"),
    ("22.x || 24.x", "24.0.0", "2.1.0"),
    (">=24", "22.14.0", "2.0.0"),
    ("invalid range", "22.14.0", "2.0.0"),
])
def test_npm_engines(node_helper, engine, node, expected):
    versions = {"2.0.0": {}, "2.1.0": {"engines": {"node": engine}},
                "2.2.0": {"deployrPython": ">=99"}}
    assert updates.latest_node(versions, node) == expected


def test_corrupt_cache_does_not_block_new_check(install, monkeypatch):
    write_state(install.cache, {"checked": "garbage", "shown_at": {}, "latest": []})
    monkeypatch.setattr(updates, "lookup", lambda _: ("2.1.0", False))
    assert updates.refresh(install) == "2.1.0"
    assert "2.1.0 available" in updates.take_notice(install)

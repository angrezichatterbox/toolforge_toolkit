import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from deployr.launcher import main
from deployr.paths import data_dir


def test_locations(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(sys, "platform", "linux")
    assert data_dir() == tmp_path / ".local/share/deployr"
    monkeypatch.setattr(sys, "platform", "darwin")
    assert data_dir() == tmp_path / "Library/Application Support/Deployr"
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(sys, "platform", "win32")
    assert data_dir() == tmp_path / "Deployr/data"


def test_commands():
    runner = CliRunner()
    for name in ("ssh", "shell", "tunnel", "configure", "upload", "webservice", "jobs",
                 "cli", "dashboard", "doctor", "config", "update", "status", "stop", "restart"):
        result = runner.invoke(main, [name, "--help"])
        assert result.exit_code == 0, result.output
        assert "available" not in result.output.lower() or "upgrade" not in result.output
    assert "ENTRY_FILE" in runner.invoke(main, ["webservice", "deploy", "--help"]).output
    assert "--schedule" in runner.invoke(main, ["jobs", "run", "--help"]).output


def test_old_python(monkeypatch):
    monkeypatch.setattr(sys, "version_info", (3, 9))
    result = CliRunner().invoke(main, [])
    assert result.exit_code != 0
    assert "Dashboard requires Python 3.10+. Run deployr cli to continue." in result.output


def test_restart_on_39_leaves_running_dashboard_alone(monkeypatch):
    calls = []
    monkeypatch.setattr(sys, "version_info", (3, 9))
    monkeypatch.setattr("deployr.server.stop_dashboard", lambda: calls.append("stop"))
    result = CliRunner().invoke(main, ["restart"])
    assert result.exit_code != 0
    assert "Dashboard requires Python 3.10+" in result.output
    assert calls == []


def test_upgrade_greeting_only_once(tmp_path, monkeypatch, capsys):
    from deployr import branding
    from deployr.installation import Installation
    monkeypatch.setattr(branding, "interactive", lambda: True)
    branding.greet(Installation("pip", "2.0.0", tmp_path))
    capsys.readouterr()
    for _ in range(2):
        branding.greet(Installation("pip", "2.0.1", tmp_path))
    assert capsys.readouterr().out.count("updated from 2.0.0 to 2.0.1") == 1


@pytest.mark.parametrize("columns", [30, 80, 240])
def test_compact_logo_on_every_dashboard_open(tmp_path, monkeypatch, capsys, columns):
    from deployr import branding, server
    from deployr.installation import Installation

    monkeypatch.setattr(branding, "interactive", lambda: True)
    monkeypatch.setenv("COLUMNS", str(columns))
    monkeypatch.setattr(server, "current", lambda: Installation("pip", "2.0.0", tmp_path))
    for first in (True, False):
        server.show("http://127.0.0.1:8765", no_browser=True, logo=True)
        output = capsys.readouterr().out
        lines = output.splitlines()
        assert "----------" in lines[0] and "@@@@@@" in lines[5]
        assert max(map(len, lines[:11])) <= min(40, columns)
        assert ("is ready!" in output) == first
        assert lines[-1] == "Dashboard: http://127.0.0.1:8765"
        if not first:
            assert len(lines) == 12


@pytest.mark.parametrize("args", [[], ["dashboard"], ["--no-browser"], ["--port", "8766"], ["restart"]])
def test_only_bare_deployr_requests_logo(monkeypatch, args):
    from deployr import server

    requests = []
    monkeypatch.setattr(server, "stop_dashboard", lambda: False)
    monkeypatch.setattr(server, "launch_dashboard",
                        lambda port, no_browser, logo: requests.append(logo))
    result = CliRunner().invoke(main, args)
    assert result.exit_code == 0, result.output
    assert requests == [not args]


def test_redirected_dashboard_has_no_banner(capsys):
    from deployr import server

    server.show("http://127.0.0.1:8765", no_browser=True, logo=True)
    assert capsys.readouterr().out == "Dashboard: http://127.0.0.1:8765\n"


def test_cli_logo_precedes_first_configuration_prompt(monkeypatch, tmp_path):
    from deployr import branding, cli

    monkeypatch.setattr(branding, "interactive", lambda: True)
    monkeypatch.setattr(cli, "get_config_path", lambda: tmp_path / "settings.json")
    monkeypatch.setenv("COLUMNS", "72")
    result = CliRunner().invoke(main, ["cli"], input="")
    assert result.output.count("Deployr v") == 1
    assert result.output.index("@@@@@@") < result.output.index("Wikimedia Username")
    direct = CliRunner().invoke(main, ["configure"], input="")
    assert "Wikimedia Username" in direct.output and "@@@@@@" not in direct.output


@pytest.mark.parametrize("columns,rows", [(62, 24), (68, 24), (80, 24), (120, 48)])
def test_cli_menu_with_compact_logo(monkeypatch, columns, rows):
    from deployr import branding, cli

    monkeypatch.setenv("COLUMNS", str(columns))
    monkeypatch.setenv("LINES", str(rows))
    monkeypatch.setattr(cli, "interactive", lambda: True)
    monkeypatch.setattr(branding, "interactive", lambda: True)
    monkeypatch.setattr(cli, "greet", lambda _: None)
    monkeypatch.setattr(cli, "load_config", lambda: {"username": "demo", "bastion_host": "example.org"})
    monkeypatch.setattr(cli.updates, "start_background", lambda _: None)
    monkeypatch.setattr(cli.updates, "take_notice", lambda _: None)
    result = CliRunner().invoke(main, ["cli"], input="8\n")
    assert result.exit_code == 0, result.output
    menu = result.output.split("Choose")[0].splitlines()
    assert len(menu) < rows and max(map(len, menu)) <= columns
    assert result.output.count("Deployr v") == 1
    assert "@@@@@@" in result.output and "SSH to Bastion" in result.output
    assert "Goodbye" in result.output


def test_redirected_menu_omits_artwork(monkeypatch):
    from deployr import cli

    monkeypatch.setattr(cli, "load_config", lambda: {"username": "demo", "bastion_host": "example.org"})
    result = CliRunner().invoke(main, ["cli"], input="8\n")
    assert result.exit_code == 0 and "Goodbye" in result.output
    assert "@@@@@@" not in result.output

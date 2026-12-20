import re
import shutil
import sys
from pathlib import Path

import click

from . import installed_version
from .paths import read_state, write_state


def logo_lines():
    """Sample the supplied artwork at character centers, keeping its proportions."""
    source = Path(__file__).with_name("logo.txt").read_text(encoding="ascii").splitlines()
    width = max(map(len, source))
    # Cap the mark at 22 by 11 even on a maximized terminal.
    height = 11
    step = len(source) / height
    positions = [int((x + 0.5) * width / 22) for x in range(22)]
    result = []
    for y in range(height):
        line = source[int((y + 0.5) * step)].ljust(width)
        result.append("".join(line[x] for x in positions).rstrip())
    return result


def color_logo(line):
    colors = {"-": "bright_red", "*": "bright_blue", "@": "bright_green"}

    def color(match):
        return click.style(match[0], fg=colors[match[0][0]], bold=True)

    return re.sub(r"-+|[*]+|@+", color, line)


def print_header():
    if not interactive():
        return
    columns = shutil.get_terminal_size().columns
    title = f"Deployr v{installed_version()}"
    if columns < 22:
        click.secho(title, fg="bright_cyan", bold=True)
        return

    for index, line in enumerate(logo_lines()):
        if index == 5 and columns >= 25 + len(title):
            line = line.ljust(25) + click.style(title, fg="bright_cyan", bold=True)
        click.echo(color_logo(line))


def interactive():
    return sys.stdin.isatty() and sys.stdout.isatty()


def greet(install):
    if not interactive():
        return
    path = install.directory / "greeting.json"
    old = read_state(path).get("version")
    if old == install.version:
        return
    if old:
        click.echo(f"Deployr updated from {old} to {install.version}!")
    else:
        click.echo(f"Deployr {install.version} is ready!")
    if sys.version_info < (3, 10):
        click.echo("Run deployr cli for the terminal. Dashboard requires Python 3.10+.")
    else:
        click.echo("Run deployr for the dashboard or deployr cli for the terminal.")
    write_state(path, {"version": install.version})

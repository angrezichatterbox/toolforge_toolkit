"""Route commands before importing the Python 3.10+ dashboard."""
import sys
from datetime import datetime, timezone
from pathlib import Path

import click
from packaging.version import Version

from . import installed_version, updates
from .cli import cli as legacy
from .installation import current
from .paths import data_dir

port_option = click.option("--port", type=click.IntRange(1, 65535), help="Use a specific local port.")
browser_option = click.option("--no-browser", is_flag=True, help="Print the URL without opening a browser.")


def launch(port, no_browser, *, restart=False, logo=False):
    if sys.version_info < (3, 10):
        raise click.ClickException("Dashboard requires Python 3.10+. Run deployr cli to continue.")
    from .server import launch_dashboard, stop_dashboard
    if restart:
        stop_dashboard()
    launch_dashboard(port, no_browser, logo=logo)


@click.group(invoke_without_command=True)
@click.version_option(package_name="deployr", prog_name="deployr")
@port_option
@browser_option
@click.pass_context
def main(ctx, port, no_browser):
    """Open the local Deployr dashboard or run a terminal command."""
    if ctx.invoked_subcommand is None:
        launch(port, no_browser, logo=port is None and not no_browser)


for command in legacy.commands.values():
    main.add_command(command)
main.add_command(legacy, "cli")


@main.command()
@port_option
@browser_option
def dashboard(port, no_browser):
    """Open the dashboard."""
    launch(port, no_browser)


@main.command()
def status():
    """Check the current dashboard."""
    from .server import running
    state = running()
    click.echo(f"Dashboard: {state['url']}" if state else "Dashboard is stopped.")


@main.command()
def stop():
    """Ask the local dashboard to shut down."""
    from .server import stop_dashboard
    click.echo("Dashboard stopped." if stop_dashboard() else "Dashboard is stopped.")


@main.command()
@port_option
@browser_option
def restart(port, no_browser):
    """Restart the dashboard."""
    launch(port, no_browser, restart=True)


@main.command()
def config():
    """Show local paths without printing configuration values."""
    click.echo(f"Configuration: {Path.home() / '.toolforge_config.json'}")
    click.echo(f"Application data: {data_dir()}")


@main.command()
def doctor():
    """Check prerequisites locally without changing settings."""
    from .diagnostics import checks
    install = current()
    click.echo(f"Deployr {installed_version()} ({install.method})")
    for name, detail, ok, fix in checks():
        click.echo(f"Passed   {name} {detail}".rstrip() if ok else f"Warning  {name}. {fix}")
    state = updates.cached(install)
    if state.get("checked"):
        checked = datetime.fromtimestamp(state["checked"], timezone.utc)
        click.echo(f"Last successful check: {checked.isoformat()}")
        click.echo(f"Last known compatible release: {state['latest']}")
    else:
        click.echo("No cached release. Run deployr update --check.")


@main.command()
@click.option("--check", is_flag=True, help="Query the registry now.")
@click.option("--auto/--no-auto", default=None, help="Enable or disable menu update checks.")
def update(check, auto):
    """Print upgrade instructions without installing anything."""
    install = current()
    try:
        if auto is not None:
            updates.preference(install, auto)
            click.echo(f"Automatic checks {'enabled' if auto else 'disabled'}.")
            if not check:
                return
        if check:
            latest = updates.refresh(install, force=True)
            click.echo(f"Deployr {install.version} ({install.method}). Latest compatible release: {latest}")
            if Version(latest) <= Version(install.version):
                click.echo("Deployr is up to date.")
                return
        click.echo(updates.command(install, updates.cached(install)))
    except updates.CHECK_ERRORS as exc:
        raise click.ClickException("Could not check for updates. Retry: deployr update --check") from exc

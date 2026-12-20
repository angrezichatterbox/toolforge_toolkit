# Install and run Deployr

Deployr opens a local Toolforge dashboard or an interactive terminal menu. You can start the dashboard without a Toolforge account. Remote actions require an account, an authorized key and the appropriate tools.

## Choose one installation method

The dashboard package is a **2.0 release candidate**. The npm scope is provisional. Until the owner approves publication, use the local release archives described in the repository README. Public commands below apply after the release.

Use Python 3.10+ with pip in an activated virtual environment.

```sh
python -m pip install deployr
```

If the shell cannot find pip, try `python3 -m pip` or `py -m pip` on Windows. On externally managed Python use a virtual environment, `pipx install deployr` or `uv tool install deployr`. For a user-managed Python missing pip try `python -m ensurepip --upgrade` if supported. Debian and Ubuntu may need the matching `python3-venv` package.

Alternatively use Node.js 22+ with Python 3.10+ and venv.

```sh
npm install -g @deployr-team/deployr
```

For a temporary session use `npx @deployr-team/deployr` or append `cli`. The first run prepares a private environment and downloads Python dependencies unless cached. Later launches reuse it. npm and npx may still query their registry. Keep just one global Deployr executable on PATH.

## Launch

- `deployr` opens your system's default browser after the local server responds. The default URL is http://127.0.0.1:8765. If that port is busy, use the printed URL. On Linux, a temporary `HOME` can change which browser the desktop selects.
- `deployr --no-browser` starts headlessly. Use `--port 9000` to request an exact port.
- `deployr status`, `deployr stop` and `deployr restart` manage the local foreground process. Ctrl+C stops the server too.
- `deployr cli` starts the original terminal menu. Choose 8 to exit. Python 3.9 supports terminal use through pip only.
- `deployr doctor` checks local installation prerequisites. Git and OpenSSH are optional for opening the dashboard.
- `deployr configure` prompts for Toolforge settings. `deployr config` shows storage locations.
- Use `deployr ssh`, `shell`, `webservice`, `jobs`, `upload` and `tunnel` for existing workflows. Append `--help` for arguments.

## Upgrade and migration

If you previously installed `toolforge-deployr`, remove it using `npm uninstall -g toolforge-deployr` before switching. Python 1.x users can upgrade in the same environment. The default command now opens the dashboard. Run `deployr cli` for the original menu.

Only the interactive menu checks for releases automatically. It checks the active public registry in the background with a 24-hour cache. A new compatible stable release appears at a menu redraw with the suggested command. Use `deployr update --no-auto` to disable or `deployr update --auto` to restore checks. `deployr update --check` requests a fresh result. `deployr update` prints instructions. Neither command installs software.

For npm and npx, the check uses both your Node.js and Python versions. If the newest release needs a newer runtime, use the compatible version shown in the menu.

Finish active work, stop the dashboard, run the command for your installer and reopen Deployr. Examples after publication include `python -m pip install --upgrade deployr`, `pipx upgrade deployr`, `uv tool upgrade deployr`, `npm install -g @deployr-team/deployr@latest` and `npx @deployr-team/deployr@latest`.

## Data and privacy

Tools live in deployr.db below the application data directory. Linux uses ~/.local/share/deployr, macOS uses ~/Library/Application Support/Deployr and Windows uses %LOCALAPPDATA%\\Deployr\\data. The existing ~/.toolforge_config.json is shared. Both files may contain private information. Use a trusted machine and protect your home directory. Review SSH host verification and local token storage before remote use.

For an existing source checkout, stop both servers, back up your own database and configuration, then set `DEPLOYR_DB_PATH` to the absolute path of your compatible SQLite database. Never replace it with a repository sample. Older schemas may need the original project's migrations. Existing database URI or MySQL settings still take precedence.

Use `python -m pip uninstall deployr`, `pipx uninstall deployr`, `uv tool uninstall deployr` or `npm uninstall -g @deployr-team/deployr` as appropriate. User data and cached environments remain on disk.

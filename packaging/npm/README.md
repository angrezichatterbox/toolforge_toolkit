# Deployr

Run the local Wikimedia Toolforge dashboard or the interactive terminal menu.
Install Node.js 22+ and [Python 3.10+](https://www.python.org/downloads/) with venv
and pip. Choose either a global installation or a temporary npm session.

```sh
npm install -g @deployr-team/deployr
deployr
deployr cli
```

```sh
npx @deployr-team/deployr
npx @deployr-team/deployr cli
```

First launch verifies the bundled Python wheel, creates a private virtual
environment and installs its dependencies. This usually requires internet access.
On an interactive first run, `deployr doctor` shows setup progress before its checks.
If you interrupt setup, rerun the command and let verification finish.
Later launches reuse the environment offline. User data and configuration are
shared with the Python installation and live outside the environment.

Only the interactive `deployr cli` menu shows automatic update notices.
Use `deployr update --check` for a manual check. The bundled `semver` library
checks Node.js compatibility without a separate install.

If the `pip` command is missing, check `python3 -m pip --version` or
`py -3 -m pip --version` on Windows. Only the private environment needs pip.
On Debian or Ubuntu, install missing venv support with
`sudo apt install python3-venv`, then repeat your original command.
Run `deployr doctor` to check your installation.

To upgrade, stop Deployr, run `npm install -g @deployr-team/deployr@latest`
and reopen it. For a temporary session run `npx @deployr-team/deployr@latest`.

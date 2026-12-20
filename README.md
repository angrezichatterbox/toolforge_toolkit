# Deployr

Deployr is a web dashboard and Flask backend for managing and deploying tools to Wikimedia Toolforge using the Toolforge Components Service (`toolforge.yaml` `v1beta1`).

Run a local Toolforge dashboard or use the interactive CLI. The **2.0 candidate** includes both. Public registry installation instructions apply only after release. The npm organization is provisional.

## Try a local build

Build from the repository using Python 3.12, Git and Node.js 22+ in an activated virtual environment. On Windows activate with `.venv\Scripts\activate`.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r packaging/requirements-dev.txt
npm ci --prefix packaging/npm --ignore-scripts
python packaging/build/artifacts.py
python packaging/build/artifacts.py --verify
python -m pip install dist/deployr-2.0.0-py3-none-any.whl
deployr --version
deployr doctor
deployr
```

Alternatively, install the local npm archive with `npm install -g ./dist/deployr-team-deployr-2.0.0.tgz` or run `npx --yes --package=./dist/deployr-team-deployr-2.0.0.tgz deployr cli`. The npm launcher requires Python 3.10+ with venv. It installs Python dependencies in a private environment on first use. Keep a single global installation on PATH.

## After publication

Choose `python -m pip install deployr` or `npm install -g @deployr-team/deployr`. If pip is missing, try `python3 -m pip` or `py -m pip` in a virtual environment. Use `npx @deployr-team/deployr` for a temporary session.

Run `deployr` for the dashboard, `deployr cli` for the terminal or `deployr --no-browser` on a headless machine. Python 3.9 supports the CLI only through pip. Use `deployr update --check` for a manual check. Only the interactive menu shows automatic update notices.

See the [installation, migration and uninstall guide](packaging/docs/index.md) and [release runbook](packaging/RELEASING.md). The dashboard and CLI share your local tool settings. Back them up before migration.

## Local verification

Run these from the build environment. The upgrade test installs the hash-checked 1.1.1 wheel, the local build and a temporary patch build in an isolated home. It checks that settings and saved tools survive upgrades.

```sh
python -m pytest packaging/tests
node --test packaging/npm/test/*.test.js
python packaging/tests/smoke.py --upgrade
python -m playwright install chromium
python packaging/tests/smoke.py --browser
python -m mkdocs build --strict
```

## Prerequisites

* A Wikimedia Developer account (Wikitech).
* Your public SSH key registered in Wikitech preferences (or generated from the UI).
* A registered Toolforge tool account.

## Run the dashboard from source

Install dependencies and start the server:
```bash
pip install -r requirements.txt
python app.py --port 8765
```

Open `http://localhost:8765/` in your browser and configure your Wikimedia username, SSH key path, and bastion host in **Settings**.

Configuration is stored in `~/.toolforge_config.json` (with environment variable fallbacks from `.env`).

Use `deployr configure` to set up the packaged CLI.

## Features

* **Catalogue Management**: Add tools by Git URL, auto-inspect GitHub repositories for runtime/stack detection, and store them in SQLite or MySQL/MariaDB.
* **Toolforge Components Deploy**: Generates `toolforge.yaml` (`v1beta1`), syncs environment variables via `toolforge envvars`, and triggers builds/deployments via the Toolforge Components API.
* **HTTP Server PR Helper**: Opens a GitHub PR adding `gunicorn` or `serve` and a `Procfile` when missing.
* **Webservice Control**: Check live deployment status and start, stop, or restart Toolforge webservices.

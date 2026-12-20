import sys
import tomllib
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "build"))
import artifacts


def test_public_gate_rejects_sensitive_docstrings():
    with pytest.raises(ValueError, match="sensitive"):
        artifacts.public_check({"db.py": b"    DEPLOYR_DB_PASS (default test-only)"})


def test_private_files_excluded():
    files = {path.as_posix() for path in artifacts.backend.application_files()}
    assert {"app.py", "frontend/index.html", "frontend/styles.css", "frontend/static/toolforge.png"} <= files
    assert not {"instance/deployr.db", ".env", "venv", "deployr.egg-info"} & files


def test_bad_version_rejected():
    for v in ("1.0.0-rc", "01.0.0", "junk", "../other"):
        with pytest.raises(ValueError):
            artifacts.validate_version(v)


def test_semver_bundled_with_license(tmp_path):
    wheel = tmp_path / "sample.whl"
    wheel.write_bytes(b"example")
    files = artifacts.npm_files(wheel)
    assert files["node_modules/semver/LICENSE"]
    assert files["node_modules/semver/index.js"]
    assert files["lib/compatible.js"]


def test_pinned_release_tools():
    tools = (artifacts.ROOT / "packaging/requirements-dev.txt").read_text().splitlines()
    for name in ("build", "setuptools", "wheel", "twine"):
        assert any(line.startswith(name + "==") for line in tools)


def test_package_repository_links_agree():
    project = tomllib.loads((artifacts.ROOT / "pyproject.toml").read_text())["project"]
    urls = project["urls"]
    assert urls["Homepage"] == urls["Repository"]
    assert urls["Issues"] == urls["Repository"] + "/issues"
    assert artifacts.manifest()["repository"] == {
        "type": "git", "url": f"git+{urls['Repository']}.git"
    }

"""Stage one clean, self-contained setuptools project for every PEP 517 build."""
import os
import shutil
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from setuptools import build_meta

ROOT = Path(__file__).resolve().parents[2]


def application_files():
    for line in (ROOT / "MANIFEST.in").read_text().splitlines():
        action, *patterns = line.split()
        if action != "include":
            raise ValueError(f"Unsupported application manifest entry: {line}")
        for pattern in patterns:
            files = sorted(ROOT.glob(pattern))
            if not files:
                raise FileNotFoundError(pattern)
            for source in files:
                if source.resolve() != source or not source.is_file():
                    raise ValueError(f"Expected a regular source file: {source}")
                yield source.relative_to(ROOT)


def stage(dest, version=None):
    # The sdist itself uses plain setuptools so it can rebuild without this checkout.
    config = (ROOT / "pyproject.toml").read_text()
    config = config.replace('build-backend = "backend"', 'build-backend = "setuptools.build_meta"')
    config = config.replace('backend-path = ["packaging/build"]', '')
    if version:
        import re
        config = re.sub(r'(?m)^version = ".*"$', f'version = "{version}"', config)
    (dest / "pyproject.toml").write_text(config, encoding="utf-8")
    for name in ("README.md", "LICENSE-CLI", "NOTICE"):
        shutil.copyfile(ROOT / name, dest / name)
    package = dest / "deployr"
    package.mkdir()
    for module in [*(ROOT / "deployr").glob("*.py"), ROOT / "deployr/logo.txt"]:
        if module.is_symlink():
            raise ValueError(f"Unexpected symlink: {module}")
        shutil.copyfile(module, package / module.name)
    dashboard = package / "_dashboard"
    for relative in application_files():
        target = dashboard / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, target)
    # Regular packages take priority over unrelated top-level installations.
    for name in ("routes", "services"):
        (dashboard / name / "__init__.py").touch()


@contextmanager
def staged():
    previous = Path.cwd()
    with TemporaryDirectory() as directory:
        stage(Path(directory))
        os.chdir(directory)
        try:
            yield
        finally:
            os.chdir(previous)


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    out = os.path.abspath(wheel_directory)
    with staged():
        return build_meta.build_wheel(out, config_settings, metadata_directory)


def build_sdist(sdist_directory, config_settings=None):
    out = os.path.abspath(sdist_directory)
    with staged():
        return build_meta.build_sdist(out, config_settings)


def prepare_metadata_for_build_wheel(metadata_directory, config_settings=None):
    out = os.path.abspath(metadata_directory)
    with staged():
        return build_meta.prepare_metadata_for_build_wheel(out, config_settings)

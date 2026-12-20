"""Compare the public registry records with the exact archives tested in CI."""

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import urlopen


def package():
    name = json.loads(Path("packaging/npm/package.json").read_text())["name"]
    if not re.fullmatch(r"@[a-z0-9][a-z0-9._-]*/deployr", name):
        raise ValueError("Expected the approved scoped Deployr package")
    return name


def approved_package():
    name = package()
    if name != os.environ["APPROVED_PACKAGE"]:
        raise ValueError("The npm package does not match the approved name")
    return name


def remote(registry, version):
    if registry == "pypi":
        url = f"https://pypi.org/pypi/deployr/{version}/json"
    else:
        url = f"https://registry.npmjs.org/{quote(package(), safe='@')}/{version}"
    try:
        with urlopen(url, timeout=30) as response:
            return json.load(response)
    except HTTPError as error:
        if error.code == 404:
            return None
        raise


def missing(archives, record, registry):
    if record is None:
        return archives
    if registry == "npm":
        archive, = archives
        digest = base64.b64encode(hashlib.sha512(archive.read_bytes()).digest()).decode()
        if record["dist"]["integrity"] != f"sha512-{digest}" or record.get("deprecated"):
            raise ValueError("npm integrity mismatch or deprecated version")
        return []

    uploaded = {}
    for file in record["urls"]:
        if file["yanked"]:
            raise ValueError("Refusing to reuse a yanked version")
        uploaded[file["filename"]] = file["digests"]["sha256"]
    expected = {file.name: hashlib.sha256(file.read_bytes()).hexdigest() for file in archives}
    if not uploaded.items() <= expected.items():
        raise ValueError("PyPI checksum mismatch or unexpected file")
    return [file for file in archives if file.name not in uploaded]


def verify_installation(registry, version):
    with tempfile.TemporaryDirectory() as root:
        def run(*args):
            subprocess.run(args, cwd=root, check=True)

        executable = Path(root, "bin", "deployr")
        if registry == "pypi":
            run(sys.executable, "-m", "venv", root)
            run(executable.with_name("python"), "-m", "pip", "install", "--no-cache-dir",
                "--index-url", "https://pypi.org/simple", f"deployr=={version}")
        else:
            run("npm", "install", "--global", "--prefix", root, "--cache", f"{root}/cache",
                "--registry=https://registry.npmjs.org", f"{package()}@{version}")
        output = subprocess.check_output([executable, "--version"], cwd=root, text=True)
        if output.strip() != f"deployr, version {version}":
            raise ValueError("Unexpected installed version")


def stage(registry, version, verify):
    if Path("pending").exists():
        raise ValueError("Upload staging directory must not exist")
    paths = sorted(Path("dist").glob("*.tgz" if registry == "npm" else "*.whl"))
    if registry == "pypi":
        paths.extend(Path("dist").glob("*.tar.gz"))
    expected = 1 if registry == "npm" else 2
    if len(paths) != expected or not all(path.is_file() for path in paths):
        raise ValueError("Incomplete release")
    pending = missing(paths, remote(registry, version), registry)
    if verify:
        if pending:
            raise ValueError(f"{registry} publication incomplete. Resume once visible.")
        verify_installation(registry, version)
    elif pending:
        Path("pending").mkdir()
        for path in pending:
            shutil.copyfile(path, Path("pending", path.name))


if __name__ == "__main__":
    approved_package()

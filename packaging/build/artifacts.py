"""Build the same release locally and on CI. This command has no upload capability."""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tomllib
import zipfile
from email.parser import BytesParser
from pathlib import Path
from tempfile import TemporaryDirectory

import backend

ROOT = backend.ROOT
DIST = ROOT / "dist"
NPM = ROOT / "packaging/npm"


def validate_version(version):
    if not re.fullmatch(r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)", version, re.ASCII):
        raise ValueError("Expected a stable major.minor.patch version")
    return version


def digest(data):
    return hashlib.sha256(data).hexdigest()


def manifest(version=None):
    package = json.loads((NPM / "package.json").read_text())
    if version:
        package["version"] = version
    return package


def bundled_semver():
    relative = "node_modules/semver"
    directory = NPM / relative
    lock = json.loads((NPM / "package-lock.json").read_text())
    spec = lock["packages"][relative]
    installed = directory / "package.json"
    require(installed.is_file() and (directory / "LICENSE").is_file(),
            "Run npm ci --prefix packaging/npm --ignore-scripts before building")
    require(spec["version"] == manifest()["dependencies"]["semver"]
            == json.loads(installed.read_text())["version"], "Incorrect semver dependency")
    files = {}
    for path in directory.rglob("*"):
        require(path.resolve() == path, f"Unexpected symlink: {path}")
        if path.is_file():
            require(path.suffix == ".js" or path.relative_to(directory).as_posix()
                    in {"LICENSE", "README.md", "package.json", "range.bnf"},
                    f"Unexpected semver file: {path}. Run npm ci --prefix packaging/npm")
            files[path.relative_to(NPM).as_posix()] = path.read_bytes()
    return files


def npm_files(wheel):
    files = {p.relative_to(NPM).as_posix(): p.read_bytes()
             for folder in ("bin", "lib") for p in (NPM / folder).glob("*.js")}
    files.update(bundled_semver())
    files["README.md"] = (NPM / "README.md").read_bytes()
    files["lib/prepare.py"] = (NPM / "lib/prepare.py").read_bytes()
    for name in ("LICENSE-CLI", "NOTICE"):
        files[name] = (ROOT / name).read_bytes()
    files[f"vendor/{wheel.name}"] = wheel.read_bytes()
    files["vendor/checksums.json"] = json.dumps({wheel.name: digest(wheel.read_bytes())}).encode()
    return files


def pack_npm(dest, out, version):
    wheel, = out.glob("*.whl")
    for name, content in npm_files(wheel).items():
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    (dest / "bin/deployr.js").chmod(0o755)
    (dest / "node_modules/semver/bin/semver.js").chmod(0o755)
    (dest / "package.json").write_text(json.dumps(manifest(version), indent=2))
    subprocess.run([shutil.which("npm") or "npm", "pack", "--ignore-scripts", "--pack-destination", out],
                   cwd=dest, check=True)


def unpack(archive):
    result = {}
    with tarfile.open(archive) as source:
        for item in source:
            if item.isdir():
                continue
            if not item.isfile() or item.name in result:
                raise ValueError(f"Unexpected archive entry {item.name}")
            result[item.name] = source.extractfile(item).read()
    return result


def require(condition, message):
    if not condition:
        raise ValueError(message)


def public_check(files):
    for name, data in files.items():
        if re.search(rb"DEPLOYR_DB_PASS\s+\(default [^)]|-----BEGIN [^\n]*PRIVATE KEY-----", data):
            raise ValueError(f"Resolve sensitive content in {name} with the owner before publication")
    require(b"must be confirmed" not in files["NOTICE"], "Dashboard licensing is unresolved")


def verify_python(out, version, public):
    wheel = out / f"deployr-{version}-py3-none-any.whl"
    with zipfile.ZipFile(wheel) as archive:
        content = {name: archive.read(name) for name in archive.namelist()}
        require(len(content) == len(archive.namelist()), "Duplicate wheel entries")
    prefix = f"deployr-{version}/"
    source = unpack(out / f"deployr-{version}.tar.gz")
    require(all(path.startswith(prefix) for path in source), "Invalid sdist root")
    source = {name[len(prefix):]: data for name, data in source.items()}
    with TemporaryDirectory() as tmp:
        staged = Path(tmp)
        backend.stage(staged, version)
        expected = {p.relative_to(staged).as_posix(): p.read_bytes()
                    for p in staged.rglob("*") if p.is_file()}
    if public:
        public_check(expected)
    for name, data in expected.items():
        require(source.get(name) == data, f"sdist mismatch: {name}")
        if name.startswith("deployr/"):
            require(content.get(name) == data, f"wheel mismatch: {name}")
    info = f"deployr-{version}.dist-info/"
    for name in ("NOTICE", "LICENSE-CLI"):
        require(content[info + "licenses/" + name] == expected[name], "Missing notice")
    wheel_meta = {"WHEEL", "METADATA", "RECORD", "entry_points.txt", "top_level.txt",
                  "licenses/LICENSE-CLI", "licenses/NOTICE"}
    only_metadata = {"PKG-INFO", "setup.cfg"} | {"deployr.egg-info/" + name for name in
                     ("PKG-INFO", "SOURCES.txt", "dependency_links.txt", "entry_points.txt",
                      "requires.txt", "top_level.txt")}
    require(not (source.keys() - expected.keys() - only_metadata), "Unexpected sdist files")
    require(not (content.keys() - {n for n in expected if n.startswith("deployr/")}
                 - {info + n for n in wheel_meta}), "Unexpected wheel files")
    for metadata in (content[info + "METADATA"], source["PKG-INFO"]):
        headers = BytesParser().parsebytes(metadata)
        require(headers["Name"] == "deployr" and headers["Version"] == version, "Bad metadata")
    return wheel


def inspect_archives(out, version, public=False):
    config = tomllib.loads((ROOT / "pyproject.toml").read_text())
    requirements = (ROOT / "requirements.txt").read_text().splitlines()
    for req in requirements:
        if req.strip() and not req.startswith("#"):
            require(f"{req}; python_version >= '3.10'" in config["project"]["dependencies"],
                    f"Update Python dependency {req}")
    wheel = verify_python(out, version, public)
    archive, = out.glob("*.tgz")
    files = unpack(archive)
    meta = json.loads(files.pop("package/package.json"))
    if public:
        public_check({**files, "NOTICE": files["package/NOTICE"]})
    require(meta == manifest(version), "npm metadata mismatch")
    require(f'NPM_PACKAGE = "{meta["name"]}"' in (ROOT / "deployr/installation.py").read_text(),
            "Installer guidance and npm scope disagree")
    require(files == {"package/" + k: v for k, v in npm_files(wheel).items()},
            "npm contents or bundled wheel mismatch")
    return {p.name: digest(p.read_bytes()) for p in (wheel, out / f"deployr-{version}.tar.gz", archive)}


def sums(hashes):
    return "".join(f"{digest}  {name}\n" for name, digest in sorted(hashes.items()))


def verify(out, public):
    record = json.loads((out / "release-manifest.json").read_text())
    hashes = inspect_archives(out, validate_version(record["version"]), public)
    require(record["sha256"] == hashes, "Artifact digest mismatch")
    require((out / "SHA256SUMS").read_text() == sums(hashes), "Checksum list mismatch")
    require({p.name for p in out.iterdir()} == set(hashes) | {"SHA256SUMS", "release-manifest.json"},
            "Additional files in dist/. Use a separate empty output directory.")


def build(version, out):
    with TemporaryDirectory() as tmp:
        stage = Path(tmp)
        source, npm, artifacts = (stage / name for name in ("python", "npm", "dist"))
        source.mkdir()
        backend.stage(source, version)
        subprocess.run([sys.executable, "-m", "build", "--no-isolation", "--outdir", artifacts],
                       cwd=source, check=True)
        pack_npm(npm, artifacts, version)
        hashes = inspect_archives(artifacts, version)
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        record = {"version": version, "base_revision": head, "sha256": hashes}
        (artifacts / "release-manifest.json").write_text(json.dumps(record, indent=2))
        (artifacts / "SHA256SUMS").write_text(sums(hashes))
        out.mkdir(parents=True, exist_ok=True)
        require(not ({p.name for p in out.iterdir()} - {p.name for p in artifacts.iterdir()}),
                "Use an empty --out directory for a different version")
        for path in artifacts.iterdir():
            shutil.copyfile(path, out / path.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default=tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"])
    parser.add_argument("--out", type=Path, default=DIST)
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--public", action="store_true", help="Fail on unresolved publication blockers")
    args = parser.parse_args()
    if not args.verify:
        build(validate_version(args.version), args.out.resolve())
    verify(args.out.resolve(), args.public)
    print("Verified Python wheel, source archive and npm bundle.")

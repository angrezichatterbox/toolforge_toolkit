"""Classify first-parent changes. --no-renames exposes both paths as delete/add."""

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

PRODUCTION_BRANCH = "prod"
PRODUCTION_REF = f"origin/{PRODUCTION_BRANCH}"
MANIFEST = Path(__file__).resolve().parents[2] / "MANIFEST.in"
APPLICATION = [pattern for line in MANIFEST.read_text().splitlines() for pattern in line.split()[1:]]
FILES = {"requirements.txt", "pyproject.toml", "MANIFEST.in", "LICENSE", "LICENSE-CLI", "NOTICE",
         "deployr/logo.txt"}


def included(path):
    return (path in FILES or path.startswith(("packaging/build/", "packaging/npm/"))
            or any((Path("/") / path).match("/" + pattern) for pattern in ["deployr/*.py", *APPLICATION]))


def classify(paths):
    docs = False
    for path in paths:
        if (path.startswith(("packaging/docs/", "docs/")) or path == "mkdocs.yml"
                or Path(path).name == "README.md"):
            docs = True
        elif path.startswith(("packaging/npm/test/", "packaging/npm/tests/")):
            continue
        elif included(path):
            return "package"
    return "docs" if docs else "skip"


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def changes(before, after):
    for attempt in range(2):
        try:
            paths = subprocess.check_output(
                ["git", "diff", "--name-only", "--no-renames", "-z", before, after, "--"]
            )
            return classify(os.fsdecode(paths).split("\0"))
        except subprocess.CalledProcessError:
            if attempt:
                raise
            print("::warning::Change detection failed. Retrying once.", file=sys.stderr)
            time.sleep(2)


def label(labels):
    versions = [label.removeprefix("release:") for label in labels if label.startswith("release:")]
    if len(versions) > 1 or versions and versions[0] not in {"major", "minor", "patch"}:
        raise ValueError("Choose at most one release label (patch, minor or major)")
    return versions[0] if versions else "patch"


def bump(previous, increment):
    major, minor, patch = map(int, previous.split("."))
    if increment == "major":
        return f"{major + 1}.0.0"
    if increment == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def latest_stable(ref):
    tags = git("tag", "--merged", ref, "--list", "v*").splitlines()
    versions = [tuple(map(int, tag[1:].split("."))) for tag in tags
                if re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag)]
    return ".".join(map(str, max(versions, default=(0, 0, 0))))


def migration_path(number):
    return Path(f"packaging/release/notes/pr-{int(number)}.md")


def validate_pr(pr):
    if label(item["name"] for item in pr["labels"]) == "major":
        migration = migration_path(pr["number"])
        if not migration.is_file() or not migration.read_text(encoding="utf-8").strip():
            raise ValueError(f"Include migration instructions in {migration}")


def docs_revision(release):
    """Advance through docs-only merges without crossing an unreleased package."""
    latest = latest_stable(PRODUCTION_REF)
    if int(latest.split(".")[0]) < 2:
        raise ValueError("Missing published package tag for documentation")
    start = git("rev-list", "-1", f"v{latest}")
    if release and release != start:
        raise ValueError("A newer package tag superseded this documentation run")
    target = start
    for sha in git("rev-list", "--first-parent", "--reverse", f"{start}..{PRODUCTION_REF}").splitlines():
        kind = changes(f"{sha}^1", sha)
        if kind == "package":
            break
        if kind == "docs":
            target = sha
    return target


if __name__ == "__main__":
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    if sys.argv[1:] == ["docs"]:
        print(docs_revision(os.environ["REVISION"]))
    elif "pull_request" in event:
        validate_pr(event["pull_request"])
    else:
        print(changes(event["before"], event["after"]))

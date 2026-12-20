"""One release per run, oldest first. Commit statuses hold the recovery cursor."""

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import registry
from changes import (
    PRODUCTION_BRANCH, PRODUCTION_REF, bump, changes, git, label, latest_stable, migration_path,
)

STEPS = ("reserved", "tested", "pypi", "npm", "released", "done")
CONTEXT = "deployr/publication"


def api(endpoint, **payload):
    args = ["gh", "api", f"repos/{{owner}}/{{repo}}/{endpoint}"]
    if payload:
        args += ["--input", "-"]
    return json.loads(subprocess.check_output(
        args, text=True, input=json.dumps(payload) if payload else None
    ))


def status(sha):
    for item in api(f"commits/{sha}/statuses?per_page=100"):
        if item["context"] != CONTEXT:
            continue
        if item["creator"]["login"] != "github-actions[bot]":
            raise ValueError("Untrusted release status")
        fields = item["description"].split()
        migration_pr = int(fields.pop(-2)) if len(fields) == 6 else None
        version, step, run, artifact, digest = fields
        return dict(sha=sha, version=version, stage=STEPS.index(step),
                    run=run, artifact=artifact, digest=digest, migration_pr=migration_pr)


def checkpoint(record, step):
    current = status(record["sha"])
    if current and current["version"] != record["version"]:
        raise ValueError("Release version has changed")
    index = STEPS.index(step)
    if current and current["stage"] >= index:
        return current
    if (current["stage"] if current else -1) != index - 1:
        raise ValueError("Missing release checkpoint")
    if step == "tested":
        if not (os.environ["ARTIFACT"].isdigit() and re.fullmatch("[a-f0-9]{64}", os.environ["DIGEST"])):
            raise ValueError("Missing tested artifact ID or checksums")
        record.update(run=os.environ["GITHUB_RUN_ID"], artifact=os.environ["ARTIFACT"],
                      digest=os.environ["DIGEST"])
    elif current:
        record = current
    fields = [record["version"], step, record["run"], record["artifact"]]
    if record.get("migration_pr"):
        fields.append(str(record["migration_pr"]))
    fields.append(record["digest"])
    api(f"statuses/{record['sha']}", context=CONTEXT, description=" ".join(fields),
        state="success" if step == "done" else "pending")
    return dict(record, stage=index)


def reviewed_pr(sha):
    pulls = [pr for pr in api(f"commits/{sha}/pulls")
             if pr["base"]["ref"] == PRODUCTION_BRANCH and pr["merged_at"]
             and pr["merge_commit_sha"] == sha]
    if len(pulls) != 1:
        raise ValueError(f"Expected one reviewed squash or merge commit on protected {PRODUCTION_BRANCH}")
    return pulls[0]


def migration_notes(sha, number):
    path = migration_path(number)
    notes = git("show", f"{sha}:{path}")
    if not notes.strip():
        raise ValueError(f"Missing migration instructions in {path}")
    return notes


def oldest(anchor, active):
    commits = git("rev-list", "--first-parent", PRODUCTION_REF).splitlines()
    if not re.fullmatch("[a-f0-9]{40}", anchor) or anchor not in commits:
        raise ValueError(f"Set the approved first release SHA on {PRODUCTION_BRANCH}")
    previous = latest_stable(PRODUCTION_REF)
    if int(previous.split(".")[0]) < 2:
        if active:
            raise ValueError("Finish the owner-approved bootstrap first")
        return anchor, None

    last = git("rev-list", "-1", f"v{previous}")
    done = status(last)
    if not done or done["version"] != previous:
        raise ValueError("Stable tag does not match the release record")
    if done["stage"] < STEPS.index("done"):
        return last, previous
    if active:
        for sha in reversed(commits[:commits.index(last)]):
            if changes(f"{sha}^1", sha) == "package":
                return sha, previous
    return None, previous


def plan():
    active = os.environ["MODE"] == "active"
    approved = registry.approved_package()
    sha, previous = oldest(os.environ["FIRST_SHA"], active)
    if not sha:
        return {}
    selected = json.loads(git("show", f"{sha}:packaging/npm/package.json"))
    if selected["name"] != approved:
        raise ValueError("Unapproved npm package in queued revision")
    recorded = status(sha)
    if recorded:
        return recorded
    if not active and sha != os.environ["GITHUB_SHA"]:
        raise ValueError(f"Bootstrap must start at the approved {PRODUCTION_BRANCH} revision")
    pr = reviewed_pr(sha)
    increment = label(item["name"] for item in pr["labels"])
    version = bump(previous, increment) if previous else "2.0.0"
    migration_pr = pr["number"] if increment == "major" else None
    if migration_pr:
        migration_notes(sha, migration_pr)
    if git("tag", "--list", f"v{version}"):
        raise ValueError("Tag already exists")
    for name in ("pypi", "npm"):
        if registry.remote(name, version) is not None:
            raise ValueError(f"An unrecorded {name} release already occupies {version}")
    return checkpoint(dict(sha=sha, version=version, run="-", artifact="-", digest="-",
                           migration_pr=migration_pr), "reserved")


def digest():
    result = hashlib.sha256()
    for path in sorted(Path("dist").iterdir()):
        result.update(path.name.encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return result.hexdigest()


def release(record):
    sha, version = record["sha"], record["version"]
    tag = f"v{version}"
    if git("tag", "--list", tag):
        if git("rev-list", "-1", tag) != sha:
            raise ValueError("Tag points to another revision")
        releases = api("releases?per_page=100")
        for entry in releases:
            if entry["tag_name"] == tag:
                if entry["draft"] or entry["prerelease"]:
                    raise ValueError("Unexpected draft or prerelease")
                return
    notes = api("releases/generate-notes", tag_name=tag, target_commitish=sha)["body"]
    if record.get("migration_pr"):
        notes += "\n\n" + migration_notes(sha, record["migration_pr"])
    api("releases", tag_name=tag, target_commitish=sha, name=tag, body=notes)


def output(record):
    with open(os.environ["GITHUB_OUTPUT"], "a") as file:
        print("record=" + json.dumps(record, separators=(",", ":")), file=file)
    if record:
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as file:
            print(f"{record['sha']} · {record['version']} · {STEPS[record['stage']]}", file=file)


def main(command):
    if command == "plan":
        output(plan())
    elif command == "digest":
        print(digest())
    else:
        record = json.loads(os.environ["RECORD"])
        if command == "tested":
            output(checkpoint(record, "tested"))
            return
        if command in {"pypi", "npm", "verify-pypi", "verify-npm"}:
            if digest() != record["digest"]:
                raise ValueError("Downloaded release files differ from the tested artifacts")
            manifest = json.loads(Path("dist/release-manifest.json").read_text())
            if (manifest["base_revision"] != record["sha"] or manifest["version"] != record["version"]
                    or git("rev-parse", "HEAD") != record["sha"]):
                raise ValueError("Release manifest or checkout differs from the recorded revision")
            registry.stage(command.split("-")[-1], record["version"], command.startswith("verify-"))
            return
        if command == "released" and record["stage"] < STEPS.index("released"):
            release(record)
        output(checkpoint(record, command.removeprefix("mark-")))


if __name__ == "__main__":
    main(sys.argv[1])

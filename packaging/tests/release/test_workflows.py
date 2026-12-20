"""Offline release simulations. No repository writes, credentials or uploads."""

import base64
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "packaging/release"))
import changes
import coordinator
import registry
sys.path.pop(0)


@pytest.mark.parametrize("path", [
    "app.py", "services/updated.py", "routes/deleted.py", "frontend/style.css",
    "frontend/static/icon.png", "frontend/index.html", "migrations/versions/new.py",
    "github_pr_creator.py", "requirements.txt", "pyproject.toml", "MANIFEST.in",
    "deployr/cli.py", "deployr/logo.txt", "packaging/npm/package.json", "packaging/npm/lib/bin.js",
    "packaging/build/backend.py",
])
def test_mixed_changes(path):
    assert changes.classify(["README.md", path]) == "package"
    assert changes.classify([path, "README.md"]) == "package"


def test_excluded():
    excluded = ["tests/app.py", "packaging/tests/test.py", "packaging/npm/test/test.js",
                ".github/workflows/release.yml", ".github/ISSUE_TEMPLATE/bug.yml",
                "CONTRIBUTING.md", "frontend/dev.txt", "CODE_OF_CONDUCT.md"]
    assert changes.classify(excluded) == "skip"
    assert changes.classify(["packaging/release/notes/pr-17.md"]) == "skip"
    for path in ("README.md", "packaging/docs/run.md", "mkdocs.yml", "packaging/npm/README.md"):
        assert changes.classify([*excluded, path]) == "docs"


@pytest.mark.parametrize("dest,source", [
    ("docs/old.py", "services/old.py"), ("services/new.py", "docs/new.py")
])
def test_renames_and_retry(monkeypatch, dest, source):
    calls = []

    def diff(args):
        calls.append(args)
        if len(calls) == 1:
            raise subprocess.CalledProcessError(1, args)
        return f"{source}\0{dest}\0".encode()

    monkeypatch.setattr(subprocess, "check_output", diff)
    monkeypatch.setattr(changes.time, "sleep", lambda delay: None)
    assert changes.changes("a", "b") == "package"
    assert len(calls) == 2 and "--no-renames" in calls[0] and "-z" in calls[0]


@pytest.mark.parametrize("labels,expected", [
    ([], "2.0.10"), (["release:patch"], "2.0.10"),
    (["release:minor", "other"], "2.1.0"), (["release:major"], "3.0.0"),
])
def test_bump(labels, expected):
    assert changes.bump("2.0.9", changes.label(labels)) == expected


def test_labels_conflict():
    with pytest.raises(ValueError):
        changes.label(["release:patch", "release:minor"])
    with pytest.raises(ValueError):
        changes.label(["release:beta"])


def setup_queue(monkeypatch, major_prs=None):
    first, docs, second, third = [letter * 40 for letter in "abcd"]
    major_prs = major_prs or {}
    records, tags = {}, {}
    scope = "@example/deployr"

    def git(*args):
        if args[0:2] == ("rev-list", "--first-parent"):
            assert args[2] == "origin/prod"
            return "\n".join([third, second, docs, first])
        if args[0] == "tag":
            if "--merged" in args:
                assert args[args.index("--merged") + 1] == "origin/prod"
            return "\n".join(tags) if args[-1] == "v*" else ""
        if args[0] == "show":
            sha, path = args[1].split(":")
            if path == "packaging/npm/package.json":
                return json.dumps({"name": scope})
            assert path == f"packaging/release/notes/pr-{major_prs[sha]}.md"
            return f"Migration for PR {major_prs[sha]}"
        assert args[:2] == ("rev-list", "-1")
        return tags[args[-1]]

    def github(path, **data):
        if path.startswith("statuses/"):
            records[path.split("/")[1]] = dict(data, creator={"login": "github-actions[bot]"})
            return
        sha = path.split("/")[1]
        if "statuses?" in path:
            return [records[sha]] if sha in records else []
        assert path.endswith("pulls")
        labels = [{"name": "release:major"}] if sha in major_prs else []
        return [dict(base={"ref": "prod"}, merged_at="today", merge_commit_sha=sha,
                     number=major_prs.get(sha), labels=labels)]

    monkeypatch.setattr(coordinator, "git", git)
    monkeypatch.setattr(changes, "git", git)
    monkeypatch.setattr(coordinator, "api", github)
    monkeypatch.setattr(coordinator, "changes", lambda old, new: "docs" if new == docs else "package")
    monkeypatch.setattr(registry, "package", lambda: scope)
    monkeypatch.setattr(registry, "remote", lambda *args: None)
    for key, value in dict(FIRST_SHA=first, GITHUB_SHA=first, APPROVED_PACKAGE=scope,
                           MODE="bootstrap", GITHUB_RUN_ID="10", ARTIFACT="20", DIGEST="a"*64).items():
        monkeypatch.setenv(key, value)
    return records, tags


@pytest.mark.parametrize("branch", ["main", "test", "Kochi-Hackathon"])
def test_release_rejects_merges_outside_prod(monkeypatch, branch):
    sha = "a" * 40
    pull = dict(base={"ref": branch}, merged_at="today", merge_commit_sha=sha)
    monkeypatch.setattr(coordinator, "api", lambda path: [pull])
    with pytest.raises(ValueError, match="protected prod"):
        coordinator.reviewed_pr(sha)


def test_two_merges_and_recovery(monkeypatch):
    first, second = "a" * 40, "c" * 40
    records, tags = setup_queue(monkeypatch)
    reserved = coordinator.plan()
    assert reserved["version"] == "2.0.0"
    # A test failure cannot advance to publication.
    with pytest.raises(ValueError):
        coordinator.checkpoint(reserved, "pypi")
    assert coordinator.plan() == reserved
    tested = coordinator.checkpoint(reserved, "tested")
    verified = coordinator.checkpoint(tested, "pypi")
    # npm outage, new run. The original archive and completed PyPI check survive.
    monkeypatch.setenv("GITHUB_RUN_ID", "11")
    assert coordinator.plan() == verified
    assert coordinator.checkpoint(verified, "tested") == verified
    assert verified["run"] == "10" and verified["artifact"] == "20"
    coordinator.checkpoint(verified, "npm")
    tags["v2.0.0"] = first
    released = coordinator.checkpoint(verified, "released")
    assert coordinator.plan() == released  # retry failed site only
    coordinator.checkpoint(released, "done")
    assert not coordinator.plan()

    monkeypatch.setenv("MODE", "active")
    monkeypatch.setenv("GITHUB_SHA", second)
    assert coordinator.plan()["sha"] == second
    assert coordinator.plan()["version"] == "2.0.1"
    assert set(records) == {first, second}


def test_partial_upload_and_mismatch(tmp_path):
    wheel, source = tmp_path / "deployr.whl", tmp_path / "deployr.tar.gz"
    wheel.write_bytes(b"wheel")
    source.write_bytes(b"source")
    file = {"filename": wheel.name, "yanked": False,
            "digests": {"sha256": hashlib.sha256(b"wheel").hexdigest()}}
    assert registry.missing([wheel, source], {"urls": [file]}, "pypi") == [source]
    wheel.write_bytes(b"other")
    with pytest.raises(ValueError, match="checksum"):
        registry.missing([wheel, source], {"urls": [file]}, "pypi")
    integrity = base64.b64encode(hashlib.sha512(source.read_bytes()).digest()).decode()
    record = {"dist": {"integrity": f"sha512-{integrity}"}}
    assert registry.missing([source], record, "npm") == []
    with pytest.raises(ValueError, match="integrity"):
        registry.missing([wheel], record, "npm")


def test_changed_distribution(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    Path("dist").mkdir()
    path = Path("dist/package.tgz")
    path.write_bytes(b"archive")
    monkeypatch.setenv("RECORD", json.dumps({"digest": coordinator.digest()}))
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="tested artifacts"):
        coordinator.main("npm")


def test_workflow_permissions_and_activation():
    workflows = ROOT / ".github/workflows"
    for path in [*workflows.glob("*.yml"), ROOT / "packaging/release/action.yml"]:
        text = path.read_text()
        for action in re.findall(r"\buses: (\S+)", text):
            assert action.startswith("./") or re.fullmatch(r"[\w/-]+@[0-9a-f]{40}", action)
        assert "secrets." not in text
    release = yaml.load((workflows / "release.yml").read_text(), Loader=yaml.BaseLoader)
    assert set(release["on"]) == {"push", "workflow_dispatch"}
    for filename in ("package-tests.yml", "release.yml", "docs.yml"):
        workflow = yaml.load((workflows / filename).read_text(), Loader=yaml.BaseLoader)
        assert workflow["on"]["push"] == {"branches": ["prod"]}
    assert release["concurrency"]["queue"] == "max"
    jobs = release["jobs"]
    gate = jobs["plan"]["if"]
    for rule in ("!github.event.repository.fork", "github.ref == 'refs/heads/prod'",
                 "github.ref_protected", "github.repository == vars.DEPLOYR_DESTINATION",
                 "vars.DEPLOYR_MODE == 'active'", "vars.DEPLOYR_LICENSE_APPROVED == 'yes'",
                 "vars.DEPLOYR_NPM_PACKAGE != ''"):
        assert rule in gate
    for registry_name in ("pypi", "npm"):
        assert jobs[registry_name]["permissions"]["id-token"] == "write"
        assert jobs[registry_name]["environment"] == registry_name
        assert "id-token" not in jobs[f"verify-{registry_name}"]["permissions"]
    publish = jobs["npm"]["steps"][-1]["run"]
    assert "2.0.0" in publish
    assert publish.index("11.5.1") < publish.index("npm publish")
    validation = (workflows / "package-tests.yml").read_text()
    ci = yaml.load(validation, Loader=yaml.BaseLoader)
    assert ci["permissions"] == {"contents": "read"}
    assert all("write" not in job.get("permissions", {}).values() for job in ci["jobs"].values())
    assert "--verify --public" in validation
    assert {"pull_request", "push", "workflow_call"} <= set(ci["on"])


def test_candidate_checks_run_before_upload():
    workflow = ROOT / ".github/workflows/package-tests.yml"
    steps = yaml.load(workflow.read_text(), Loader=yaml.BaseLoader)["jobs"]["build"]["steps"]
    upload = next(i for i, step in enumerate(steps) if step.get("id") == "upload")
    commands = "\n".join(step.get("run", "") for step in steps[:upload])
    assert commands.index("npm ci --prefix packaging/npm") < commands.index("artifacts.py --version")
    for check in ("npm audit", "pip-audit==", "smoke.py --upgrade", "git diff --exit-code HEAD"):
        assert check in commands
    assert {"pip", "npm"} <= {step.get("with", {}).get("cache") for step in steps}


def test_partial_pypi_verification_and_retry(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("dist").mkdir()
    wheel = Path("dist/deployr-2.0.0.whl")
    source = Path("dist/deployr-2.0.0.tar.gz")
    wheel.write_bytes(b"wheel")
    source.write_bytes(b"source")
    files = [{"filename": path.name, "yanked": False,
              "digests": {"sha256": hashlib.sha256(path.read_bytes()).hexdigest()}}
             for path in (wheel, source)]
    monkeypatch.setattr(registry, "remote", lambda *args: {"urls": files[:1]})
    with pytest.raises(ValueError, match="publication incomplete"):
        registry.stage("pypi", "2.0.0", verify=True)
    registry.stage("pypi", "2.0.0", verify=False)
    assert list(Path("pending").iterdir()) == [Path("pending", source.name)]
    with pytest.raises(ValueError, match="staging directory"):
        registry.stage("pypi", "2.0.0", verify=False)


def test_two_queued_major_releases_keep_their_notes_on_retry(monkeypatch):
    first, second = "c" * 40, "d" * 40
    records, tags = setup_queue(monkeypatch, {first: 17, second: 18})
    anchor = tags["v2.0.0"] = "a" * 40
    records[anchor] = dict(context=coordinator.CONTEXT, creator={"login": "github-actions[bot]"},
                           description="2.0.0 done 9 19 digest")
    monkeypatch.setenv("MODE", "active")
    monkeypatch.setenv("GITHUB_SHA", second)
    calls = []
    github = coordinator.api

    def publish(path, **data):
        if path == "releases/generate-notes":
            return {"body": "Changes"}
        if path == "releases":
            calls.append(data)
            return
        return github(path, **data)

    monkeypatch.setattr(coordinator, "api", publish)
    for sha, number, version in [(first, 17, "3.0.0"), (second, 18, "4.0.0")]:
        record = coordinator.plan()
        assert record["sha"] == sha and record["version"] == version
        for step in ("tested", "pypi", "npm"):
            record = coordinator.checkpoint(record, step)
        retry = coordinator.plan()
        assert retry == record and retry["migration_pr"] == number
        coordinator.release(retry)
        tag = f"v{version}"
        assert calls[-1] == dict(tag_name=tag, name=tag, target_commitish=sha,
                                 body=f"Changes\n\nMigration for PR {number}")
        tags[tag] = sha
        coordinator.checkpoint(retry, "released")
        coordinator.checkpoint(retry, "done")
    assert not coordinator.plan()
    assert len(calls) == 2


def test_registry_conflict_blocks_reservation(monkeypatch):
    monkeypatch.setenv("MODE", "active")
    monkeypatch.setenv("APPROVED_PACKAGE", "@example/deployr")
    monkeypatch.setenv("FIRST_SHA", "a" * 40)
    monkeypatch.setattr(registry, "package", lambda: "@example/deployr")
    monkeypatch.setattr(coordinator, "oldest", lambda *args: ("b" * 40, "2.0.0"))
    monkeypatch.setattr(coordinator, "status", lambda *args: None)
    monkeypatch.setattr(coordinator, "reviewed_pr", lambda *args: {"labels": []})
    monkeypatch.setattr(coordinator, "git", lambda command, *args:
                        '{"name":"@example/deployr"}' if command == "show" else "")
    monkeypatch.setattr(registry, "remote", lambda name, version: {} if name == "npm" else None)
    with pytest.raises(ValueError, match="unrecorded npm"):
        coordinator.plan()


@pytest.mark.parametrize("candidate", ["deployr", "@other/deployr", "@example/unrelated"])
def test_unapproved_package_cannot_reserve(monkeypatch, tmp_path, candidate):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MODE", "active")
    monkeypatch.setenv("APPROVED_PACKAGE", "@example/deployr")
    manifest = Path("packaging/npm/package.json")
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"name": candidate}))
    with pytest.raises(ValueError, match="scoped|approved"):
        coordinator.plan()


def test_comparison_failure_blocks_version(monkeypatch):
    calls = []

    def fail(args):
        calls.append(args)
        raise subprocess.CalledProcessError(1, args)

    monkeypatch.setattr(subprocess, "check_output", fail)
    monkeypatch.setattr(changes.time, "sleep", lambda delay: None)
    with pytest.raises(subprocess.CalledProcessError):
        changes.changes("old", "new")
    assert len(calls) == 2


def test_major_pr_needs_migration_notes_before_publication(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    event = {"number": 17, "labels": [{"name": "release:major"}]}
    with pytest.raises(ValueError, match="pr-17.md"):
        changes.validate_pr(event)
    migration = Path("packaging/release/notes/pr-17.md")
    migration.parent.mkdir(parents=True)
    migration.with_name("pr-18.md").write_text("Other release")
    migration.write_text("  ")
    with pytest.raises(ValueError, match="pr-17.md"):
        changes.validate_pr(event)
    migration.write_text("Move the database.")
    changes.validate_pr(event)
    changes.validate_pr({"labels": []})


def test_docs_follow_published_release_until_next_package(monkeypatch):
    history = {"b": "docs", "c": "skip"}

    def git(*args):
        if args[0] == "tag":
            assert args[args.index("--merged") + 1] == "origin/prod"
            return "v2.0.0"
        if args[1] == "-1":
            return "a"
        assert args == ("rev-list", "--first-parent", "--reverse", "a..origin/prod")
        return "\n".join(history)

    monkeypatch.setattr(changes, "git", git)
    monkeypatch.setattr(changes, "changes", lambda before, after: history[after])
    assert changes.docs_revision("a") == "b"
    history.update(d="docs", e="package", f="docs")
    assert changes.docs_revision("a") == "d"
    assert changes.docs_revision("") == "d"
    with pytest.raises(ValueError, match="superseded"):
        changes.docs_revision("old")


def test_production_job_boundaries():
    workflows = ROOT / ".github/workflows"
    jobs = yaml.load((workflows / "release.yml").read_text(), Loader=yaml.BaseLoader)["jobs"]
    for name in ("pypi", "npm"):
        publish, verify, mark = (jobs[prefix + name] for prefix in ("", "verify-", "mark-"))
        for job in (publish, verify, mark):
            assert job["steps"][0]["with"]["ref"] == "${{ fromJSON(needs.tested.outputs.record).sha }}"
        assert "write" not in verify["permissions"].values()
        assert "GH_TOKEN" not in str(verify)
        assert mark["permissions"]["statuses"] == "write"
        assert f"verify-{name}" in mark["needs"]
    docs = yaml.load((workflows / "docs.yml").read_text(), Loader=yaml.BaseLoader)["jobs"]
    target = next(step for step in docs["site"]["steps"] if step.get("id") == "target")
    assert "github.ref == 'refs/heads/prod' && github.ref_protected" in target["if"]
    assert docs["deploy"]["concurrency"]["group"] == "deployr-pages"
    steps = {step.get("id"): step for step in docs["deploy"]["steps"]}
    assert "changes.py docs" in steps["current"]["run"]
    assert steps["pages"]["if"] == "steps.current.outputs.deploy == 'yes'"


@pytest.mark.parametrize("checkout,manifest", [("a", "b"), ("b", "a")])
def test_resume_requires_recorded_source(tmp_path, monkeypatch, checkout, manifest):
    monkeypatch.chdir(tmp_path)
    Path("dist").mkdir()
    Path("dist/release-manifest.json").write_text(json.dumps({
        "base_revision": manifest, "version": "2.0.0",
    }))
    monkeypatch.setenv("RECORD", json.dumps({
        "digest": coordinator.digest(), "sha": "a", "version": "2.0.0",
    }))
    monkeypatch.setattr(coordinator, "git", lambda *args: checkout)
    with pytest.raises(ValueError, match="recorded revision"):
        coordinator.main("verify-pypi")


def test_candidate_cross_platform_matrix():
    workflow = ROOT / ".github/workflows/package-tests.yml"
    jobs = yaml.load(workflow.read_text(), Loader=yaml.BaseLoader)["jobs"]
    installs = jobs["install"]["strategy"]["matrix"]
    assert "3.9" in installs["python"]
    assert jobs["install"]["runs-on"] == "${{ matrix.python == '3.9' && 'ubuntu-24.04' || matrix.os }}"
    assert any(cell["os"] == "windows-latest" for cell in installs["include"])
    images = jobs["linux"]["strategy"]["matrix"]["image"]
    assert {image.split(":")[0] for image in images} == {
        "debian", "fedora", "archlinux", "opensuse/tumbleweed"
    }
    assert jobs["linux"]["needs"] == "build"

import json
import urllib.request

from flask import Blueprint, request, jsonify

import db
from services.components_service import (
    check_http_server_in_repo,
    detect_stack_from_github,
    normalize_runtime,
    resolve_start_command,
)

tools_bp = Blueprint("tools", __name__)
DB_OK = True  # overridden to False only if init_db() fails at server startup


def _enrich_from_github(owner, repo):
    """Best-effort metadata pull from the public GitHub API (unauthenticated)."""
    if not owner or not repo:
        return {}
    try:
        req = urllib.request.Request(
            f"https://api.github.com/repos/{owner}/{repo}",
            headers={"User-Agent": "Deployr", "Accept": "application/vnd.github+json"},
        )
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        out = {}
        if data.get("description"):
            out["description"] = data["description"]
        if data.get("language"):
            out["language"] = data["language"]
        if data.get("default_branch"):
            out["branch"] = data["default_branch"]
        if data.get("name"):
            out["name"] = data["name"].replace("-", " ").replace("_", " ").title()
        return out
    except Exception as e:
        print(f"[deployr] GitHub enrich failed for {owner}/{repo}: {e}")
        return {}


@tools_bp.route("/api/tools", methods=["GET"])
def list_tools_endpoint():
    """Returns the catalogue of deployable tools from the local database."""
    if not DB_OK:
        return jsonify({"tools": [], "error": "database unavailable"})
    try:
        return jsonify({"tools": db.list_tools()})
    except Exception as e:
        return jsonify({"tools": [], "error": str(e)}), 500


@tools_bp.route("/api/tools/inspect", methods=["POST"])
def inspect_tool_endpoint():
    """Parse a pasted git URL into a tool record (with GitHub enrichment) — not saved."""
    url = (request.json or {}).get("url", "").strip()
    if not url:
        return jsonify({"success": False, "message": "Missing 'url'."}), 400
    derived = db.derive_from_url(url)
    if derived.get("_host") == "github":
        owner, repo = derived.get("_owner"), derived.get("_repo")
        derived.update(_enrich_from_github(owner, repo))
        derived.update(detect_stack_from_github(owner, repo, derived.get("branch") or "main"))
    if (derived.get("runtime") or "python") != "python":
        derived["entry_file"] = ""
        derived["app_var_name"] = ""
        derived["python_version"] = ""
    derived["runtime"] = normalize_runtime(derived.get("runtime"))
    _, server_package = resolve_start_command(derived)
    server_check = check_http_server_in_repo(
        derived.get("git_url") or derived.get("url") or "",
        branch=derived.get("branch") or "main",
        runtime=derived["runtime"],
        server_package=server_package,
    )
    derived["needs_server_pr"] = bool(
        server_check["checked"] and not server_check["has_server"]
    )
    derived["server_package"] = server_check["server_package"] or server_package
    if DB_OK:
        derived["id"] = db.ensure_unique_id(derived.get("id"))
    else:
        derived["id"] = db.slugify(derived.get("id") or "tool")
    derived["tool"] = derived["id"]
    derived["url"] = f"https://{derived['tool']}.toolforge.org/"
    for k in ("_host", "_owner", "_repo"):
        derived.pop(k, None)
    return jsonify({"success": True, "tool": derived})


@tools_bp.route("/api/tools/server-pr-status", methods=["POST"])
def server_pr_status_endpoint():
    """Check whether a tool needs an HTTP server setup PR."""
    data = request.json or {}
    git_url = (data.get("git_url") or data.get("url") or "").strip()
    if not git_url:
        return jsonify({"success": False, "message": "Missing 'git_url'."}), 400

    runtime = normalize_runtime(data.get("runtime"))
    _, server_package = resolve_start_command({
        "runtime": runtime,
        "start_command": data.get("start_command") or "",
        "port": data.get("port") or 8000,
        "entry_file": data.get("entry_file") or "app.py",
        "app_var_name": data.get("app_var_name") or "app",
    })
    check = check_http_server_in_repo(
        git_url,
        branch=data.get("branch") or "main",
        runtime=runtime,
        server_package=server_package,
    )
    return jsonify({
        "success": True,
        "needs_server_pr": bool(check["checked"] and not check["has_server"]),
        "server_package": check["server_package"] or server_package,
        "reason": check["reason"],
    })


@tools_bp.route("/api/tools", methods=["POST"])
def create_tool_endpoint():
    """Add (or update by id) a tool in the catalogue."""
    if not DB_OK:
        return jsonify({"success": False, "message": "database unavailable"}), 503
    data = request.json or {}
    if not data.get("git_url"):
        return jsonify({"success": False, "message": "Missing 'git_url'."}), 400
    tool_account = (data.get("tool") or "").strip()
    if not tool_account:
        return jsonify({"success": False, "message": "Missing 'tool' Tool account."}), 400
    # Always derive a complete base from the URL, then overlay any client values,
    # so required fields (repo, url, …) are never missing.
    base = db.derive_from_url(data["git_url"])
    for k in ("_host", "_owner", "_repo"):
        base.pop(k, None)
    if data.get("runtime") and data.get("runtime") != "python":
        base["entry_file"] = ""
        base["app_var_name"] = ""
        base["python_version"] = ""
    merged = {**base, **{k: v for k, v in data.items() if v not in (None, "")}}
    merged["tool"] = db.slugify(tool_account)
    if not data.get("id"):
        merged["id"] = db.ensure_unique_id(db.slugify(tool_account))
    try:
        stored = db.upsert_tool(merged)
        return jsonify({"success": True, "tool": stored})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500


@tools_bp.route("/api/tools/<tid>", methods=["DELETE"])
def delete_tool_endpoint(tid):
    """Remove a tool from the catalogue."""
    if not DB_OK:
        return jsonify({"success": False, "message": "database unavailable"}), 503
    try:
        ok = db.delete_tool(tid)
        return jsonify({"success": ok, "message": "deleted" if ok else "not found"})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

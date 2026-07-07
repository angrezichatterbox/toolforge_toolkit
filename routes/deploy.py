from flask import Blueprint, request, jsonify
from services.config_service import load_config, build_config, validate_config
from services.deploy_service import deploy_from_url

deploy_bp = Blueprint('deploy', __name__)

@deploy_bp.route("/api/deploy", methods=["POST"])
def deploy_endpoint():
    """Endpoint that downloads source code from request URL and deploys to Toolforge."""
    data = request.json or {}
    url = data.get("url")
    username = (data.get("username") or "").strip()
    tool_name = (data.get("tool_name") or "").strip()
    entry_file = data.get("entry_file", "app.py")
    app_var_name = data.get("app_var_name", "app")
    python_version = data.get("python_version", "python3.11")
    app_type = data.get("app_type")
    if not url:
        return jsonify({"success": False, "message": "Missing 'url', 'username' or 'tool_name' parameter in request body"}), 400

    # Start from saved config (has username, bastion_host, ssh_key), then
    # let request body override tool_name and any other per-deploy values.
    # config = load_config()
    # runtime = build_config(data)
    # if runtime.get("tool_name"):
    #     config["tool_name"] = runtime["tool_name"]

    # missing = validate_config(config)
    # if missing:
    #     return jsonify({"success": False, "message": f"Missing required fields: {', '.join(missing)}"}), 400

    # Extract env vars here to pass them separately
    env_vars = data.get("env_vars", {})

    # Execute pipeline
    result = deploy_from_url(url, username, tool_name, data, entry_file, app_var_name, python_version, app_type, env_vars)
    return jsonify(result)

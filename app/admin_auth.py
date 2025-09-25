# app/admin_auth.py
import os
import functools
from flask import request, jsonify, current_app

ADMIN_TOKEN_ENV = "ADMIN_API_TOKEN"

def _get_token_from_env():
    return os.environ.get(ADMIN_TOKEN_ENV) or current_app.config.get("ADMIN_API_TOKEN")

def require_admin_token(fn):
    """
    Decorator for admin routes.
    Expects header: X-Admin-Token: <token>
    Token value must equal environment variable ADMIN_API_TOKEN
    """
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        expected = _get_token_from_env()
        if not expected:
            return jsonify({"error": "admin token not configured"}), 500
        provided = request.headers.get("X-Admin-Token", "")
        if not provided or provided != expected:
            return jsonify({"error": "unauthorized"}), 401
        return fn(*args, **kwargs)
    return wrapper

"""Shared JSON error format for every blueprint.

All API errors look like:
    {"error": {"code": "conflict", "message": "Table already reserved"}}
"""

from flask import jsonify
from werkzeug.exceptions import HTTPException

ERROR_CODES = {
    400: "invalid_input",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    422: "invalid_input",
    500: "database_error",
}


def error(message, status):
    """Return a (response, status) tuple in the team's error format."""
    return jsonify({
        "error": {
            "code": ERROR_CODES.get(status, "error"),
            "message": message,
        }
    }), status


def register_error_handlers(app, jwt):
    """Make Flask and Flask-JWT-Extended errors use the same JSON format."""

    @app.errorhandler(HTTPException)
    def handle_http_exception(exc):
        return error(exc.description, exc.code)

    # Flask-JWT-Extended returns {"msg": ...} by default; replace with ours.
    @jwt.unauthorized_loader
    def missing_token(reason):
        return error(f"Authentication required: {reason}", 401)

    @jwt.invalid_token_loader
    def invalid_token(reason):
        return error(f"Invalid token: {reason}", 401)

    @jwt.expired_token_loader
    def expired_token(_header, _payload):
        return error("Token has expired", 401)

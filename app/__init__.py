"""Flask application factory.

Start the API with:
    python -m flask --app app:create_app run --debug
"""

import os

from dotenv import load_dotenv
from flask import Flask
from flask_jwt_extended import JWTManager

from app.errors import register_error_handlers
from app.reservations import reservations_bp
from app.tables import tables_bp
from app.waitlist import waitlist_bp
from app.auth import auth_bp, register_auth_handlers


def create_app(test_config=None):
    """Build the app. Tests may pass a dict to override configuration."""
    load_dotenv()

    app = Flask(__name__)
    app.config["JWT_SECRET_KEY"] = os.environ["JWT_SECRET_KEY"]

    if test_config:
        app.config.update(test_config)

    jwt = JWTManager(app)

    # Missing/invalid tokens, unknown routes and wrong methods return the
    # shared {"error": {"code", "message"}} format.
    register_error_handlers(app, jwt)
    register_auth_handlers(app, jwt)

    # Register each module's routes.
    # TODO(integration): register auth_bp when app/auth.py is merged.
    app.register_blueprint(auth_bp)
    app.register_blueprint(reservations_bp)
    app.register_blueprint(tables_bp)
    app.register_blueprint(waitlist_bp)

    return app

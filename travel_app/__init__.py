"""Flask application factory for Roamly."""

import os
import secrets

from flask import Flask, render_template, session

from .db import init_app as init_db_app


def create_app(test_config=None):
    """Create and configure the Flask application."""

    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY", "change-this-in-production"),
        DATABASE=os.path.join(app.instance_path, "travel.sqlite3"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )

    if test_config is not None:
        app.config.update(test_config)

    os.makedirs(app.instance_path, exist_ok=True)
    init_db_app(app)

    @app.before_request
    def ensure_csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)

    @app.context_processor
    def inject_csrf_token():
        return {"csrf_token": lambda: session["csrf_token"]}

    from .routes import main

    app.register_blueprint(main)

    @app.errorhandler(404)
    def not_found(error):
        return render_template("404.html"), 404

    return app

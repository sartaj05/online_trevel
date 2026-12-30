"""Flask application factory for Roamly."""

import os
import secrets
import logging
import sqlite3

import click
from flask import Flask, g, jsonify, render_template, request, session

from .db import init_app as init_db_app, seed_destinations
from .config import CONFIGS


def create_app(test_config=None):
    """Create and configure the Flask application."""

    app = Flask(__name__, instance_relative_config=True)
    config_name = os.environ.get("ROAMLY_ENV", "development").lower()
    app.config.from_object(CONFIGS.get(config_name, CONFIGS["development"]))
    app.config.setdefault("DATABASE", os.path.join(app.instance_path, "travel.sqlite3"))

    if test_config is not None:
        app.config.update(test_config)

    os.makedirs(app.instance_path, exist_ok=True)
    init_db_app(app)

    if not app.debug:
        app.logger.setLevel(logging.INFO)

    @app.before_request
    def assign_request_id():
        g.request_id = secrets.token_hex(8)

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        response.headers["X-Request-ID"] = g.get("request_id", "unknown")
        if request.path.startswith("/api/"):
            response.headers["X-API-Version"] = "v1" if "/v1/" in request.path else "legacy"
            if request.path.startswith("/api/v1/") and not request.path.startswith("/api/v1/admin") and request.method == "GET":
                response.headers.setdefault("Cache-Control", "public, max-age=60, stale-while-revalidate=300")
        if request.path.startswith("/static/"):
            response.headers.setdefault("Cache-Control", "public, max-age=86400")
        app.logger.info(
            "request_id=%s method=%s path=%s status=%s",
            g.get("request_id", "unknown"),
            request.method,
            request.path,
            response.status_code,
        )
        return response

    @app.before_request
    def ensure_csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)

    @app.context_processor
    def inject_csrf_token():
        return {"csrf_token": lambda: session["csrf_token"]}

    @app.cli.command("seed-db")
    def seed_db_command():
        """Seed built-in destinations into the configured database."""

        seed_destinations()
        click.echo("Destination seed data is ready.")

    @app.cli.command("backup-db")
    @click.option("--output", type=click.Path(dir_okay=False), required=True, help="Destination SQLite file.")
    def backup_db_command(output):
        """Create a consistent SQLite backup."""

        source_path = app.config["DATABASE"]
        source = sqlite3.connect(source_path)
        target = sqlite3.connect(output)
        try:
            source.backup(target)
            target.commit()
        finally:
            source.close()
            target.close()
        click.echo(f"Database backup written to {output}")

    from .routes import main

    app.register_blueprint(main)

    @app.errorhandler(404)
    def not_found(error):
        if request.path.startswith("/api/"):
            return jsonify({"error": {"code": "not_found", "message": "Resource not found"}, "request_id": g.get("request_id")}), 404
        return render_template("404.html"), 404

    @app.errorhandler(400)
    def bad_request(error):
        if request.path.startswith("/api/"):
            return jsonify({"error": {"code": "bad_request", "message": str(error.description)}, "request_id": g.get("request_id")}), 400
        return render_template("404.html"), 400

    @app.errorhandler(500)
    def internal_server_error(error):
        app.logger.exception("unhandled server error")
        if request.path.startswith("/api/"):
            return jsonify({"error": {"code": "internal_error", "message": "Unexpected server error"}, "request_id": g.get("request_id")}), 500
        return render_template("500.html"), 500

    @app.errorhandler(413)
    def request_too_large(error):
        if request.path.startswith("/api/"):
            return jsonify({"error": {"code": "payload_too_large", "message": "Request body is too large"}, "request_id": g.get("request_id")}), 413
        return render_template("413.html"), 413

    return app

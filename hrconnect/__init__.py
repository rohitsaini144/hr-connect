import logging
import os
import secrets
import uuid
from datetime import timedelta

from flask import Flask, g, jsonify, request, send_from_directory

from .db import close_db, init_schema, connect, get_db
from .security import ApiError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _secret(inst):
    path = os.path.join(inst, "secret.key")
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(secrets.token_hex(32))
    return open(path).read().strip()


ALLOWED_WHEN_PASSWORD_MUST_CHANGE = {"/api/me", "/api/logout", "/api/change-password", "/api/login"}


def production_checks(app, secret):
    """Refuse to start in production with settings that would put real data at risk."""
    if app.config.get("ENVIRONMENT") != "production":
        return
    problems = []
    if not app.config.get("SESSION_COOKIE_SECURE"):
        problems.append("HRC_SECURE_COOKIES must be 1 (the site must be served over HTTPS)")
    if not secret or len(secret) < 32:
        problems.append("HRC_SECRET_KEY must be set to a random value of at least 32 characters")
    if not str(app.config["DATABASE"]).startswith("postgres") and os.environ.get("HRC_ALLOW_SQLITE") != "1":
        problems.append("DATABASE_URL must point at PostgreSQL (SQLite files are lost when a hosting disk is wiped)")
    if os.environ.get("HRC_TEST_FAST_HASH"):
        problems.append("HRC_TEST_FAST_HASH must not be set")
    if problems:
        raise RuntimeError("Unsafe production configuration: " + "; ".join(problems))


def create_app(config=None):
    from .seed import seed_reference
    from . import api_admin, api_candidates, api_assets, api_employee, api_onboarding, api_reports

    inst = os.path.join(ROOT, "instance")
    os.makedirs(inst, exist_ok=True)
    app = Flask(__name__, static_folder="static", static_url_path="/static")
    app.config.update(
        DATABASE=os.environ.get("DATABASE_URL") or os.environ.get("HRC_DATABASE") or os.path.join(inst, "hrconnect.db"),
        SUPABASE_URL=os.environ.get("SUPABASE_URL", ""), SUPABASE_ANON_KEY=os.environ.get("SUPABASE_ANON_KEY", ""),
        SUPABASE_SERVICE_ROLE_KEY=os.environ.get("SUPABASE_SERVICE_ROLE_KEY", ""),
        SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("HRC_SECURE_COOKIES") == "1",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=int(os.environ.get("HRC_SESSION_HOURS", "8"))),
        MAX_CONTENT_LENGTH=2 * 1024 * 1024, ENVIRONMENT=os.environ.get("HRC_ENV", "development"),
        LOGIN_IP_MAX_FAILS=int(os.environ.get("HRC_LOGIN_IP_LIMIT", "30")))
    if config:
        app.config.update(config)
    secret = os.environ.get("HRC_SECRET_KEY") or app.config.get("SECRET_KEY")
    if str(app.config["DATABASE"]).startswith("postgres") and not secret:
        raise RuntimeError("Set HRC_SECRET_KEY when using a hosted database (sessions must survive restarts).")
    production_checks(app, secret)
    app.secret_key = secret or _secret(inst)
    hops = int(os.environ.get("HRC_PROXY_HOPS", "0"))
    if hops:       # behind a load balancer (Render, Nginx): trust that many X-Forwarded-* hops, no more
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=hops, x_proto=hops, x_host=hops)

    init_schema(app.config["DATABASE"])
    conn = connect(app.config["DATABASE"])
    seed_reference(conn)
    from .seed import seed_assets
    seed_assets(conn)
    from .seed import seed_onboarding
    seed_onboarding(conn)
    from .notifications import seed_rules
    seed_rules(conn)
    conn.close()

    app.teardown_appcontext(close_db)
    app.register_blueprint(api_admin.bp)
    app.register_blueprint(api_candidates.bp)
    app.register_blueprint(api_assets.bp)
    app.register_blueprint(api_employee.bp)
    app.register_blueprint(api_onboarding.bp)
    app.register_blueprint(api_reports.bp)

    @app.before_request
    def request_id():
        g.request_id = uuid.uuid4().hex[:12]

    @app.before_request
    def force_password_change():
        """A person whose password was set by an administrator may do nothing except change it (or sign out)."""
        if not request.path.startswith("/api/") or request.path in ALLOWED_WHEN_PASSWORD_MUST_CHANGE:
            return None
        from .security import current_user
        user = current_user()
        if user is not None and user["must_change_password"]:
            return jsonify(error="Please choose your own password before you continue.", code="password_change_required"), 403
        return None

    @app.before_request
    def csrf_guard():
        # Cookie sessions + SameSite=Lax + a custom header a cross-site form cannot send.
        if request.path.startswith("/api/") and request.method in ("POST", "PUT", "PATCH", "DELETE"):
            if request.headers.get("X-Requested-With") != "HRConnect":
                return jsonify(error="Missing request header."), 403

    @app.after_request
    def headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "same-origin"
        resp.headers["Content-Security-Policy"] = ("default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; "
                                                   "img-src 'self' data:; object-src 'none'; base-uri 'self'; form-action 'self'; "
                                                   "frame-ancestors 'none'")
        resp.headers["Permissions-Policy"] = "geolocation=(), camera=(), microphone=(), payment=()"
        resp.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        resp.headers["X-Request-ID"] = getattr(g, "request_id", "-")
        if app.config.get("SESSION_COOKIE_SECURE"):
            resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if request.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.errorhandler(ApiError)
    def api_error(e):
        try:
            get_db().rollback()
        except Exception:
            pass
        return jsonify(error=e.message, **e.extra), e.code

    @app.errorhandler(404)
    def nf(_):
        return (jsonify(error="Not found."), 404) if request.path.startswith("/api/") else ("Not found", 404)

    @app.errorhandler(405)
    def na(_):
        return jsonify(error="Method not allowed."), 405

    @app.errorhandler(413)
    def big(_):
        return jsonify(error="Request too large."), 413

    @app.errorhandler(Exception)
    def boom(e):
        logging.getLogger("hrconnect").exception("Unhandled error request_id=%s path=%s", getattr(g, "request_id", "-"), request.path)
        try:
            get_db().rollback()
        except Exception:
            pass
        return jsonify(error="Something went wrong on the server.", request_id=getattr(g, "request_id", None)), 500

    @app.get("/healthz")
    def healthz():
        """Liveness plus database check for load balancers. Reveals nothing about the system."""
        try:
            get_db().execute("SELECT 1").fetchone()
        except Exception:
            logging.getLogger("hrconnect").exception("Health check failed")
            return jsonify(status="unavailable"), 503
        return jsonify(status="ok")

    @app.get("/")
    def index():
        return send_from_directory(app.static_folder, "index.html")

    return app

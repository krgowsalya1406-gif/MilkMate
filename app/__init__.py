import os
from datetime import date
from flask import Flask, render_template, request, redirect, url_for, jsonify, make_response
from flask_login import current_user
from config import Config, database_uri
from .extensions import db, login_manager, migrate
from .security import csrf_token, check_csrf
from .i18n import t, get_lang
from .nav import nav_for


def create_app(overrides=None):
    app = Flask(__name__)
    app.config.from_object(Config)
    if overrides:
        app.config.update(overrides)
    if "SQLALCHEMY_DATABASE_URI" not in app.config:
        app.config["SQLALCHEMY_DATABASE_URI"] = database_uri()
    if not app.config.get("SECRET_KEY"):
        raise RuntimeError("SECRET_KEY is not set. Create one with: python -c \"import secrets; print(secrets.token_hex(32))\"")

    app.jinja_env.globals["csrf_token"] = csrf_token
    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"

    from .models import User

    @login_manager.user_loader
    def load_user(uid):
        u = db.session.get(User, int(uid))
        return u if u and u.active else None

    from .auth import bp as auth_bp
    from .core import bp as core_bp
    app.register_blueprint(auth_bp)
    app.register_blueprint(core_bp)
    from .resources import register_all
    register_all(app)
    from . import farm, milk, sales, market, reports, extras
    for mod in (farm, milk, sales, market, reports, extras):
        app.register_blueprint(mod.bp)

    @app.before_request
    def _csrf():
        check_csrf()

    @app.context_processor
    def _ctx():
        unread = 0
        if current_user.is_authenticated:
            from .models import Notification
            unread = Notification.query.filter(
                Notification.org_id == current_user.org_id, Notification.read.is_(False),
                (Notification.user_id.is_(None)) | (Notification.user_id == current_user.id)).count() if current_user.org_id else 0
        return dict(t=t, lang=get_lang(), csrf_token=csrf_token, theme=request.cookies.get("mm_theme", "light"),
                    nav=nav_for(current_user) if current_user.is_authenticated else [], unread=unread, today=date.today())

    @app.after_request
    def _headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        return resp

    @app.errorhandler(403)
    def _403(e):
        return render_template("error.html", code=403, msg="You do not have permission to open this page."), 403

    @app.errorhandler(404)
    def _404(e):
        return render_template("error.html", code=404, msg="That page or record was not found."), 404

    @app.errorhandler(400)
    def _400(e):
        return render_template("error.html", code=400, msg=getattr(e, "description", "Bad request.")), 400

    @app.errorhandler(500)
    def _500(e):
        db.session.rollback()
        return render_template("error.html", code=500, msg="Something went wrong on our side. Nothing was lost; please try again."), 500

    @app.route("/healthz")
    def healthz():
        return jsonify(status="ok")

    @app.route("/healthz/db")
    def healthz_db():
        try:
            db.session.execute(db.text("SELECT 1"))
            return jsonify(database="ok", tables=len(db.metadata.tables))
        except Exception as e:
            return jsonify(database="error", detail=type(e).__name__), 503

    @app.route("/set-lang/<code>")
    def set_lang(code):
        r = make_response(redirect(request.referrer or url_for("core.dashboard")))
        r.set_cookie("mm_lang", code if code in ("en", "ta") else "en", max_age=31536000, samesite="Lax")
        return r

    @app.route("/set-theme/<mode>")
    def set_theme(mode):
        r = make_response(redirect(request.referrer or url_for("core.dashboard")))
        r.set_cookie("mm_theme", "dark" if mode == "dark" else "light", max_age=31536000, samesite="Lax")
        return r

    @app.cli.command("init-db")
    def init_db():
        """Create tables directly (development). Production uses: flask db upgrade."""
        db.create_all()
        from .seed import ensure_schemes
        ensure_schemes()
        print("Tables created.")

    @app.cli.command("seed-schemes")
    def seed_schemes():
        """Load the verified government-scheme reference entries."""
        from .seed import ensure_schemes
        ensure_schemes()
        print("Schemes loaded.")

    @app.cli.command("create-super-admin")
    def create_super_admin():
        """Create a platform super admin. The password is typed at the prompt, never stored in code."""
        import getpass
        from .models import User
        email = input("Email: ").strip().lower()
        name = input("Name: ").strip()
        pw = getpass.getpass("Password (8+ chars, letters and numbers): ")
        from .auth import valid_password
        err = valid_password(pw)
        if err or not email or not name:
            raise SystemExit(err or "Email and name are required.")
        if User.query.filter_by(email=email).first():
            raise SystemExit("That email already exists.")
        u = User(email=email, name=name, role="super_admin")
        u.set_password(pw)
        db.session.add(u)
        db.session.commit()
        print("Super admin created.")

    return app

import hashlib
import re
import secrets
import smtplib
from datetime import datetime, timedelta
from email.message import EmailMessage
from flask import Blueprint, render_template, request, redirect, url_for, flash, current_app
from flask_login import login_user, logout_user, login_required, current_user
from .extensions import db
from .models import User, Org, PasswordReset
from .security import audit, too_many_attempts, record_attempt, clear_attempts

bp = Blueprint("auth", __name__)
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def valid_password(pw):
    if len(pw) < 8:
        return "Password must be at least 8 characters."
    if pw.isdigit() or pw.isalpha():
        return "Use both letters and numbers in the password."
    return None


def _client_key(prefix, ident):
    return f"{prefix}:{ident}:{request.remote_addr}"


@bp.route("/")
def home():
    if current_user.is_authenticated:
        return redirect(url_for("core.dashboard"))
    return redirect(url_for("auth.login"))


@bp.route("/register", methods=["GET", "POST"])
def register():
    """Creates a new dairy business and its owner account. Other roles are created by the owner."""
    if request.method == "POST":
        f = request.form
        name, org_name = f.get("name", "").strip(), f.get("org", "").strip()
        email, pw = f.get("email", "").strip().lower(), f.get("password", "")
        err = None
        if not (name and org_name):
            err = "Your name and the dairy name are required."
        elif len(name) > 120 or len(org_name) > 120:
            err = "Name is too long."
        elif not EMAIL_RE.match(email) or len(email) > 190:
            err = "Enter a valid email address."
        elif User.query.filter_by(email=email).first():
            err = "That email is already registered."
        else:
            err = valid_password(pw)
        if err:
            flash(err, "err")
            return render_template("register.html", form=f), 400
        org = Org(name=org_name)
        db.session.add(org)
        db.session.flush()
        u = User(org_id=org.id, email=email, name=name, role="owner", phone=f.get("phone", "").strip()[:20])
        u.set_password(pw)
        db.session.add(u)
        db.session.commit()
        login_user(u)
        audit("register", "org", org.id)
        return redirect(url_for("core.dashboard"))
    return render_template("register.html", form={})


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email, pw = request.form.get("email", "").strip().lower(), request.form.get("password", "")
        key = _client_key("login", email)
        if too_many_attempts(key):
            flash("Too many failed attempts. Please wait 15 minutes and try again.", "err")
            return render_template("login.html"), 429
        u = User.query.filter_by(email=email).first()
        if u and u.active and u.check_password(pw):
            clear_attempts(key)
            login_user(u)
            audit("login")
            nxt = request.args.get("next", "")
            return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("core.dashboard"))
        record_attempt(key)
        flash("Wrong email or password.", "err")
        return render_template("login.html"), 401
    return render_template("login.html")


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    audit("logout")
    logout_user()
    return redirect(url_for("auth.login"))


def _send_mail(to, subject, body):
    c = current_app.config
    if not (c["SMTP_HOST"] and c["SMTP_FROM"]):
        return False
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = c["SMTP_FROM"], to, subject
    m.set_content(body)
    with smtplib.SMTP(c["SMTP_HOST"], 587, timeout=15) as s:
        s.starttls()
        if c["SMTP_USER"]:
            s.login(c["SMTP_USER"], c["SMTP_PASSWORD"])
        s.send_message(m)
    return True


@bp.route("/forgot", methods=["GET", "POST"])
def forgot():
    configured = bool(current_app.config["SMTP_HOST"] and current_app.config["SMTP_FROM"])
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        key = _client_key("forgot", email)
        if too_many_attempts(key, limit=5, minutes=60):
            flash("Too many requests. Try again later.", "err")
            return render_template("forgot.html", configured=configured), 429
        record_attempt(key)
        u = User.query.filter_by(email=email, active=True).first()
        if u and configured:
            token = secrets.token_urlsafe(32)
            db.session.add(PasswordReset(user_id=u.id, token_hash=hashlib.sha256(token.encode()).hexdigest(),
                                         expires_at=datetime.utcnow() + timedelta(hours=1)))
            db.session.commit()
            try:
                _send_mail(u.email, "MilkMate password reset",
                           f"Open this link within 1 hour to set a new password:\n{url_for('auth.reset', token=token, _external=True)}")
            except Exception:
                current_app.logger.exception("reset mail failed")
        # same message whether or not the account exists
        flash("If that email is registered and email sending is set up, a reset link has been sent. "
              "Otherwise ask your dairy owner to reset your password.", "ok")
        return redirect(url_for("auth.login"))
    return render_template("forgot.html", configured=configured)


@bp.route("/reset/<token>", methods=["GET", "POST"])
def reset(token):
    h = hashlib.sha256(token.encode()).hexdigest()
    pr = PasswordReset.query.filter_by(token_hash=h, used=False).first()
    if not pr or pr.expires_at < datetime.utcnow():
        flash("This reset link is invalid or has expired.", "err")
        return redirect(url_for("auth.forgot"))
    if request.method == "POST":
        pw = request.form.get("password", "")
        err = valid_password(pw)
        if err:
            flash(err, "err")
            return render_template("reset.html"), 400
        u = db.session.get(User, pr.user_id)
        u.set_password(pw)
        pr.used = True
        db.session.commit()
        audit("password_reset", "user", u.id)
        flash("Password changed. Please log in.", "ok")
        return redirect(url_for("auth.login"))
    return render_template("reset.html")

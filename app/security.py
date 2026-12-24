import hmac
import secrets
from functools import wraps
from flask import session, request, abort, g, current_app
from flask_login import current_user
from .extensions import db
from .models import AuditLog, LoginAttempt
from datetime import datetime, timedelta


def csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_urlsafe(32)
    return session["_csrf"]


def check_csrf():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        sent = request.form.get("_csrf") or request.headers.get("X-CSRF-Token", "")
        real = session.get("_csrf", "")
        if not real or not hmac.compare_digest(str(sent), real):
            abort(400, "Form expired. Go back, refresh the page and try again.")


def roles_required(*roles):
    """Backend role check. 'owner' and 'super_admin' always pass unless the view is super-admin only."""
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            if not current_user.is_authenticated:
                return current_app.login_manager.unauthorized()
            allowed = set(roles)
            if "super_admin" not in roles:
                allowed.add("owner")
            if current_user.role not in allowed:
                audit("denied", detail=f"{request.method} {request.path}")
                abort(403)
            return fn(*a, **kw)
        return wrapper
    return deco


def org_id():
    return current_user.org_id


def audit(action, entity=None, entity_id=None, detail=None):
    try:
        uid = current_user.id if current_user.is_authenticated else None
        oid = current_user.org_id if current_user.is_authenticated else None
        db.session.add(AuditLog(org_id=oid, user_id=uid, action=action, entity=entity,
                                entity_id=entity_id, detail=(detail or "")[:500]))
        db.session.commit()
    except Exception:
        db.session.rollback()


def too_many_attempts(key, limit=8, minutes=15):
    since = datetime.utcnow() - timedelta(minutes=minutes)
    n = LoginAttempt.query.filter(LoginAttempt.key == key, LoginAttempt.at >= since).count()
    return n >= limit


def record_attempt(key):
    db.session.add(LoginAttempt(key=key))
    db.session.commit()


def clear_attempts(key):
    LoginAttempt.query.filter_by(key=key).delete()
    db.session.commit()

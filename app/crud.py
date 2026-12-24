"""Small declarative CRUD engine: list+search, create, edit, delete with validation,
org scoping, role checks, CSRF (global) and audit logging."""
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import login_required, current_user
from sqlalchemy import or_
from .extensions import db
from .security import roles_required, audit, org_id


class F:
    def __init__(self, name, label, kind="text", required=True, choices=None, minv=None, maxv=None,
                 fk=None, default=None, maxlen=255, help=None, readonly_on_edit=False):
        self.name, self.label, self.kind, self.required = name, label, kind, required
        self.choices, self.minv, self.maxv, self.fk = choices, minv, maxv, fk
        self.default, self.maxlen, self.help = default, maxlen, help
        self.readonly_on_edit = readonly_on_edit

    def options(self):
        """[(value,label)] for choice / fk fields, scoped to the user's org."""
        if self.kind == "choice":
            return [(c, c.replace("_", " ").title()) for c in self.choices]
        if self.kind == "fk":
            model, attr = self.fk
            q = model.query
            if hasattr(model, "org_id"):
                q = q.filter_by(org_id=org_id())
            return [(r.id, getattr(r, attr)) for r in q.order_by(getattr(model, attr)).all()]
        return []

    def parse(self, raw):
        raw = (raw or "").strip() if isinstance(raw, str) else raw
        if self.kind == "bool":
            return bool(raw)
        if raw in (None, ""):
            if self.required:
                raise ValueError(f"{self.label} is required.")
            return None
        k = self.kind
        if k in ("text", "textarea", "phone"):
            if len(raw) > self.maxlen:
                raise ValueError(f"{self.label} is too long (max {self.maxlen}).")
            if k == "phone" and not (7 <= len(raw.replace(" ", "").lstrip("+")) <= 15 and raw.replace(" ", "").lstrip("+").isdigit()):
                raise ValueError(f"{self.label} must be a phone number (7-15 digits).")
            return raw
        if k == "int":
            try:
                v = int(raw)
            except ValueError:
                raise ValueError(f"{self.label} must be a whole number.")
        elif k == "decimal":
            try:
                v = Decimal(raw)
            except InvalidOperation:
                raise ValueError(f"{self.label} must be a number.")
            if not v.is_finite():
                raise ValueError(f"{self.label} must be a number.")
        elif k == "date":
            try:
                return datetime.strptime(raw, "%Y-%m-%d").date()
            except ValueError:
                raise ValueError(f"{self.label} must be a valid date.")
        elif k == "choice":
            if raw not in self.choices:
                raise ValueError(f"{self.label}: choose one of the listed options.")
            return raw
        elif k == "fk":
            try:
                v = int(raw)
            except ValueError:
                raise ValueError(f"{self.label}: choose from the list.")
            model, _ = self.fk
            q = model.query.filter_by(id=v)
            if hasattr(model, "org_id"):
                q = q.filter_by(org_id=org_id())
            if not q.first():
                raise ValueError(f"{self.label}: choose from the list.")
            return v
        else:
            raise ValueError("unknown field type")
        if self.minv is not None and v < self.minv:
            raise ValueError(f"{self.label} must be at least {self.minv}.")
        if self.maxv is not None and v > self.maxv:
            raise ValueError(f"{self.label} must be at most {self.maxv}.")
        return v


class Resource:
    def __init__(self, name, model, title, fields, columns, search=(), read=(), write=(),
                 order=None, validate=None, can_delete=None, after_save=None, delete_note=None,
                 filters=(), extra_links=()):
        self.name, self.model, self.title = name, model, title
        self.fields, self.columns, self.search = fields, columns, search
        self.read, self.write = tuple(read), tuple(write)
        self.order, self.validate, self.can_delete, self.after_save = order, validate, can_delete, after_save
        self.delete_note, self.filters, self.extra_links = delete_note, filters, extra_links

    def display(self, row, col):
        """col = attribute name or (attr, label)."""
        attr = col[0] if isinstance(col, tuple) else col
        for f in self.fields:
            if f.name == attr and f.kind == "fk":
                model, a = f.fk
                v = getattr(row, attr)
                obj = db.session.get(model, v) if v else None
                return getattr(obj, a) if obj else "-"
        v = getattr(row, attr, None)
        if v is None:
            return "-"
        if isinstance(v, bool):
            return "Yes" if v else "No"
        if isinstance(v, Decimal):
            return f"{v:,.2f}"
        if isinstance(v, str):
            return v.replace("_", " ").title() if attr in ("status", "kind", "shift", "category", "method") else v
        return v


def register(app, res: Resource):
    bp = Blueprint("r_" + res.name, __name__, url_prefix="/" + res.name)
    read_roles = res.read + res.write

    def scoped():
        q = res.model.query
        if hasattr(res.model, "org_id"):
            q = q.filter_by(org_id=org_id())
        return q

    @bp.route("/")
    @login_required
    @roles_required(*read_roles)
    def index():
        q = scoped()
        term = request.args.get("q", "").strip()
        if term and res.search:
            like = f"%{term}%"
            q = q.filter(or_(*[getattr(res.model, c).ilike(like) for c in res.search]))
        for fl in res.filters:
            v = request.args.get(fl)
            if v:
                q = q.filter(getattr(res.model, fl) == v)
        q = q.order_by(*(res.order if res.order is not None else [res.model.id.desc()]))
        page = max(1, request.args.get("page", 1, type=int))
        pg = q.paginate(page=page, per_page=25, error_out=False)
        return render_template("crud_list.html", res=res, pg=pg, term=term,
                               can_write=current_user.role in res.write + ("owner", "super_admin"))

    @bp.route("/new", methods=["GET", "POST"])
    @login_required
    @roles_required(*res.write)
    def new():
        return _form(None)

    @bp.route("/<int:rid>/edit", methods=["GET", "POST"])
    @login_required
    @roles_required(*res.write)
    def edit(rid):
        row = scoped().filter_by(id=rid).first() or abort(404)
        return _form(row)

    def _form(row):
        values = {}
        errors = []
        if request.method == "POST":
            data = {}
            for f in res.fields:
                if row is not None and f.readonly_on_edit:
                    continue
                try:
                    data[f.name] = f.parse(request.form.get(f.name))
                except ValueError as e:
                    errors.append(str(e))
            if not errors and res.validate:
                try:
                    res.validate(data, row)
                except ValueError as e:
                    errors.append(str(e))
            values = {k: request.form.get(k, "") for k in request.form}
            if not errors:
                try:
                    obj = row or res.model()
                    if row is None and hasattr(res.model, "org_id"):
                        obj.org_id = org_id()
                    for k, v in data.items():
                        setattr(obj, k, v)
                    db.session.add(obj)
                    db.session.flush()
                    if res.after_save:
                        res.after_save(obj, row is None)
                    db.session.commit()
                except Exception as e:  # unique key etc.
                    db.session.rollback()
                    msg = str(e.orig) if hasattr(e, "orig") else str(e)
                    errors.append("Duplicate entry - that record already exists." if "Duplicate" in msg or "1062" in msg
                                  else "Could not save. Please check the values and try again.")
                else:
                    audit("update" if row else "create", res.name, obj.id)
                    flash("Saved.", "ok")
                    return redirect(url_for(f"r_{res.name}.index"))
        elif row is not None:
            values = {f.name: getattr(row, f.name) for f in res.fields}
        else:
            values = {f.name: f.default for f in res.fields if f.default is not None}
        return render_template("crud_form.html", res=res, row=row, values=values, errors=errors)

    @bp.route("/<int:rid>/delete", methods=["POST"])
    @login_required
    @roles_required(*res.write)
    def delete(rid):
        row = scoped().filter_by(id=rid).first() or abort(404)
        if res.can_delete:
            msg = res.can_delete(row)
            if msg:
                flash(msg, "err")
                return redirect(url_for(f"r_{res.name}.index"))
        try:
            db.session.delete(row)
            db.session.commit()
        except Exception:
            db.session.rollback()
            flash("This record is used elsewhere and cannot be deleted.", "err")
            return redirect(url_for(f"r_{res.name}.index"))
        audit("delete", res.name, rid)
        flash("Deleted.", "ok")
        return redirect(url_for(f"r_{res.name}.index"))

    app.register_blueprint(bp)
    app.config.setdefault("RESOURCES", {})[res.name] = res

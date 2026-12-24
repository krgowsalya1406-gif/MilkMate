import secrets
from datetime import date, timedelta
from decimal import Decimal
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import login_required, current_user
from sqlalchemy import func
from .extensions import db
from .models import *
from .security import roles_required, audit, org_id
from .auth import valid_password, EMAIL_RE

bp = Blueprint("core", __name__)

LINKED = {"farmer": Farmer, "customer": Customer, "employee": Employee, "supplier": Supplier}


def D(x):
    return Decimal(x or 0)


def month_bounds(d=None):
    d = d or date.today()
    start = d.replace(day=1)
    end = (start + timedelta(days=32)).replace(day=1)
    return start, end


def dashboard_numbers(oid):
    """Every figure comes from the database. Profit = collections cost + sales - expenses (estimate)."""
    today = date.today()
    ms, me = month_bounds(today)

    def msum(model, col, *filters):
        return D(db.session.query(func.coalesce(func.sum(col), 0)).filter(model.org_id == oid, *filters).scalar())

    coll = lambda shift=None: D(db.session.query(func.coalesce(func.sum(MilkCollection.quantity), 0)).filter(
        MilkCollection.org_id == oid, MilkCollection.day == today, MilkCollection.rejected.is_(False),
        *([MilkCollection.shift == shift] if shift else [])).scalar())
    n = {}
    n["milk_today"], n["morning"], n["evening"] = coll(), coll("morning"), coll("evening")
    n["farmers"] = Farmer.query.filter_by(org_id=oid, active=True).count()
    n["customers"] = Customer.query.filter_by(org_id=oid, active=True).count()
    n["cattle"] = Animal.query.filter_by(org_id=oid, status="active").count()
    # revenue = delivered milk value + manufactured/marketplace not included (kept simple and stated)
    n["revenue_month"] = D(db.session.query(func.coalesce(func.sum(DeliveryRecord.quantity * DeliveryRecord.rate), 0)).filter(
        DeliveryRecord.org_id == oid, DeliveryRecord.day >= ms, DeliveryRecord.day < me,
        DeliveryRecord.status == "delivered").scalar())
    n["milk_cost_month"] = msum(MilkCollection, MilkCollection.amount, MilkCollection.day >= ms, MilkCollection.day < me)
    n["expenses_month"] = msum(Expense, Expense.amount, Expense.day >= ms, Expense.day < me)
    n["profit_month"] = n["revenue_month"] - n["milk_cost_month"] - n["expenses_month"]
    from .sales import customer_balance
    n["pending_customers"] = sum((max(customer_balance(c), 0) for c in Customer.query.filter_by(org_id=oid)), Decimal(0))
    from .milk import farmer_balance
    n["pending_farmers"] = sum((max(farmer_balance(f), 0) for f in Farmer.query.filter_by(org_id=oid)), Decimal(0))
    n["low_feed"] = FeedItem.query.filter(FeedItem.org_id == oid, FeedItem.stock <= FeedItem.low_limit).all()
    soon = today + timedelta(days=14)
    n["vacc_due"] = Vaccination.query.filter(Vaccination.org_id == oid, Vaccination.given_on.is_(None),
                                             Vaccination.due_date <= soon).order_by(Vaccination.due_date).limit(8).all()
    n["animals"] = {a.id: a.tag for a in Animal.query.filter_by(org_id=oid)}
    return n


@bp.route("/dashboard")
@login_required
def dashboard():
    u = current_user
    if u.role == "super_admin":
        return render_template("dash_admin.html", orgs=Org.query.count(), users=User.query.count(),
                               rows=db.session.query(User.role, func.count(User.id)).group_by(User.role).all())
    if u.role in ("owner", "employee", "centre"):
        return render_template("dash_owner.html", n=dashboard_numbers(u.org_id))
    if u.role == "farmer":
        return redirect(url_for("milk.my_farm"))
    if u.role == "customer":
        return redirect(url_for("sales.my_account"))
    if u.role == "vet":
        due = Vaccination.query.filter(Vaccination.org_id == u.org_id, Vaccination.given_on.is_(None)).order_by(
            Vaccination.due_date).limit(20).all()
        appts = VetAppointment.query.filter_by(org_id=u.org_id, vet_id=u.id, status="booked").order_by(VetAppointment.day).all()
        return render_template("dash_vet.html", due=due, appts=appts,
                               animals={a.id: a.tag for a in Animal.query.filter_by(org_id=u.org_id)})
    return redirect(url_for("market.shop"))


@bp.route("/dashboard/data")
@login_required
@roles_required("owner", "employee", "centre")
def dashboard_data():
    """JSON for Chart.js: last 30 days of collected litres and delivered litres."""
    from flask import jsonify
    since = date.today() - timedelta(days=29)
    col = dict(db.session.query(MilkCollection.day, func.sum(MilkCollection.quantity)).filter(
        MilkCollection.org_id == org_id(), MilkCollection.day >= since, MilkCollection.rejected.is_(False)).group_by(MilkCollection.day).all())
    dl = dict(db.session.query(DeliveryRecord.day, func.sum(DeliveryRecord.quantity)).filter(
        DeliveryRecord.org_id == org_id(), DeliveryRecord.day >= since, DeliveryRecord.status == "delivered").group_by(DeliveryRecord.day).all())
    days = [since + timedelta(days=i) for i in range(30)]
    return jsonify(labels=[d.isoformat() for d in days],
                   collected=[float(col.get(d, 0)) for d in days], delivered=[float(dl.get(d, 0)) for d in days])


@bp.route("/notifications", methods=["GET", "POST"])
@login_required
def notifications():
    if not current_user.org_id:
        return render_template("notifications.html", rows=[])
    q = Notification.query.filter(Notification.org_id == current_user.org_id,
                                  (Notification.user_id.is_(None) & (current_user.role == "owner")) | (Notification.user_id == current_user.id))
    if request.method == "POST":
        for n in q.filter_by(read=False).all():
            n.read = True
        db.session.commit()
        return redirect(url_for("core.notifications"))
    return render_template("notifications.html", rows=q.order_by(Notification.id.desc()).limit(100).all())


def notify(oid, kind, message, key=None, user_id=None):
    """In-app notice; same dedupe key is never inserted twice."""
    if key and Notification.query.filter_by(org_id=oid, dedupe_key=key).first():
        return
    db.session.add(Notification(org_id=oid, user_id=user_id, kind=kind, message=message[:300], dedupe_key=key))
    db.session.commit()


def refresh_alerts(oid):
    """Create alerts for low feed, due vaccinations and expiring products (idempotent per day)."""
    today = date.today()
    for f in FeedItem.query.filter(FeedItem.org_id == oid, FeedItem.stock <= FeedItem.low_limit):
        notify(oid, "low_feed", f"Low feed stock: {f.name} ({f.stock} {f.unit} left)", f"feed:{f.id}:{today}")
    for v in Vaccination.query.filter(Vaccination.org_id == oid, Vaccination.given_on.is_(None),
                                      Vaccination.due_date <= today + timedelta(days=7)):
        a = db.session.get(Animal, v.animal_id)
        notify(oid, "vaccination", f"Vaccination due {v.due_date}: {v.vaccine} for {a.tag if a else '?'}", f"vacc:{v.id}")
    for b in ProductBatch.query.filter(ProductBatch.org_id == oid, ProductBatch.in_stock > 0,
                                       ProductBatch.expiry <= today + timedelta(days=3)):
        notify(oid, "expiry", f"{b.product.title()} batch #{b.id} expires {b.expiry}", f"exp:{b.id}")


@bp.route("/users", methods=["GET", "POST"])
@login_required
@roles_required("owner")
def users():
    oid = org_id()
    if request.method == "POST":
        f = request.form
        action = f.get("action")
        if action == "create":
            role = f.get("role", "")
            name, email, pw = f.get("name", "").strip(), f.get("email", "").strip().lower(), f.get("password", "")
            err = None
            if role not in ("employee", "farmer", "centre", "supplier", "customer", "vet"):
                err = "Choose a valid role."
            elif not name or len(name) > 120:
                err = "Name is required."
            elif not EMAIL_RE.match(email):
                err = "Enter a valid email."
            elif User.query.filter_by(email=email).first():
                err = "That email is already used."
            else:
                err = valid_password(pw)
            if err:
                flash(err, "err")
            else:
                u = User(org_id=oid, email=email, name=name, role=role, phone=f.get("phone", "")[:20])
                u.set_password(pw)
                db.session.add(u)
                db.session.flush()
                link = LINKED.get(role)
                if link:
                    existing = None
                    if f.get("link_id", "").isdigit():
                        existing = link.query.filter_by(id=int(f["link_id"]), org_id=oid, user_id=None).first()
                    if existing:
                        existing.user_id = u.id
                    else:
                        db.session.add(link(org_id=oid, user_id=u.id, name=name, phone=f.get("phone", "")[:20] or None))
                if role == "centre":
                    db.session.add(Centre(org_id=oid, name=name, user_id=u.id))
                db.session.commit()
                audit("create_user", "user", u.id, f"role={role}")
                flash(f"Account created for {name}. Give them the password privately.", "ok")
        elif action in ("disable", "enable", "reset"):
            u = User.query.filter_by(id=f.get("uid", type=int), org_id=oid).first() or abort(404)
            if u.id == current_user.id or u.role == "owner":
                flash("You cannot change an owner account here.", "err")
            elif action == "reset":
                pw = secrets.token_urlsafe(9)
                u.set_password(pw)
                db.session.commit()
                audit("reset_password", "user", u.id)
                flash(f"Temporary password for {u.name}: {pw} (shown once - share privately).", "ok")
            else:
                u.active = action == "enable"
                db.session.commit()
                audit(action + "_user", "user", u.id)
                flash("Updated.", "ok")
        return redirect(url_for("core.users"))
    return render_template("users.html", rows=User.query.filter_by(org_id=oid).order_by(User.role, User.name).all())

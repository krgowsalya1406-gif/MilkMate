import io
from datetime import date, datetime, timedelta
from decimal import Decimal
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, send_file
from flask_login import login_required, current_user
from sqlalchemy import func
from .extensions import db
from .models import *
from .security import roles_required, audit, org_id
from .milk import q2

bp = Blueprint("sales", __name__)


def month_range(month):
    s = datetime.strptime(month + "-01", "%Y-%m-%d").date()
    return s, (s + timedelta(days=32)).replace(day=1)


def _sum(col, *flt):
    return Decimal(db.session.query(func.coalesce(func.sum(col), 0)).filter(*flt).scalar())


def delivered_value(cid, start=None, end=None):
    flt = [DeliveryRecord.customer_id == cid, DeliveryRecord.status == "delivered"]
    if start:
        flt.append(DeliveryRecord.day >= start)
    if end:
        flt.append(DeliveryRecord.day < end)
    return q2(_sum(DeliveryRecord.quantity * DeliveryRecord.rate, *flt))


def paid_total(cid, start=None, end=None):
    flt = [CustomerPayment.customer_id == cid]
    if start:
        flt.append(CustomerPayment.day >= start)
    if end:
        flt.append(CustomerPayment.day < end)
    return _sum(CustomerPayment.amount, *flt)


def customer_balance(c):
    """Opening balance + all delivered milk - all payments. > 0 means the customer owes money."""
    return Decimal(c.opening_balance) + delivered_value(c.id) - paid_total(c.id)


def build_invoice(c, month, org):
    """Pure-ish: computes invoice numbers from deliveries/payments (no discount unless given)."""
    s, e = month_range(month)
    prev = Decimal(c.opening_balance) + delivered_value(c.id, end=s) - paid_total(c.id, end=s)
    sub = delivered_value(c.id, s, e)
    paid = paid_total(c.id, s, e)
    return prev, sub, paid


@bp.route("/deliveries", methods=["GET", "POST"])
@login_required
@roles_required("employee")
def deliveries():
    oid = org_id()
    try:
        day = datetime.strptime(request.args.get("day") or date.today().isoformat(), "%Y-%m-%d").date()
    except ValueError:
        day = date.today()
    shift = request.args.get("shift", "morning")
    shift = shift if shift in ("morning", "evening") else "morning"
    if request.method == "POST":
        if day > date.today():
            flash("You cannot record deliveries for a future date.", "err")
            return redirect(url_for("sales.deliveries", day=day, shift=shift))
        saved = 0
        subs = Subscription.query.filter_by(org_id=oid, active=True).all()
        for s in subs:
            key = f"s{s.id}"
            if key + "_qty" not in request.form:
                continue
            try:
                qty = Decimal(request.form[key + "_qty"] or "0")
                if not (0 <= qty <= 100):
                    raise ValueError
            except Exception:
                flash("Quantities must be numbers between 0 and 100.", "err")
                return redirect(url_for("sales.deliveries", day=day, shift=shift))
            status = "missed" if request.form.get(key + "_missed") else "delivered"
            row = DeliveryRecord.query.filter_by(customer_id=s.customer_id, day=day, shift=shift, milk_type=s.milk_type).first()
            if row is None and qty == 0 and status == "delivered":
                continue
            if row is None:
                row = DeliveryRecord(org_id=oid, customer_id=s.customer_id, day=day, shift=shift, milk_type=s.milk_type, rate=s.rate, quantity=qty)
                db.session.add(row)
            row.quantity, row.status = qty, status  # the rate stays what it was when first recorded
            saved += 1
        db.session.commit()
        audit("deliveries", None, None, f"{day} {shift}: {saved} rows")
        flash(f"Saved {saved} delivery entries.", "ok")
        return redirect(url_for("sales.deliveries", day=day, shift=shift))
    subs = Subscription.query.filter_by(org_id=oid, active=True).all()
    custs = {c.id: c for c in Customer.query.filter_by(org_id=oid, active=True)}
    existing = {(r.customer_id, r.milk_type): r for r in DeliveryRecord.query.filter_by(org_id=oid, day=day, shift=shift)}
    lines = []
    for s in subs:
        c = custs.get(s.customer_id)
        if not c:
            continue
        paused = bool(s.paused_from and s.paused_to and s.paused_from <= day <= s.paused_to)
        default = s.morning_qty if shift == "morning" else s.evening_qty
        if default == 0 and (c.id, s.milk_type) not in existing:
            continue
        ex = existing.get((c.id, s.milk_type))
        lines.append(dict(sub=s, cust=c, paused=paused, qty=ex.quantity if ex else (0 if paused else default),
                          missed=(ex.status == "missed") if ex else paused, saved=bool(ex)))
    lines.sort(key=lambda l: l["cust"].name)
    return render_template("deliveries.html", lines=lines, day=day, shift=shift)


@bp.route("/billing", methods=["GET", "POST"])
@login_required
@roles_required()
def invoices():
    oid = org_id()
    org = db.session.get(Org, oid)
    month = request.values.get("month") or date.today().strftime("%Y-%m")
    try:
        month_range(month)
    except ValueError:
        flash("Month must look like 2026-12.", "err")
        month = date.today().strftime("%Y-%m")
    if request.method == "POST":
        if request.form.get("action") == "tax":
            try:
                t = Decimal(request.form.get("tax", ""))
                if not (0 <= t <= 50):
                    raise ValueError
            except Exception:
                flash("Tax must be between 0 and 50 percent.", "err")
            else:
                org.tax_percent = t
                db.session.commit()
                audit("tax_config", "org", oid, str(t))
                flash("Tax setting saved. It applies to invoices generated from now on.", "ok")
            return redirect(url_for("sales.invoices", month=month))
        if request.form.get("action") == "payment":
            try:
                c = Customer.query.filter_by(id=int(request.form.get("customer_id", "")), org_id=oid).first() or abort(404)
                amt = Decimal(request.form.get("amount", ""))
                method, kind = request.form.get("method"), request.form.get("kind", "payment")
                if not amt.is_finite() or amt <= 0 or amt > 10_000_000 or method not in ("cash", "upi", "bank") or kind not in ("payment", "advance"):
                    raise ValueError
                pdate = datetime.strptime(request.form.get("day") or date.today().isoformat(), "%Y-%m-%d").date()
                if pdate > date.today():
                    raise ValueError
            except ValueError:
                flash("Enter a customer, a positive amount, a method and a date that is not in the future.", "err")
                return redirect(url_for("sales.invoices", month=month))
            db.session.add(CustomerPayment(org_id=oid, customer_id=c.id, day=pdate, amount=q2(amt), method=method, kind=kind,
                                           note=request.form.get("note", "")[:255] or None))
            db.session.commit()
            audit("customer_payment", "customer", c.id, f"{kind} {amt} {method}")
            flash("Payment recorded.", "ok")
            return redirect(url_for("sales.invoices", month=month))
        if request.form.get("action") == "generate":
            try:
                disc_pct = Decimal(request.form.get("discount_pct") or "0")
                if not (0 <= disc_pct <= 100):
                    raise ValueError
            except Exception:
                flash("Discount must be between 0 and 100 percent.", "err")
                return redirect(url_for("sales.invoices", month=month))
            made = 0
            for c in Customer.query.filter_by(org_id=oid):
                if Invoice.query.filter_by(customer_id=c.id, month=month).first():
                    continue  # never rewrite an issued invoice
                prev, sub, _ = build_invoice(c, month, org)
                if sub == 0:
                    continue
                disc = q2(sub * disc_pct / 100)
                tax = q2((sub - disc) * Decimal(org.tax_percent) / 100)
                db.session.add(Invoice(org_id=oid, customer_id=c.id, month=month, subtotal=sub, discount=disc, tax=tax,
                                       total=sub - disc + tax, previous_balance=prev))
                made += 1
            db.session.commit()
            audit("generate_invoices", None, None, f"{month}: {made}")
            flash(f"{made} new invoices created. Existing invoices were left unchanged.", "ok")
            return redirect(url_for("sales.invoices", month=month))
    s, e = month_range(month)
    rows = []
    for c in Customer.query.filter_by(org_id=oid).order_by(Customer.name):
        inv = Invoice.query.filter_by(customer_id=c.id, month=month).first()
        prev, sub, paid = build_invoice(c, month, org)
        rows.append(dict(c=c, inv=inv, prev=prev, sub=sub, paid=paid, bal=customer_balance(c)))
    return render_template("invoices.html", rows=rows, month=month, org=org)


def _invoice_for(inv_id):
    inv = Invoice.query.filter_by(id=inv_id, org_id=current_user.org_id).first() or abort(404)
    c = db.session.get(Customer, inv.customer_id)
    if current_user.role == "customer" and c.user_id != current_user.id:
        abort(403)
    if current_user.role not in ("customer", "owner"):
        abort(403)
    return inv, c


@bp.route("/invoice/<int:iid>")
@login_required
def invoice_view(iid):
    inv, c = _invoice_for(iid)
    s, e = month_range(inv.month)
    pays = CustomerPayment.query.filter(CustomerPayment.customer_id == c.id, CustomerPayment.day >= s, CustomerPayment.day < e).order_by(CustomerPayment.day).all()
    paid = sum((p.amount for p in pays), Decimal(0))
    lines = (db.session.query(DeliveryRecord.milk_type, DeliveryRecord.rate, func.sum(DeliveryRecord.quantity))
             .filter(DeliveryRecord.customer_id == c.id, DeliveryRecord.day >= s, DeliveryRecord.day < e, DeliveryRecord.status == "delivered")
             .group_by(DeliveryRecord.milk_type, DeliveryRecord.rate).all())
    return render_template("invoice.html", inv=inv, c=c, pays=pays, paid=paid, lines=lines,
                           due=inv.previous_balance + inv.total - paid, org=db.session.get(Org, inv.org_id))


@bp.route("/invoice/<int:iid>.pdf")
@login_required
def invoice_pdf(iid):
    from .pdfs import invoice_pdf as make
    inv, c = _invoice_for(iid)
    s, e = month_range(inv.month)
    paid = _sum(CustomerPayment.amount, CustomerPayment.customer_id == c.id, CustomerPayment.day >= s, CustomerPayment.day < e)
    lines = (db.session.query(DeliveryRecord.milk_type, DeliveryRecord.rate, func.sum(DeliveryRecord.quantity))
             .filter(DeliveryRecord.customer_id == c.id, DeliveryRecord.day >= s, DeliveryRecord.day < e, DeliveryRecord.status == "delivered")
             .group_by(DeliveryRecord.milk_type, DeliveryRecord.rate).all())
    data = make(db.session.get(Org, inv.org_id).name, c, inv, lines, paid)
    return send_file(io.BytesIO(data), mimetype="application/pdf", download_name=f"invoice-{inv.month}-{c.id}.pdf")


@bp.route("/my-account")
@login_required
@roles_required("customer")
def my_account():
    c = Customer.query.filter_by(user_id=current_user.id, org_id=current_user.org_id).first()
    if not c:
        return render_template("my_account.html", c=None)
    inv = Invoice.query.filter_by(customer_id=c.id).order_by(Invoice.month.desc()).all()
    pays = CustomerPayment.query.filter_by(customer_id=c.id).order_by(CustomerPayment.id.desc()).limit(20).all()
    dels = DeliveryRecord.query.filter_by(customer_id=c.id).order_by(DeliveryRecord.day.desc(), DeliveryRecord.shift).limit(40).all()
    subs = Subscription.query.filter_by(customer_id=c.id).all()
    return render_template("my_account.html", c=c, inv=inv, pays=pays, dels=dels, subs=subs, bal=customer_balance(c))


@bp.route("/my-account/feedback", methods=["POST"])
@login_required
@roles_required("customer")
def feedback():
    c = Customer.query.filter_by(user_id=current_user.id, org_id=current_user.org_id).first() or abort(404)
    msg = request.form.get("message", "").strip()
    rating = request.form.get("rating", type=int)
    if not msg or len(msg) > 500 or (rating is not None and not 1 <= rating <= 5):
        flash("Write a message (up to 500 characters) and a rating from 1 to 5.", "err")
    else:
        db.session.add(Feedback(org_id=c.org_id, customer_id=c.id, rating=rating, message=msg))
        db.session.commit()
        from .core import notify
        notify(c.org_id, "feedback", f"Feedback from {c.name}: {msg[:120]}")
        flash("Thank you for your feedback.", "ok")
    return redirect(url_for("sales.my_account"))


@bp.route("/my-account/pause", methods=["POST"])
@login_required
@roles_required("customer")
def pause():
    """Customers may set a vacation pause on their own subscription (from tomorrow on)."""
    c = Customer.query.filter_by(user_id=current_user.id, org_id=current_user.org_id).first() or abort(404)
    try:
        a = datetime.strptime(request.form.get("from", ""), "%Y-%m-%d").date()
        b = datetime.strptime(request.form.get("to", ""), "%Y-%m-%d").date()
        if a <= date.today() or b < a or (b - a).days > 90:
            raise ValueError
    except ValueError:
        flash("Pause must start tomorrow or later, end on or after the start and be at most 90 days.", "err")
        return redirect(url_for("sales.my_account"))
    n = Subscription.query.filter_by(customer_id=c.id, active=True).update({"paused_from": a, "paused_to": b})
    db.session.commit()
    from .core import notify
    notify(c.org_id, "subscription", f"{c.name} paused delivery {a} to {b}")
    flash(f"Delivery paused from {a} to {b}." if n else "You have no active subscription.", "ok" if n else "err")
    return redirect(url_for("sales.my_account"))

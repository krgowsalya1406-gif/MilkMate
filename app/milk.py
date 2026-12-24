from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import login_required, current_user
from sqlalchemy import func
from .extensions import db
from .models import *
from .security import roles_required, audit, org_id

bp = Blueprint("milk", __name__)
CENT = Decimal("0.01")


def q2(x):
    return Decimal(x).quantize(CENT, rounding=ROUND_HALF_UP)


def price_milk(rule, qty, fat, snf):
    """Pure pricing. Returns (rate, amount, rejected, reason).
    rate = base + (fat-base_fat)*fat_step + (snf-base_snf)*snf_step, floored at min_rate.
    Rejected (amount 0) when fat or snf is below the configured minimum."""
    qty = Decimal(qty)
    if fat is None or snf is None:
        return q2(rule.base_rate), q2(qty * q2(rule.base_rate)), False, None
    fat, snf = Decimal(fat), Decimal(snf)
    if fat < rule.min_fat:
        return Decimal(0), Decimal(0), True, f"FAT {fat}% is below the minimum {rule.min_fat}%"
    if snf < rule.min_snf:
        return Decimal(0), Decimal(0), True, f"SNF {snf}% is below the minimum {rule.min_snf}%"
    rate = Decimal(rule.base_rate) + (fat - rule.base_fat) * rule.fat_step + (snf - rule.base_snf) * rule.snf_step
    rate = q2(max(rate, Decimal(rule.min_rate)))
    return rate, q2(qty * rate), False, None


def farmer_earned(f, start=None, end=None):
    q = db.session.query(func.coalesce(func.sum(MilkCollection.amount), 0)).filter(MilkCollection.farmer_id == f.id)
    if start:
        q = q.filter(MilkCollection.day >= start)
    if end:
        q = q.filter(MilkCollection.day < end)
    return Decimal(q.scalar())


def farmer_paid(f):
    return Decimal(db.session.query(func.coalesce(func.sum(FarmerPayment.amount), 0)).filter(FarmerPayment.farmer_id == f.id).scalar())


def farmer_balance(f):
    """> 0: dairy owes the farmer.  < 0: farmer holds an advance."""
    return farmer_earned(f) - farmer_paid(f)


@bp.route("/milk/pricing", methods=["GET", "POST"])
@login_required
@roles_required("owner")
def pricing():
    if request.method == "POST":
        f = request.form
        mt = f.get("milk_type")
        try:
            vals = {k: Decimal(f.get(k, "")) for k in ("base_rate", "base_fat", "fat_step", "base_snf", "snf_step", "min_rate", "min_fat", "min_snf")}
        except Exception:
            flash("All fields must be numbers.", "err")
            return redirect(url_for("milk.pricing"))
        if mt not in ("cow", "buffalo") or any(not v.is_finite() or v < 0 for k, v in vals.items() if k not in ("fat_step", "snf_step")) \
                or vals["base_rate"] <= 0 or vals["base_rate"] > 10000 or vals["base_fat"] > 20 or vals["base_snf"] > 20:
            flash("Check the values: rates must be above zero and percentages realistic.", "err")
            return redirect(url_for("milk.pricing"))
        rule = PricingRule.query.filter_by(org_id=org_id(), milk_type=mt).first() or PricingRule(org_id=org_id(), milk_type=mt)
        for k, v in vals.items():
            setattr(rule, k, v)
        db.session.add(rule)
        db.session.commit()
        audit("pricing_rule", "pricing", rule.id, mt)
        flash("Pricing rule saved. It applies to new entries only; past collections keep their frozen rate.", "ok")
        return redirect(url_for("milk.pricing"))
    rules = {r.milk_type: r for r in PricingRule.query.filter_by(org_id=org_id())}
    return render_template("pricing.html", rules=rules)


@bp.route("/milk/collection", methods=["GET", "POST"])
@login_required
@roles_required("centre", "employee")
def collection():
    oid = org_id()
    day = request.args.get("day") or date.today().isoformat()
    try:
        dd = datetime.strptime(day, "%Y-%m-%d").date()
    except ValueError:
        dd = date.today()
    farmers_q = Farmer.query.filter_by(org_id=oid, active=True)
    if current_user.role == "centre":
        c = Centre.query.filter_by(org_id=oid, user_id=current_user.id).first()
        farmers_q = farmers_q.filter_by(centre_id=c.id) if c else farmers_q.filter(Farmer.id == -1)
    farmers = farmers_q.order_by(Farmer.name).all()
    if request.method == "POST":
        f = request.form
        errs = []
        try:
            fid = int(f.get("farmer_id", ""))
            farmer = next((x for x in farmers if x.id == fid), None)
            if not farmer:
                errs.append("Choose a farmer from the list.")
            entry_day = datetime.strptime(f.get("day", ""), "%Y-%m-%d").date()
            if entry_day > date.today():
                errs.append("Date cannot be in the future.")
            shift, mt = f.get("shift"), f.get("milk_type")
            if shift not in ("morning", "evening") or mt not in ("cow", "buffalo"):
                errs.append("Choose shift and milk type.")
            qty = Decimal(f.get("quantity", ""))
            if not (Decimal("0.1") <= qty <= 1000):
                errs.append("Quantity must be between 0.1 and 1000 litres.")
            fat = Decimal(f["fat"]) if f.get("fat") else None
            snf = Decimal(f["snf"]) if f.get("snf") else None
            for nm, v in (("FAT", fat), ("SNF", snf)):
                if v is not None and not (Decimal(0) <= v <= 20):
                    errs.append(f"{nm} must be between 0 and 20.")
        except Exception:
            errs.append("Please fill every field with valid values.")
        rule = None
        if not errs:
            rule = PricingRule.query.filter_by(org_id=oid, milk_type=mt).first()
            if not rule:
                errs.append(f"No pricing rule for {mt} milk yet. Ask the owner to set it under Pricing rules.")
        if errs:
            for e in errs:
                flash(e, "err")
            return redirect(url_for("milk.collection", day=day))
        rate, amount, rejected, reason = price_milk(rule, qty, fat, snf)
        try:
            db.session.add(MilkCollection(org_id=oid, farmer_id=farmer.id, centre_id=farmer.centre_id, day=entry_day, shift=shift,
                                          milk_type=mt, quantity=qty, fat=fat, snf=snf, rate=rate, amount=amount,
                                          rejected=rejected, reject_reason=reason))
            db.session.commit()
        except Exception:
            db.session.rollback()
            flash("That farmer already has this shift and milk type recorded for the day. Delete it first to re-enter.", "err")
            return redirect(url_for("milk.collection", day=day))
        audit("collection", "farmer", farmer.id, f"{qty}L {mt} Rs{amount}")
        flash(f"Rejected: {reason}. Amount Rs 0." if rejected else f"Saved. Rate Rs {rate}/L, amount Rs {amount}.", "err" if rejected else "ok")
        return redirect(url_for("milk.collection", day=day))
    rows_q = MilkCollection.query.filter_by(org_id=oid, day=dd)
    if current_user.role == "centre":
        ids = [x.id for x in farmers]
        rows_q = rows_q.filter(MilkCollection.farmer_id.in_(ids or [-1]))
    rows = rows_q.order_by(MilkCollection.id.desc()).all()
    names = {x.id: x.name for x in Farmer.query.filter_by(org_id=oid)}
    ok = [r for r in rows if not r.rejected]
    totals = {"morning": sum((r.quantity for r in ok if r.shift == "morning"), Decimal(0)),
              "evening": sum((r.quantity for r in ok if r.shift == "evening"), Decimal(0)),
              "amount": sum((r.amount for r in ok), Decimal(0)),
              "rejected": sum(1 for r in rows if r.rejected)}
    return render_template("collection.html", farmers=farmers, rows=rows, names=names, day=dd, totals=totals)


@bp.route("/milk/collection/<int:cid>/delete", methods=["POST"])
@login_required
@roles_required("centre", "employee")
def collection_delete(cid):
    r = MilkCollection.query.filter_by(id=cid, org_id=org_id()).first() or abort(404)
    if current_user.role == "centre":
        c = Centre.query.filter_by(org_id=org_id(), user_id=current_user.id).first()
        if not c or r.centre_id != c.id:
            abort(403)
    if r.day < date.today() - timedelta(days=7) and current_user.role != "owner":
        flash("Entries older than 7 days can only be removed by the owner.", "err")
    else:
        db.session.delete(r)
        db.session.commit()
        audit("delete_collection", "collection", cid)
        flash("Entry removed.", "ok")
    return redirect(url_for("milk.collection", day=r.day.isoformat()))


@bp.route("/milk/payouts", methods=["GET", "POST"])
@login_required
@roles_required("owner")
def payouts():
    oid = org_id()
    if request.method == "POST":
        f = request.form
        try:
            farmer = Farmer.query.filter_by(id=int(f.get("farmer_id", "")), org_id=oid).first() or abort(404)
            amt = Decimal(f.get("amount", ""))
            method, kind = f.get("method"), f.get("kind", "payout")
            if not amt.is_finite() or amt <= 0 or amt > 10_000_000 or method not in ("cash", "upi", "bank") or kind not in ("payout", "advance"):
                raise ValueError
        except ValueError:
            flash("Enter a valid farmer, positive amount and method.", "err")
            return redirect(url_for("milk.payouts"))
        bal = farmer_balance(farmer)
        if kind == "payout" and amt > bal:
            flash(f"Payout Rs {amt} is more than the amount due (Rs {max(bal, 0)}). Record it as an Advance if intended.", "err")
            return redirect(url_for("milk.payouts"))
        db.session.add(FarmerPayment(org_id=oid, farmer_id=farmer.id, amount=q2(amt), method=method, kind=kind, note=f.get("note", "")[:255] or None))
        db.session.commit()
        audit("farmer_payment", "farmer", farmer.id, f"{kind} {amt}")
        flash("Payment recorded.", "ok")
        return redirect(url_for("milk.payouts"))
    rows = [(f, farmer_earned(f), farmer_paid(f)) for f in Farmer.query.filter_by(org_id=oid).order_by(Farmer.name)]
    pays = FarmerPayment.query.filter_by(org_id=oid).order_by(FarmerPayment.id.desc()).limit(30).all()
    names = {f.id: f.name for f, _, _ in rows}
    return render_template("payouts.html", rows=rows, pays=pays, names=names)


@bp.route("/milk/statement/<int:fid>")
@login_required
def statement(fid):
    """Farmer payment statement for a month (?month=YYYY-MM). Owner, or the farmer themself."""
    f = Farmer.query.filter_by(id=fid, org_id=current_user.org_id).first() or abort(404)
    if current_user.role == "farmer" and f.user_id != current_user.id:
        abort(403)
    if current_user.role not in ("farmer", "owner"):
        abort(403)
    month = request.args.get("month") or date.today().strftime("%Y-%m")
    try:
        s = datetime.strptime(month + "-01", "%Y-%m-%d").date()
    except ValueError:
        abort(400, "Month must look like 2026-12.")
    e = (s + timedelta(days=32)).replace(day=1)
    rows = MilkCollection.query.filter(MilkCollection.farmer_id == f.id, MilkCollection.day >= s, MilkCollection.day < e).order_by(
        MilkCollection.day, MilkCollection.shift).all()
    opening = farmer_earned(f, end=s) - Decimal(db.session.query(func.coalesce(func.sum(FarmerPayment.amount), 0)).filter(
        FarmerPayment.farmer_id == f.id, FarmerPayment.day < s).scalar())
    pays = FarmerPayment.query.filter(FarmerPayment.farmer_id == f.id, FarmerPayment.day >= s, FarmerPayment.day < e).order_by(FarmerPayment.day).all()
    earned = sum((r.amount for r in rows), Decimal(0))
    paid = sum((p.amount for p in pays), Decimal(0))
    return render_template("statement.html", f=f, rows=rows, pays=pays, month=month, opening=opening, earned=earned, paid=paid,
                           closing=opening + earned - paid)


@bp.route("/my-farm")
@login_required
@roles_required("farmer")
def my_farm():
    f = Farmer.query.filter_by(user_id=current_user.id, org_id=current_user.org_id).first()
    if not f:
        return render_template("my_farm.html", f=None)
    since = date.today() - timedelta(days=30)
    rows = MilkCollection.query.filter(MilkCollection.farmer_id == f.id, MilkCollection.day >= since).order_by(MilkCollection.day.desc()).all()
    pays = FarmerPayment.query.filter_by(farmer_id=f.id).order_by(FarmerPayment.id.desc()).limit(15).all()
    return render_template("my_farm.html", f=f, rows=rows, pays=pays, bal=farmer_balance(f), earned=farmer_earned(f), paid=farmer_paid(f))

from datetime import date, datetime, timedelta
from decimal import Decimal
from statistics import mean, pstdev
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import login_required
from sqlalchemy import func
from .extensions import db
from .models import *
from .security import roles_required, audit, org_id
from .core import refresh_alerts

bp = Blueprint("farm", __name__)


def _dec(v, lo=Decimal("0.01"), hi=Decimal("100000")):
    d = Decimal(v)
    if not d.is_finite() or d < lo or d > hi:
        raise ValueError
    return d


def anomalies(series, min_points=7, z=2.0):
    """series: list of (day, litres) oldest->newest. Flags days that deviate more than z standard
    deviations from the mean of the PREVIOUS days. Pure function, statistical not AI."""
    out = []
    for i in range(min_points, len(series)):
        prev = [v for _, v in series[:i]]
        m, sd = mean(prev), pstdev(prev)
        if sd == 0:
            continue
        zs = (series[i][1] - m) / sd
        if abs(zs) >= z:
            out.append((series[i][0], series[i][1], round(m, 2), "drop" if zs < 0 else "rise"))
    return out


def forecast_litres(series, weeks=4):
    """Estimate next-7-days litres as the average of the same weekday over the last `weeks` weeks.
    Returns None when there is not enough history. Always an estimate."""
    if len(series) < 14:
        return None
    by_day = {d: v for d, v in series}
    last = series[-1][0]
    out = []
    for i in range(1, 8):
        target = last + timedelta(days=i)
        vals = [by_day[target - timedelta(days=7 * k)] for k in range(1, weeks + 1) if (target - timedelta(days=7 * k)) in by_day]
        out.append((target, round(mean(vals), 2) if vals else None))
    return out


@bp.route("/feeding", methods=["GET", "POST"])
@login_required
@roles_required("employee")
def feed_log():
    oid = org_id()
    if request.method == "POST":
        f = request.form
        act = f.get("action")
        try:
            if act in ("purchase", "use"):
                item = FeedItem.query.filter_by(id=int(f.get("feed_id", "")), org_id=oid).with_for_update().first() or abort(404)
                qty = _dec(f.get("quantity", ""))
                if act == "purchase":
                    amt = _dec(f.get("amount", ""), Decimal(0), Decimal(10**8))
                    db.session.add(FeedPurchase(org_id=oid, feed_id=item.id, quantity=qty, amount=amt))
                    item.stock += qty
                    db.session.add(Expense(org_id=oid, day=date.today(), category="feed", amount=amt, note=f"Feed purchase: {item.name} {qty}{item.unit}")) if amt > 0 else None
                else:
                    if qty > item.stock:
                        flash(f"Only {item.stock} {item.unit} in stock.", "err")
                        return redirect(url_for("farm.feed_log"))
                    aid = f.get("animal_id")
                    animal = Animal.query.filter_by(id=int(aid), org_id=oid).first() if aid else None
                    if aid and not animal:
                        abort(404)
                    db.session.add(FeedLog(org_id=oid, feed_id=item.id, animal_id=animal.id if animal else None, quantity=qty))
                    item.stock -= qty
                db.session.commit()
                refresh_alerts(oid)
                audit(act + "_feed", "feed", item.id, str(qty))
                flash("Saved.", "ok")
            elif act == "production":
                animal = Animal.query.filter_by(id=int(f.get("animal_id", "")), org_id=oid).first() or abort(404)
                qty = _dec(f.get("quantity", ""), Decimal(0), Decimal(100))
                day = datetime.strptime(f.get("day", ""), "%Y-%m-%d").date()
                if day > date.today() or f.get("shift") not in ("morning", "evening"):
                    raise ValueError
                row = ProductionLog.query.filter_by(animal_id=animal.id, day=day, shift=f["shift"]).first()
                if row:
                    row.quantity = qty
                else:
                    db.session.add(ProductionLog(org_id=oid, animal_id=animal.id, day=day, shift=f["shift"], quantity=qty))
                db.session.commit()
                flash("Production saved.", "ok")
        except (ValueError, ArithmeticError):
            db.session.rollback()
            flash("Please enter valid values (quantity above zero, real date).", "err")
        return redirect(url_for("farm.feed_log"))
    feeds = FeedItem.query.filter_by(org_id=oid).order_by(FeedItem.name).all()
    animals = Animal.query.filter_by(org_id=oid, status="active").order_by(Animal.tag).all()
    since = date.today() - timedelta(days=6)
    prod = (db.session.query(Animal.tag, func.sum(ProductionLog.quantity)).join(Animal, Animal.id == ProductionLog.animal_id)
            .filter(ProductionLog.org_id == oid, ProductionLog.day >= since).group_by(Animal.tag).order_by(func.sum(ProductionLog.quantity).desc()).all())
    daily = (db.session.query(ProductionLog.day, func.sum(ProductionLog.quantity)).filter(ProductionLog.org_id == oid)
             .group_by(ProductionLog.day).order_by(ProductionLog.day).all())
    series = [(d, float(v)) for d, v in daily][-60:]
    return render_template("feeding.html", feeds=feeds, animals=animals, prod=prod, series=series[-14:],
                           flags=anomalies(series), forecast=forecast_litres(series), today=date.today())

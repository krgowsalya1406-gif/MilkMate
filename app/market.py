import os
import re
import secrets
from decimal import Decimal
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, current_app, send_from_directory
from flask_login import login_required, current_user
from .extensions import db
from .models import *
from .security import roles_required, audit
from .core import notify

bp = Blueprint("market", __name__)
CATS = ["milk", "curd", "butter", "ghee", "paneer", "cattle_feed", "equipment", "cattle", "vet_service"]
SELLERS = ("owner", "farmer", "supplier", "vet")
STATUS_FLOW = {"placed": ["confirmed", "cancelled"], "confirmed": ["shipped", "cancelled"], "shipped": ["delivered"], "delivered": [], "cancelled": []}
MAGIC = {b"\x89PNG\r\n\x1a\n": "png", b"\xff\xd8\xff": "jpg"}


def save_image(file):
    if not file or not file.filename:
        return None
    head = file.stream.read(12)
    file.stream.seek(0)
    ext = next((e for m, e in MAGIC.items() if head.startswith(m)), None)
    if not ext:
        raise ValueError("Image must be a real PNG or JPG file.")
    data = file.stream.read(1_000_001)
    if len(data) > 1_000_000:
        raise ValueError("Image must be smaller than 1 MB.")
    os.makedirs(current_app.config["UPLOAD_DIR"], exist_ok=True)
    name = f"{secrets.token_hex(12)}.{ext}"
    with open(os.path.join(current_app.config["UPLOAD_DIR"], name), "wb") as fh:
        fh.write(data)
    return name


@bp.route("/uploads/<name>")
def upload(name):
    if not re.fullmatch(r"[0-9a-f]{24}\.(png|jpg)", name):
        abort(404)
    return send_from_directory(os.path.abspath(current_app.config["UPLOAD_DIR"]), name)


@bp.route("/market")
@login_required
def shop():
    if not current_user.org_id:
        abort(403)
    q = Listing.query.filter_by(org_id=current_user.org_id, active=True).filter(Listing.stock > 0)
    cat, term = request.args.get("cat", ""), request.args.get("q", "").strip()
    if cat in CATS:
        q = q.filter_by(category=cat)
    if term:
        q = q.filter(Listing.title.ilike(f"%{term}%"))
    lo, hi = request.args.get("min", type=float), request.args.get("max", type=float)
    if lo is not None:
        q = q.filter(Listing.price >= lo)
    if hi is not None:
        q = q.filter(Listing.price <= hi)
    return render_template("shop.html", items=q.order_by(Listing.id.desc()).limit(100).all(), cats=CATS, cat=cat, term=term)


@bp.route("/market/cart", methods=["GET", "POST"])
@login_required
def cart():
    uid = current_user.id
    if request.method == "POST":
        act = request.form.get("action")
        lst = Listing.query.filter_by(id=request.form.get("listing_id", type=int), org_id=current_user.org_id, active=True).first()
        if act == "add" and lst:
            try:
                qty = Decimal(request.form.get("quantity", "1"))
                if not (0 < qty <= lst.stock):
                    raise ValueError
            except Exception:
                flash(f"Quantity must be above zero and at most {lst.stock if lst else 0} in stock.", "err")
                return redirect(request.referrer or url_for("market.shop"))
            if lst.seller_id == uid:
                flash("You cannot buy your own listing.", "err")
                return redirect(url_for("market.shop"))
            row = CartItem.query.filter_by(user_id=uid, listing_id=lst.id).first()
            if row:
                row.quantity = min(row.quantity + qty, lst.stock)
            else:
                db.session.add(CartItem(user_id=uid, listing_id=lst.id, quantity=qty))
            db.session.commit()
            flash("Added to cart.", "ok")
        elif act == "remove":
            CartItem.query.filter_by(user_id=uid, listing_id=request.form.get("listing_id", type=int)).delete()
            db.session.commit()
        return redirect(url_for("market.cart"))
    items = (db.session.query(CartItem, Listing).join(Listing, Listing.id == CartItem.listing_id)
             .filter(CartItem.user_id == uid, Listing.org_id == current_user.org_id).all())
    total = sum((ci.quantity * l.price for ci, l in items), Decimal(0))
    return render_template("cart.html", items=items, total=total)


@bp.route("/market/checkout", methods=["POST"])
@login_required
def checkout():
    uid = current_user.id
    address = request.form.get("address", "").strip()[:255]
    if not address:
        flash("Enter a delivery address.", "err")
        return redirect(url_for("market.cart"))
    rows = CartItem.query.filter_by(user_id=uid).all()
    if not rows:
        flash("Your cart is empty.", "err")
        return redirect(url_for("market.cart"))
    try:
        order = Order(org_id=current_user.org_id, buyer_id=uid, total=0, address=address)
        db.session.add(order)
        db.session.flush()
        total = Decimal(0)
        sellers = set()
        for ci in rows:
            l = Listing.query.filter_by(id=ci.listing_id, org_id=current_user.org_id).with_for_update().first()
            if not l or not l.active or l.seller_id == uid:
                raise ValueError(f"'{l.title if l else 'An item'}' is no longer available.")
            if ci.quantity > l.stock:
                raise ValueError(f"Only {l.stock} of '{l.title}' left. Update your cart.")
            l.stock -= ci.quantity
            total += ci.quantity * l.price
            sellers.add(l.seller_id)
            db.session.add(OrderItem(order_id=order.id, listing_id=l.id, seller_id=l.seller_id, title=l.title, price=l.price, quantity=ci.quantity))
            db.session.delete(ci)
        order.total = total
        db.session.commit()
    except ValueError as e:
        db.session.rollback()
        flash(str(e), "err")
        return redirect(url_for("market.cart"))
    for sid in sellers:
        notify(current_user.org_id, "order", f"New marketplace order #{order.id}", user_id=sid)
    audit("order", "order", order.id, f"total {total}")
    flash(f"Order #{order.id} placed.", "ok")
    return redirect(url_for("market.my_orders"))


@bp.route("/market/orders")
@login_required
def my_orders():
    orders = Order.query.filter_by(buyer_id=current_user.id).order_by(Order.id.desc()).all()
    items = {}
    for it in OrderItem.query.filter(OrderItem.order_id.in_([o.id for o in orders] or [-1])):
        items.setdefault(it.order_id, []).append(it)
    return render_template("my_orders.html", orders=orders, items=items)


@bp.route("/market/sell", methods=["GET", "POST"])
@login_required
@roles_required(*SELLERS)
def seller():
    uid = current_user.id
    if request.method == "POST":
        f = request.form
        act = f.get("action")
        if act == "create":
            try:
                title, cat = f.get("title", "").strip(), f.get("category")
                price, stock = Decimal(f.get("price", "")), Decimal(f.get("stock", ""))
                if not title or len(title) > 150 or cat not in CATS or not (0 < price <= 10**7) or not (0 <= stock <= 10**6):
                    raise ValueError("Enter a title, category, price above zero and a stock quantity.")
                img = save_image(request.files.get("image"))
            except (ValueError, ArithmeticError) as e:
                flash(str(e) if isinstance(e, ValueError) and e.args else "Enter valid values.", "err")
                return redirect(url_for("market.seller"))
            db.session.add(Listing(org_id=current_user.org_id, seller_id=uid, title=title, category=cat, price=price, stock=stock,
                                   unit=f.get("unit", "unit")[:12], description=f.get("description", "")[:1000] or None, image=img))
            db.session.commit()
            flash("Listing published.", "ok")
        elif act in ("toggle", "delete"):
            l = Listing.query.filter_by(id=f.get("id", type=int), seller_id=uid).first() or abort(404)
            if act == "toggle":
                l.active = not l.active
            elif OrderItem.query.filter_by(listing_id=l.id).first():
                l.active = False
                flash("This listing has orders, so it was hidden instead of deleted.", "ok")
            else:
                CartItem.query.filter_by(listing_id=l.id).delete()
                db.session.delete(l)
            db.session.commit()
        elif act == "status":
            it = OrderItem.query.filter_by(id=f.get("id", type=int), seller_id=uid).first() or abort(404)
            new = f.get("status")
            if new not in STATUS_FLOW.get(it.status, []):
                flash("That status change is not allowed.", "err")
            else:
                if new == "cancelled":
                    l = db.session.get(Listing, it.listing_id)
                    if l:
                        l.stock += it.quantity
                it.status = new
                o = db.session.get(Order, it.order_id)
                sts = {i.status for i in OrderItem.query.filter_by(order_id=o.id)}
                o.status = new if len(sts) == 1 else o.status
                db.session.commit()
                notify(o.org_id, "order", f"Your order #{o.id} item '{it.title}' is now {new}", user_id=o.buyer_id)
                flash("Status updated.", "ok")
        return redirect(url_for("market.seller"))
    mine = Listing.query.filter_by(seller_id=uid).order_by(Listing.id.desc()).all()
    sold = (db.session.query(OrderItem, Order).join(Order, Order.id == OrderItem.order_id).filter(OrderItem.seller_id == uid)
            .order_by(OrderItem.id.desc()).limit(50).all())
    revenue = sum((i.price * i.quantity for i, _ in sold if i.status != "cancelled"), Decimal(0))
    return render_template("seller.html", mine=mine, sold=sold, cats=CATS, flow=STATUS_FLOW, revenue=revenue)

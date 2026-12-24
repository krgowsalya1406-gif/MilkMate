import io
from datetime import date, datetime, timedelta
from decimal import Decimal
from flask import Blueprint, render_template, request, send_file, abort, flash, redirect, url_for
from flask_login import login_required
from openpyxl import Workbook
from sqlalchemy import func
from .extensions import db
from .models import *
from .security import roles_required, audit, org_id
from .pdfs import table_pdf
from .sales import month_range, customer_balance, delivered_value, paid_total
from .milk import farmer_earned, farmer_paid

bp = Blueprint("reports", __name__)


def safe(v):
    """Neutralise spreadsheet formula injection."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


def D(x):
    return Decimal(x or 0)


def finance_figures(oid, month):
    s, e = month_range(month)
    sales = D(db.session.query(func.sum(DeliveryRecord.quantity * DeliveryRecord.rate)).filter(
        DeliveryRecord.org_id == oid, DeliveryRecord.day >= s, DeliveryRecord.day < e, DeliveryRecord.status == "delivered").scalar())
    market = D(db.session.query(func.sum(OrderItem.price * OrderItem.quantity)).join(Order, Order.id == OrderItem.order_id).filter(
        Order.org_id == oid, Order.created_at >= s, Order.created_at < e, OrderItem.status == "delivered",
        OrderItem.seller_id.in_([u.id for u in User.query.filter_by(org_id=oid, role="owner")])).scalar())
    milk_cost = D(db.session.query(func.sum(MilkCollection.amount)).filter(
        MilkCollection.org_id == oid, MilkCollection.day >= s, MilkCollection.day < e).scalar())
    cats = dict(db.session.query(Expense.category, func.sum(Expense.amount)).filter(
        Expense.org_id == oid, Expense.day >= s, Expense.day < e).group_by(Expense.category).all())
    salary = D(db.session.query(func.sum(SalaryPayment.amount)).filter(
        SalaryPayment.org_id == oid, SalaryPayment.month == month).scalar())
    expenses = sum((D(v) for v in cats.values()), Decimal(0))
    income = sales + market
    out = milk_cost + expenses + salary
    return dict(sales=sales, market=market, income=income, milk_cost=milk_cost, cats=cats, salary=salary,
                expenses=expenses, cost=out, profit=income - out)


@bp.route("/finance")
@login_required
@roles_required()
def finance():
    month = request.args.get("month") or date.today().strftime("%Y-%m")
    try:
        month_range(month)
    except ValueError:
        abort(400, "Month must look like 2026-12.")
    return render_template("finance.html", m=finance_figures(org_id(), month), month=month)


def build(kind, oid, month):
    """Returns title, headers, rows for each downloadable report."""
    s, e = month_range(month)
    if kind == "collection":
        names = {f.id: f.name for f in Farmer.query.filter_by(org_id=oid)}
        rs = MilkCollection.query.filter(MilkCollection.org_id == oid, MilkCollection.day >= s, MilkCollection.day < e).order_by(MilkCollection.day).all()
        return "Milk collection", ["Date", "Shift", "Farmer", "Milk", "Litres", "FAT", "SNF", "Rate", "Amount", "Rejected"], \
            [[r.day, r.shift, names.get(r.farmer_id), r.milk_type, r.quantity, r.fat, r.snf, r.rate, r.amount, "Yes" if r.rejected else ""] for r in rs]
    if kind == "production":
        tags = {a.id: a.tag for a in Animal.query.filter_by(org_id=oid)}
        rs = ProductionLog.query.filter(ProductionLog.org_id == oid, ProductionLog.day >= s, ProductionLog.day < e).order_by(ProductionLog.day).all()
        return "Milk production (actual measurements)", ["Date", "Shift", "Animal", "Litres"], [[r.day, r.shift, tags.get(r.animal_id), r.quantity] for r in rs]
    if kind == "farmer_payments":
        rows = [[f.name, farmer_earned(f, s, e), farmer_earned(f, end=e) - farmer_paid(f)] for f in Farmer.query.filter_by(org_id=oid).order_by(Farmer.name)]
        return "Farmer payments", ["Farmer", "Earned this month", "Balance due (all time)"], rows
    if kind == "billing":
        names = {c.id: c.name for c in Customer.query.filter_by(org_id=oid)}
        rs = Invoice.query.filter_by(org_id=oid, month=month).all()
        return "Customer billing", ["Customer", "Milk", "Discount", "Tax", "Total", "Previous balance"], \
            [[names.get(i.customer_id), i.subtotal, i.discount, i.tax, i.total, i.previous_balance] for i in rs]
    if kind == "expenses":
        rs = Expense.query.filter(Expense.org_id == oid, Expense.day >= s, Expense.day < e).order_by(Expense.day).all()
        return "Expenses", ["Date", "Category", "Amount", "Note"], [[r.day, r.category, r.amount, r.note] for r in rs]
    if kind == "profit_loss":
        m = finance_figures(oid, month)
        rows = [["Milk sales (deliveries)", m["sales"]], ["Marketplace sales by owner (delivered)", m["market"]], ["Milk bought from farmers", -m["milk_cost"]]]
        rows += [[f"Expense: {k}", -v] for k, v in m["cats"].items()] + [["Salaries paid", -m["salary"]], ["PROFIT / (LOSS) - estimate", m["profit"]]]
        return "Profit and loss", ["Item", "Rs"], rows
    if kind == "inventory":
        rows = [["Feed", f.name, f.stock, f.unit] for f in FeedItem.query.filter_by(org_id=oid)]
        rows += [["Product", f"{b.product} #{b.id} (exp {b.expiry})", b.in_stock, b.unit] for b in ProductBatch.query.filter(ProductBatch.org_id == oid, ProductBatch.in_stock > 0)]
        return "Inventory", ["Type", "Item", "Stock", "Unit"], rows
    if kind == "animal_health":
        tags = {a.id: a.tag for a in Animal.query.filter_by(org_id=oid)}
        rs = HealthRecord.query.filter(HealthRecord.org_id == oid, HealthRecord.day >= s, HealthRecord.day < e).order_by(HealthRecord.day).all()
        return "Animal health", ["Date", "Animal", "Disease", "Treatment", "Cost"], [[r.day, tags.get(r.animal_id), r.disease, r.treatment, r.cost] for r in rs]
    if kind == "orders":
        rs = Order.query.filter(Order.org_id == oid, Order.created_at >= s, Order.created_at < e).order_by(Order.id).all()
        return "Marketplace orders", ["Order", "Date", "Total", "Status"], [[r.id, r.created_at.date(), r.total, r.status] for r in rs]
    if kind == "attendance":
        names = {x.id: x.name for x in Employee.query.filter_by(org_id=oid)}
        rs = Attendance.query.filter(Attendance.org_id == oid, Attendance.day >= s, Attendance.day < e).order_by(Attendance.day).all()
        return "Employee attendance", ["Date", "Employee", "Status"], [[r.day, names.get(r.employee_id), r.status] for r in rs]
    abort(404)


KINDS = ["collection", "production", "farmer_payments", "billing", "expenses", "profit_loss", "inventory", "animal_health", "orders", "attendance"]


@bp.route("/reports")
@login_required
@roles_required()
def index():
    return render_template("reports.html", kinds=KINDS, month=date.today().strftime("%Y-%m"))


@bp.route("/reports/<kind>.<fmt>")
@login_required
@roles_required()
def download(kind, fmt):
    if kind not in KINDS or fmt not in ("xlsx", "pdf"):
        abort(404)
    month = request.args.get("month") or date.today().strftime("%Y-%m")
    try:
        month_range(month)
    except ValueError:
        abort(400, "Month must look like 2026-12.")
    title, headers, rows = build(kind, org_id(), month)
    audit("export", "report", None, f"{kind}.{fmt} {month}")
    db.session.add(Report(org_id=org_id(), kind=kind, fmt=fmt, params=month))
    db.session.commit()
    if fmt == "pdf":
        data = table_pdf(f"{title} - {month}", headers, rows, "Profit figures are estimates from recorded data." if kind == "profit_loss" else None)
        return send_file(io.BytesIO(data), mimetype="application/pdf", download_name=f"{kind}-{month}.pdf")
    wb = Workbook()
    ws = wb.active
    ws.title = title[:30]
    ws.append(headers)
    for r in rows:
        ws.append([safe(float(v) if isinstance(v, Decimal) else v) for v in r])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return send_file(buf, download_name=f"{kind}-{month}.xlsx", mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

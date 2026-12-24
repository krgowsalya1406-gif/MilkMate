import json
import urllib.request
from datetime import date, datetime, timedelta
from decimal import Decimal
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, current_app
from flask_login import login_required, current_user
from sqlalchemy import func
from .extensions import db
from .models import *
from .security import roles_required, audit, org_id
from .core import notify
from .milk import q2

bp = Blueprint("extras", __name__)


@bp.route("/attendance", methods=["GET", "POST"])
@login_required
@roles_required("employee")
def attendance():
    oid = org_id()
    try:
        day = datetime.strptime(request.args.get("day") or date.today().isoformat(), "%Y-%m-%d").date()
    except ValueError:
        day = date.today()
    owner = current_user.role == "owner"
    emps = Employee.query.filter_by(org_id=oid, active=True).order_by(Employee.name).all()
    if request.method == "POST":
        f = request.form
        act = f.get("action")
        if act == "mark":
            if day > date.today():
                flash("Cannot mark attendance for a future date.", "err")
            else:
                for e in emps:
                    st = f.get(f"e{e.id}")
                    if st in ("present", "absent", "half", "leave"):
                        row = Attendance.query.filter_by(employee_id=e.id, day=day).first() or Attendance(org_id=oid, employee_id=e.id, day=day, status=st)
                        row.status = st
                        db.session.add(row)
                db.session.commit()
                flash("Attendance saved.", "ok")
        elif act == "salary" and owner:
            try:
                e = Employee.query.filter_by(id=int(f.get("employee_id", "")), org_id=oid).first() or abort(404)
                month = f.get("month", "")
                datetime.strptime(month + "-01", "%Y-%m-%d")
                amt = Decimal(f.get("amount", ""))
                if not amt.is_finite() or amt <= 0 or amt > 10**7:
                    raise ValueError
            except ValueError:
                flash("Enter an employee, a month like 2026-12 and a positive amount.", "err")
            else:
                if SalaryPayment.query.filter_by(employee_id=e.id, month=month).first():
                    flash("Salary for that month is already recorded.", "err")
                else:
                    db.session.add(SalaryPayment(org_id=oid, employee_id=e.id, month=month, amount=q2(amt)))
                    db.session.commit()
                    audit("salary", "employee", e.id, f"{month} {amt}")
                    flash("Salary recorded.", "ok")
        elif act == "leave_request":
            try:
                e = Employee.query.filter_by(user_id=current_user.id, org_id=oid).first() or abort(404)
                a = datetime.strptime(f.get("start", ""), "%Y-%m-%d").date()
                b = datetime.strptime(f.get("end", ""), "%Y-%m-%d").date()
                if b < a or (b - a).days > 60:
                    raise ValueError
            except ValueError:
                flash("Enter valid leave dates (end not before start, max 60 days).", "err")
            else:
                db.session.add(Leave(org_id=oid, employee_id=e.id, start_date=a, end_date=b, reason=f.get("reason", "")[:255] or None))
                db.session.commit()
                notify(oid, "leave", f"Leave request from {e.name}: {a} to {b}")
                flash("Leave requested.", "ok")
        elif act in ("approve", "reject") and owner:
            l = Leave.query.filter_by(id=f.get("id", type=int), org_id=oid).first() or abort(404)
            l.status = "approved" if act == "approve" else "rejected"
            db.session.commit()
        elif act == "assign" and owner:
            try:
                e = Employee.query.filter_by(id=int(f.get("employee_id", "")), org_id=oid).first() or abort(404)
                d = datetime.strptime(f.get("day", ""), "%Y-%m-%d").date()
                if f.get("shift") not in ("morning", "evening") or not f.get("task", "").strip():
                    raise ValueError
            except ValueError:
                flash("Choose employee, date, shift and describe the task.", "err")
            else:
                db.session.add(Shift(org_id=oid, employee_id=e.id, day=d, shift=f["shift"], task=f["task"].strip()[:255]))
                db.session.commit()
                flash("Assigned.", "ok")
        elif act == "done":
            s = Shift.query.filter_by(id=f.get("id", type=int), org_id=oid).first() or abort(404)
            mine = Employee.query.filter_by(user_id=current_user.id).first()
            if not owner and (not mine or s.employee_id != mine.id):
                abort(403)
            s.done = True
            db.session.commit()
        return redirect(url_for("extras.attendance", day=day))
    marks = {a.employee_id: a.status for a in Attendance.query.filter_by(org_id=oid, day=day)}
    month = date.today().strftime("%Y-%m")
    ms = day.replace(day=1)
    me = (ms + timedelta(days=32)).replace(day=1)
    present = dict(db.session.query(Attendance.employee_id, func.count()).filter(
        Attendance.org_id == oid, Attendance.day >= ms, Attendance.day < me, Attendance.status.in_(("present", "leave"))).group_by(Attendance.employee_id).all())
    half = dict(db.session.query(Attendance.employee_id, func.count()).filter(
        Attendance.org_id == oid, Attendance.day >= ms, Attendance.day < me, Attendance.status == "half").group_by(Attendance.employee_id).all())
    leaves = Leave.query.filter_by(org_id=oid).order_by(Leave.id.desc()).limit(20).all()
    names = {e.id: e.name for e in Employee.query.filter_by(org_id=oid)}
    shifts = Shift.query.filter(Shift.org_id == oid, Shift.day >= date.today() - timedelta(days=3)).order_by(Shift.day).limit(40).all()
    paid = {p.employee_id for p in SalaryPayment.query.filter_by(org_id=oid, month=ms.strftime("%Y-%m"))}
    return render_template("attendance.html", emps=emps, marks=marks, day=day, present=present, half=half, leaves=leaves,
                           names=names, shifts=shifts, owner=owner, month=ms.strftime("%Y-%m"), paid=paid)


def spoilage_risk(tank, fills, last_temp):
    """Warnings from real recorded data only."""
    out = []
    if last_temp is not None and last_temp.temp_c > tank.max_temp_c:
        out.append(f"Last reading {last_temp.temp_c} C is above the limit {tank.max_temp_c} C.")
    if last_temp is None and fills:
        out.append("Milk is stored but no temperature reading has been recorded.")
    elif last_temp is not None and datetime.utcnow() - last_temp.read_at > timedelta(hours=6) and fills:
        out.append("No temperature reading in the last 6 hours.")
    for fl in fills:
        hrs = (datetime.utcnow() - fl.filled_at).total_seconds() / 3600
        if hrs > 48:
            out.append(f"Batch {fl.batch_code} has been stored {hrs:.0f} hours (over 48).")
    return out


@bp.route("/cold", methods=["GET", "POST"])
@login_required
@roles_required("employee")
def cold():
    oid = org_id()
    if request.method == "POST":
        f = request.form
        act = f.get("action")
        try:
            tank = ColdTank.query.filter_by(id=int(f.get("tank_id", "")), org_id=oid).first() or abort(404)
            if act == "reading":
                t = Decimal(f.get("temp", ""))
                if not (Decimal(-30) <= t <= Decimal(60)):
                    raise ValueError
                db.session.add(TempReading(org_id=oid, tank_id=tank.id, temp_c=t))
                db.session.commit()
                if t > tank.max_temp_c:
                    notify(oid, "temperature", f"{tank.name}: {t} C is above the {tank.max_temp_c} C limit",
                           f"temp:{tank.id}:{datetime.utcnow():%Y%m%d%H}")
                flash("Reading saved.", "ok")
            elif act == "fill":
                l = Decimal(f.get("litres", ""))
                code = f.get("batch_code", "").strip()[:40]
                held = Decimal(db.session.query(func.coalesce(func.sum(TankFill.litres), 0)).filter(TankFill.tank_id == tank.id, TankFill.emptied_at.is_(None)).scalar())
                if not code or l <= 0 or held + l > tank.capacity_l:
                    flash(f"Enter a batch code and litres above zero. Free space: {tank.capacity_l - held} L.", "err")
                else:
                    db.session.add(TankFill(org_id=oid, tank_id=tank.id, batch_code=code, litres=l))
                    db.session.commit()
                    flash("Batch stored.", "ok")
            elif act == "empty":
                fl = TankFill.query.filter_by(id=f.get("fill_id", type=int), org_id=oid, emptied_at=None).first() or abort(404)
                fl.emptied_at = datetime.utcnow()
                db.session.commit()
        except (ValueError, ArithmeticError):
            flash("Please enter valid numbers.", "err")
        return redirect(url_for("extras.cold"))
    tanks = []
    for t in ColdTank.query.filter_by(org_id=oid).order_by(ColdTank.name):
        fills = TankFill.query.filter_by(tank_id=t.id, emptied_at=None).all()
        last = TempReading.query.filter_by(tank_id=t.id).order_by(TempReading.read_at.desc()).first()
        hist = TempReading.query.filter_by(tank_id=t.id).order_by(TempReading.read_at.desc()).limit(8).all()
        tanks.append(dict(t=t, fills=fills, last=last, hist=hist, warn=spoilage_risk(t, fills, last),
                          held=sum((x.litres for x in fills), Decimal(0))))
    return render_template("cold.html", tanks=tanks)


@bp.route("/schemes", methods=["GET", "POST"])
@login_required
@roles_required("farmer")
def schemes():
    if request.method == "POST":
        sch = db.session.get(Scheme, request.form.get("scheme_id", type=int)) or abort(404)
        st = request.form.get("status")
        if st not in ("planning", "applied", "approved", "rejected"):
            abort(400)
        row = SchemeApplication.query.filter_by(scheme_id=sch.id, user_id=current_user.id).first() or SchemeApplication(
            org_id=current_user.org_id, scheme_id=sch.id, user_id=current_user.id)
        row.status, row.reference_no, row.note = st, request.form.get("reference_no", "")[:80] or None, request.form.get("note", "")[:255] or None
        db.session.add(row)
        db.session.commit()
        flash("Tracking updated. This only records your own progress; applications are made on the official site.", "ok")
        return redirect(url_for("extras.schemes"))
    apps = {a.scheme_id: a for a in SchemeApplication.query.filter_by(user_id=current_user.id)}
    return render_template("schemes.html", rows=Scheme.query.order_by(Scheme.name).all(), apps=apps)


SYSTEM = ("You are a dairy farming helper for Indian farmers and dairy owners. Answer clearly in the user's language "
          "(English or Tamil). You are NOT a veterinarian: for sick animals always advise contacting a qualified vet. "
          "Do not invent government scheme details; point to official sources.")

FALLBACK = [
    (("fat", "snf", "quality"), "FAT and SNF show the richness of milk. Buffalo milk usually has higher FAT than cow milk. Low FAT/SNF can come from feed, "
     "water added to milk, or the animal's stage of lactation. Test with a calibrated analyser and record the values in Milk collection."),
    (("feed", "fodder", "nutrition"), "Cattle need green fodder, dry fodder and concentrate in balance, plus clean water at all times. Change feed slowly over several days. "
     "Ask your local veterinary or dairy-extension officer for a ration suited to your animal's weight and milk yield."),
    (("vaccin", "fmd", "disease", "sick", "fever"), "I cannot diagnose animals. For fever, not eating, a sudden drop in milk, swelling or bleeding, please call a qualified veterinarian "
     "now. Keep sick animals separate and record the symptoms in Animal health."),
    (("scheme", "subsid", "loan"), "Open the Govt schemes page for official links. Confirm eligibility and documents on the official site or at your nearest animal husbandry office."),
    (("expense", "cost", "profit"), "Biggest costs are usually feed and labour. Compare feed cost per litre in your Reports, check for animals with low yield, and buy feed in bulk when stock is low."),
]


def assistant_answer(question, history_summary=""):
    c = current_app.config
    if c["AI_API_KEY"] and c["AI_API_URL"] and c["AI_MODEL"]:
        body = json.dumps({"model": c["AI_MODEL"], "max_tokens": 600, "system": SYSTEM + history_summary,
                           "messages": [{"role": "user", "content": question}]}).encode()
        req = urllib.request.Request(c["AI_API_URL"], data=body, headers={
            "content-type": "application/json", "x-api-key": c["AI_API_KEY"], "anthropic-version": "2023-06-01"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                data = json.loads(r.read())
            return "".join(p.get("text", "") for p in data.get("content", [])), "ai"
        except Exception:
            current_app.logger.exception("AI call failed")
    ql = question.lower()
    for keys, text in FALLBACK:
        if any(k in ql for k in keys):
            return text, "fallback"
    return ("The AI service is not available right now, and I have no built-in answer for that. Try asking about feed, FAT/SNF, vaccination, costs or schemes, "
            "or ask a local veterinarian."), "fallback"


@bp.route("/assistant", methods=["GET", "POST"])
@login_required
@roles_required("farmer", "employee", "vet")
def assistant():
    q = a = mode = None
    if request.method == "POST":
        q = request.form.get("question", "").strip()[:800]
        if q:
            a, mode = assistant_answer(q)
            audit("assistant", None, None, mode)
    configured = bool(current_app.config["AI_API_KEY"] and current_app.config["AI_API_URL"])
    return render_template("assistant.html", q=q, a=a, mode=mode, configured=configured)

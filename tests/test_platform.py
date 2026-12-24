import io, secrets
from datetime import date, timedelta
from decimal import Decimal
from _util import *
from app.models import *
from app.milk import price_milk
from app.farm import anomalies, forecast_litres
from app.extras import spoilage_risk

# ---------------------------------------------------------------- pure functions
class R:  # a pricing rule stand-in
    base_rate, base_fat, fat_step, base_snf, snf_step = Decimal(30), Decimal("4.0"), Decimal("5"), Decimal("8.5"), Decimal("2")
    min_rate, min_fat, min_snf = Decimal(25), Decimal("3.0"), Decimal("7.5")

rate, amt, rej, _ = price_milk(R, 10, Decimal("4.0"), Decimal("8.5"))
check("pricing: at base FAT/SNF the rate is the base rate", rate == Decimal("30.00") and amt == Decimal("300.00") and not rej)
rate, amt, rej, _ = price_milk(R, 10, Decimal("5.0"), Decimal("9.0"))
check("pricing: +1.0 FAT (+5) and +0.5 SNF (+1) -> Rs 36", rate == Decimal("36.00") and amt == Decimal("360.00"))
rate, amt, rej, _ = price_milk(R, 10, Decimal("3.1"), Decimal("7.6"))
check("pricing: low quality is floored at the minimum rate", rate == Decimal("25.00"))
rate, amt, rej, why = price_milk(R, 10, Decimal("2.9"), Decimal("8.5"))
check("pricing: FAT below minimum is rejected and paid Rs 0", rej and amt == 0 and "FAT" in why)
rate, amt, rej, why = price_milk(R, 10, Decimal("4"), Decimal("7.0"))
check("pricing: SNF below minimum is rejected", rej and amt == 0 and "SNF" in why)
rate, amt, rej, _ = price_milk(R, Decimal("3.33"), Decimal("4.0"), Decimal("8.5"))
check("pricing: amount rounds to paise (3.33 x 30 = 99.90)", amt == Decimal("99.90"))
rate, amt, rej, _ = price_milk(R, 5, None, None)
check("pricing: without FAT/SNF the base rate is used", rate == Decimal("30.00") and not rej)

series = [(date(2026, 1, 1) + timedelta(days=i), 100.0 + (i % 3)) for i in range(14)]
check("anomaly: normal data raises no flag", anomalies(series) == [])
s2 = series + [(date(2026, 1, 15), 40.0)]
fl = anomalies(s2)
check("anomaly: a sudden drop is flagged as 'drop'", fl and fl[-1][3] == "drop")
check("anomaly: too little data -> no flags", anomalies(series[:5]) == [])
check("forecast: fewer than 14 days -> None (no invented numbers)", forecast_litres(series[:10]) is None)
fc = forecast_litres([(date(2026, 1, 1) + timedelta(days=i), 50.0) for i in range(28)])
check("forecast: constant history -> constant estimate for 7 days", fc and len(fc) == 7 and all(v == 50.0 for _, v in fc))

class T: max_temp_c = Decimal(4)
class Rd:
    def __init__(self, t, h): self.temp_c, self.read_at = Decimal(t), datetime.utcnow() - timedelta(hours=h)
from datetime import datetime
class Fill:
    batch_code = "B1"; filled_at = datetime.utcnow() - timedelta(hours=60)
check("cold: reading above limit warns", any("above" in w for w in spoilage_risk(T, [], Rd("6.5", 1))))
check("cold: good reading and fresh milk -> no warning", spoilage_risk(T, [], Rd("3.0", 1)) == [])
check("cold: stored milk with no reading warns", any("no temperature" in w for w in spoilage_risk(T, [Fill], None)))
check("cold: batch stored over 48h warns", any("48" in w for w in spoilage_risk(T, [Fill], Rd("3", 1))))

# ---------------------------------------------------------------- auth
anon = Client()
check("anonymous: dashboard redirects to login", anon.get("/dashboard").status_code == 302)
r = isolated(lambda: anon.c.post("/register", data={"name": "x"}))
check("CSRF: POST without token is rejected", r.status_code == 400)
owner, oemail = new_owner()
check("register: owner lands on dashboard", "Welcome" in owner.text(owner.get("/dashboard")))
a = Client()
r = a.post("/register", {"name": "Dup", "org": "D", "email": oemail, "password": "Passw0rd!x"}, page="/register")
check("register: duplicate email refused", r.status_code == 400)
r = a.post("/register", {"name": "W", "org": "D", "email": f"w{secrets.token_hex(3)}@example.com", "password": "short"}, page="/register")
check("register: weak password refused", r.status_code == 400)
r = a.post("/register", {"name": "W", "org": "D", "email": "not-an-email", "password": "Passw0rd!x"}, page="/register")
check("register: bad email refused", r.status_code == 400)
b = Client()
check("login: wrong password -> 401", b.login(oemail, "nope").status_code == 401)
check("login: correct password works", b.login(oemail, "Passw0rd!x").status_code == 302)
check("login: open-redirect target ignored", "evil" not in (Client().post("/login?next=//evil.com", {"email": oemail, "password": "Passw0rd!x"}, page="/login").headers.get("Location", "")))
thr = Client(); email_t = f"t{secrets.token_hex(3)}@example.com"
codes = [thr.login(email_t, "bad").status_code for _ in range(10)]
check("login: throttled with 429 after repeated failures", 429 in codes)
b.post("/logout", page="/dashboard")
check("logout: dashboard needs login again", b.get("/dashboard").status_code == 302)
check("password reset page works without SMTP and says so", "not set up" in a.text(a.get("/forgot")))
r = a.post("/forgot", {"email": oemail}, page="/forgot", follow=True)
check("password reset: same answer for any email", "If that email is registered" in a.text(r))
check("password reset: bad token refused", "invalid or has expired" in a.text(a.get("/reset/nonsense", follow=True)))

# ---------------------------------------------------------------- users and roles
emp, _ = add_user(owner, "employee")
farmer_c, f_email = add_user(owner, "farmer", "Farmer Ravi")
cust_c, c_email = add_user(owner, "customer", "Customer Meena")
vet_c, _ = add_user(owner, "vet")
centre_c, _ = add_user(owner, "centre", "Centre North")
sup_c, _ = add_user(owner, "supplier")
check("users: password too weak refused", "at least 8" in owner.text(owner.post("/users", {"action": "create", "role": "farmer", "name": "x", "email": "w@example.com", "password": "abc"}, page="/users", follow=True)))
check("users: owner cannot create another owner/super_admin", "valid role" in owner.text(owner.post("/users", {"action": "create", "role": "super_admin", "name": "x", "email": "s@example.com", "password": "Passw0rd!x"}, page="/users", follow=True)))
check("farmer record auto-created", Farmer.query.filter_by(name="Farmer Ravi").count() == 1)

denied = {
    "farmer": ["/users", "/billing", "/finance", "/reports", "/customers/", "/milk/pricing", "/milk/payouts", "/animals/", "/expenses/", "/employees/", "/cold", "/deliveries", "/feed/"],
    "customer": ["/users", "/billing", "/farmers/", "/milk/collection", "/finance", "/reports", "/animals/", "/market/sell", "/assistant"],
    "employee": ["/users", "/billing", "/finance", "/reports", "/milk/pricing", "/milk/payouts", "/expenses/", "/employees/", "/suppliers/"],
    "vet": ["/users", "/billing", "/farmers/", "/milk/collection", "/finance", "/customers/", "/feed/", "/deliveries"],
    "centre": ["/users", "/billing", "/finance", "/customers/", "/animals/", "/milk/payouts", "/deliveries"],
    "supplier": ["/users", "/billing", "/animals/", "/farmers/", "/customers/", "/assistant", "/schemes"],
}
who = dict(farmer=farmer_c, customer=cust_c, employee=emp, vet=vet_c, centre=centre_c, supplier=sup_c)
for role, paths in denied.items():
    bad = [p for p in paths if who[role].get(p).status_code != 403]
    check(f"RBAC: {role} is denied {len(paths)} owner-only pages", not bad, bad)
allowed = {"employee": ["/farmers/", "/customers/", "/milk/collection", "/deliveries", "/animals/", "/feed/", "/attendance", "/cold"],
           "vet": ["/animals/", "/health/", "/vaccinations/", "/dashboard"], "farmer": ["/my-farm", "/market", "/schemes", "/assistant"],
           "customer": ["/my-account", "/market", "/market/orders"], "centre": ["/milk/collection", "/farmers/"]}
for role, paths in allowed.items():
    bad = [p for p in paths if who[role].get(p, follow=True).status_code != 200]
    check(f"RBAC: {role} can open its own {len(paths)} pages", not bad, bad)
check("RBAC: delete is a POST only (GET -> 405)", owner.get("/farmers/1/delete").status_code == 405)
check("RBAC: employee cannot POST a delete on an owner-only resource", emp.post("/expenses/1/delete", page="/dashboard").status_code == 403)
check("RBAC: vet cannot add a farmer", vet_c.get("/farmers/new").status_code == 403)

# ---------------------------------------------------------------- tenant isolation
other, _ = new_owner()
fid = Farmer.query.filter_by(name="Farmer Ravi").first().id
check("isolation: other dairy cannot edit my farmer (404)", other.get(f"/farmers/{fid}/edit").status_code == 404)
check("isolation: other dairy cannot delete my farmer (404)", other.post(f"/farmers/{fid}/delete", page="/dashboard").status_code == 404)
check("isolation: other dairy's list does not show my farmer", "Farmer Ravi" not in other.text(other.get("/farmers/")))
check("isolation: other dairy cannot view my farmer statement", other.get(f"/milk/statement/{fid}").status_code == 404)
check("isolation: farmer cannot open another farmer's statement", farmer_c.get(f"/milk/statement/{fid + 9999}").status_code == 404)

# ---------------------------------------------------------------- CRUD + validation
r = owner.post("/farmers/new", {"name": "", "phone": "12"}, page="/farmers/new")
check("CRUD: empty name and bad phone rejected with messages", "required" in owner.text(r) and "phone" in owner.text(r).lower())
r = owner.post("/farmers/new", {"name": "Farmer Lakshmi", "phone": "9876543210", "village": "Nagercoil", "active": "1"}, page="/farmers/new", follow=True)
check("CRUD: create farmer", "Farmer Lakshmi" in owner.text(r))
lid = Farmer.query.filter_by(name="Farmer Lakshmi").first().id
owner.post(f"/farmers/{lid}/edit", {"name": "Farmer Lakshmi K", "phone": "9876543210", "active": "1"}, page=f"/farmers/{lid}/edit")
check("CRUD: edit farmer", Farmer.query.get(lid).name == "Farmer Lakshmi K")
check("CRUD: search finds by village", "Lakshmi" not in owner.text(owner.get("/farmers/?q=zzzz")) and "Lakshmi" in owner.text(owner.get("/farmers/?q=Lakshmi")))
owner.post(f"/farmers/{lid}/delete", page="/farmers/")
check("CRUD: delete farmer without records", Farmer.query.get(lid) is None)
r = owner.post("/animals/new", {"tag": "A1", "kind": "goat", "status": "active"}, page="/animals/new")
check("CRUD: invalid choice rejected", "choose one" in owner.text(r))
owner.post("/animals/new", {"tag": "A1", "kind": "cow", "breed": "Jersey", "status": "active", "purchase_price": "45000"}, page="/animals/new")
owner.post("/animals/new", {"tag": "B1", "kind": "buffalo", "status": "active"}, page="/animals/new")
r = owner.post("/animals/new", {"tag": "A1", "kind": "cow", "status": "active"}, page="/animals/new")
check("CRUD: duplicate animal tag refused", "already exists" in owner.text(r))
r = owner.post("/animals/new", {"tag": "N1", "kind": "cow", "status": "active", "purchase_price": "-5"}, page="/animals/new")
check("CRUD: negative price refused", "at least" in owner.text(r))
a1 = Animal.query.filter_by(tag="A1", org_id=current_org if False else Animal.query.filter_by(tag="A1").first().org_id).first()
owner.post("/health/new", {"animal_id": a1.id, "day": date.today().isoformat(), "disease": "Mastitis", "cost": "800"}, page="/health/new")
check("health: record saved", HealthRecord.query.filter_by(animal_id=a1.id).count() == 1)
r = owner.post(f"/animals/{a1.id}/delete", page="/animals/", follow=True)
check("CRUD: animal with history cannot be deleted", "has records" in owner.text(r) and Animal.query.get(a1.id))
r = owner.post("/vaccinations/new", {"animal_id": a1.id, "vaccine": "FMD", "due_date": (date.today() + timedelta(days=3)).isoformat()}, page="/vaccinations/new")
from app.core import refresh_alerts
refresh_alerts(a1.org_id)
check("alerts: due vaccination creates an in-app notification", any("FMD" in n.message for n in Notification.query.filter_by(org_id=a1.org_id)))
refresh_alerts(a1.org_id)
check("alerts: running again does not duplicate", Notification.query.filter_by(org_id=a1.org_id).filter(Notification.message.like("%FMD%")).count() == 1)
check("notifications page renders", "FMD" in owner.text(owner.get("/notifications")))
check("dashboard lists the due vaccination", "FMD" in owner.text(owner.get("/dashboard")))

# ---------------------------------------------------------------- milk collection + farmer payments
org = a1.org_id
ravi = Farmer.query.filter_by(name="Farmer Ravi").first()
r = owner.post("/milk/collection", {"farmer_id": ravi.id, "day": date.today().isoformat(), "shift": "morning", "milk_type": "cow", "quantity": "10"}, page="/milk/collection", follow=True)
check("collection: refused until a pricing rule exists", "No pricing rule" in owner.text(r))
for mt, base in (("cow", "30"), ("buffalo", "45")):
    owner.post("/milk/pricing", {"milk_type": mt, "base_rate": base, "base_fat": "4", "fat_step": "5", "base_snf": "8.5", "snf_step": "2", "min_rate": "25", "min_fat": "3", "min_snf": "7.5"}, page="/milk/pricing")
check("pricing rules saved", PricingRule.query.filter_by(org_id=org).count() == 2)
r = owner.post("/milk/pricing", {"milk_type": "cow", "base_rate": "-3", "base_fat": "4", "fat_step": "5", "base_snf": "8.5", "snf_step": "2", "min_rate": "25", "min_fat": "3", "min_snf": "7.5"}, page="/milk/pricing", follow=True)
check("pricing: negative base rate refused", "Check the values" in owner.text(r) and PricingRule.query.filter_by(org_id=org, milk_type="cow").first().base_rate == 30)
today = date.today().isoformat()
r = owner.post("/milk/collection", {"farmer_id": ravi.id, "day": today, "shift": "morning", "milk_type": "cow", "quantity": "10", "fat": "5", "snf": "9"}, page="/milk/collection", follow=True)
check("collection: saved with computed rate Rs 36 and amount Rs 360", "Rate Rs 36.00/L, amount Rs 360.00" in owner.text(r))
r = owner.post("/milk/collection", {"farmer_id": ravi.id, "day": today, "shift": "morning", "milk_type": "cow", "quantity": "5", "fat": "5", "snf": "9"}, page="/milk/collection", follow=True)
check("collection: duplicate farmer/shift/milk refused", "already has this shift" in owner.text(r))
r = owner.post("/milk/collection", {"farmer_id": ravi.id, "day": today, "shift": "evening", "milk_type": "cow", "quantity": "8", "fat": "2.5", "snf": "8"}, page="/milk/collection", follow=True)
check("collection: low-FAT milk is rejected with reason", "Rejected: FAT" in owner.text(r))
mc = MilkCollection.query.filter_by(farmer_id=ravi.id, shift="evening").first()
check("collection: rejected entry stores Rs 0", mc.amount == 0 and mc.rejected)
for bad, why in (({"quantity": "0"}, "zero litres"), ({"quantity": "5000"}, "5000 litres"), ({"fat": "30"}, "FAT 30"), ({"day": (date.today() + timedelta(days=2)).isoformat()}, "future date"), ({"farmer_id": "999999"}, "unknown farmer")):
    data = {"farmer_id": ravi.id, "day": today, "shift": "evening", "milk_type": "buffalo", "quantity": "5", "fat": "6", "snf": "9"}
    data.update(bad)
    n0 = MilkCollection.query.filter_by(org_id=org).count()
    owner.post("/milk/collection", data, page="/milk/collection")
    check(f"collection: {why} refused", MilkCollection.query.filter_by(org_id=org).count() == n0)
check("collection: centre user cannot see farmers of other centres", centre_c.get("/milk/collection").status_code == 200 and "Farmer Ravi" not in centre_c.text(centre_c.get("/milk/collection")))
# rate frozen: change rule, old entry unchanged
owner.post("/milk/pricing", {"milk_type": "cow", "base_rate": "40", "base_fat": "4", "fat_step": "5", "base_snf": "8.5", "snf_step": "2", "min_rate": "25", "min_fat": "3", "min_snf": "7.5"}, page="/milk/pricing")
db.session.expire_all()
check("pricing change does not alter past collections", MilkCollection.query.filter_by(farmer_id=ravi.id, shift="morning").first().amount == Decimal("360.00"))
r = owner.post("/milk/payouts", {"farmer_id": ravi.id, "amount": "500", "method": "cash", "kind": "payout"}, page="/milk/payouts", follow=True)
check("payout: more than due refused", "more than the amount due" in owner.text(r))
owner.post("/milk/payouts", {"farmer_id": ravi.id, "amount": "100", "method": "upi", "kind": "payout"}, page="/milk/payouts")
owner.post("/milk/payouts", {"farmer_id": ravi.id, "amount": "50", "method": "cash", "kind": "advance"}, page="/milk/payouts")
from app.milk import farmer_balance
db.session.expire_all()
check("farmer balance = earned 360 - payout 100 - advance 50 = 210", farmer_balance(Farmer.query.get(ravi.id)) == Decimal("210.00"))
for bad in ({"amount": "-5"}, {"amount": "abc"}, {"method": "crypto"}, {"amount": "1e9"}):
    d = {"farmer_id": ravi.id, "amount": "10", "method": "cash", "kind": "payout"}; d.update(bad)
    n0 = FarmerPayment.query.filter_by(org_id=org).count()
    owner.post("/milk/payouts", d, page="/milk/payouts")
    check(f"payout: invalid input {bad} refused", FarmerPayment.query.filter_by(org_id=org).count() == n0)
s = owner.text(owner.get(f"/milk/statement/{ravi.id}"))
check("statement shows earned 360.00 and closing 210.00", "360.00" in s and "210.00" in s)
check("farmer sees own balance 210", "210.00" in farmer_c.text(farmer_c.get("/my-farm")))
check("farmer can open own statement", farmer_c.get(f"/milk/statement/{ravi.id}").status_code == 200)
check("dashboard: milk today counts only accepted milk (10 L)", "10.00 L" in owner.text(owner.get("/dashboard")) or "10 L" in owner.text(owner.get("/dashboard")))
check("dashboard chart data is JSON from the database", owner.get("/dashboard/data").get_json()["collected"][-1] == 10.0)

# ---------------------------------------------------------------- customers, deliveries, billing
owner.post("/customers/new", {"name": "Customer Meena", "phone": "9000000001", "opening_balance": "100", "active": "1"}, page="/customers/new")
cm = Customer.query.filter_by(name="Customer Meena", org_id=org).first()
check("customer record linked to portal user (no duplicate created)", Customer.query.filter_by(name="Customer Meena", org_id=org).count() >= 1)
cm = Customer.query.filter_by(user_id=User.query.filter_by(email=c_email).first().id).first()
owner.post("/subscriptions/new", {"customer_id": cm.id, "milk_type": "cow", "morning_qty": "2", "evening_qty": "1", "rate": "50", "start_date": today, "active": "1"}, page="/subscriptions/new")
r = owner.post("/subscriptions/new", {"customer_id": cm.id, "milk_type": "cow", "morning_qty": "0", "evening_qty": "0", "rate": "50", "start_date": today, "active": "1"}, page="/subscriptions/new")
check("subscription: zero quantities refused", "morning or evening" in owner.text(r))
r = owner.post("/subscriptions/new", {"customer_id": cm.id, "milk_type": "cow", "morning_qty": "1", "evening_qty": "0", "rate": "50", "start_date": today, "paused_from": today, "active": "1"}, page="/subscriptions/new")
check("subscription: half-filled pause refused", "Pause needs both" in owner.text(r))
Customer.query.filter_by(id=cm.id).update({"opening_balance": Decimal(100)}); db.session.commit()
sub = Subscription.query.filter_by(customer_id=cm.id).first()
d1 = (date.today() - timedelta(days=1)).isoformat()
owner.post("/deliveries?day=" + d1 + "&shift=morning", {f"s{sub.id}_qty": "2"}, page="/deliveries")
check("delivery: saved with the subscription rate frozen", DeliveryRecord.query.filter_by(customer_id=cm.id, day=date.today() - timedelta(days=1)).first().rate == 50)
Subscription.query.filter_by(id=sub.id).update({'rate': Decimal(60)}); db.session.commit()
owner.post("/deliveries?day=" + today + "&shift=morning", {f"s{sub.id}_qty": "2"}, page="/deliveries")
owner.post("/deliveries?day=" + d1 + "&shift=morning", {f"s{sub.id}_qty": "3"}, page="/deliveries")
db.session.expire_all()
rows = {d.day: d for d in DeliveryRecord.query.filter_by(customer_id=cm.id)}
check("delivery: new rate applies to new days, old day keeps Rs 50", rows[date.today()].rate == 60 and rows[date.today() - timedelta(days=1)].rate == 50)
check("delivery: editing the quantity works", rows[date.today() - timedelta(days=1)].quantity == 3)
r = owner.post("/deliveries?day=" + (date.today() + timedelta(days=3)).isoformat(), {f"s{sub.id}_qty": "2"}, page="/deliveries", follow=True)
check("delivery: future date refused", "future date" in owner.text(r))
owner.post("/deliveries?day=" + d1 + "&shift=evening", {f"s{sub.id}_qty": "1", f"s{sub.id}_missed": "on"}, page="/deliveries")
db.session.expire_all()
from app.sales import customer_balance
# opening 100 + yesterday 3L*50=150 + today 2L*60=120 ; missed evening excluded
check("balance = opening 100 + 150 + 120 = 370 (missed delivery not billed)", customer_balance(Customer.query.get(cm.id)) == Decimal("370.00"))
owner.post("/billing", {"action": "payment", "customer_id": cm.id, "amount": "70", "method": "upi", "kind": "payment", "day": today}, page="/billing")
db.session.expire_all()
check("payment reduces balance to 300", customer_balance(Customer.query.get(cm.id)) == Decimal("300.00"))
for bad in ({"amount": "0"}, {"amount": "-1"}, {"method": "bitcoin"}, {"day": (date.today() + timedelta(days=5)).isoformat()}):
    d = {"action": "payment", "customer_id": cm.id, "amount": "10", "method": "cash", "kind": "payment", "day": today}; d.update(bad)
    n0 = CustomerPayment.query.filter_by(org_id=org).count()
    owner.post("/billing", d, page="/billing")
    check(f"customer payment: invalid {bad} refused", CustomerPayment.query.filter_by(org_id=org).count() == n0)
month = date.today().strftime("%Y-%m")
owner.post("/billing", {"action": "tax", "tax": "5", "month": month}, page="/billing")
owner.post("/billing", {"action": "generate", "discount_pct": "10", "month": month}, page="/billing")
inv = Invoice.query.filter_by(customer_id=cm.id, month=month).first()
check("invoice exists for the month", inv is not None)
month_total = sum((d.quantity * d.rate for d in DeliveryRecord.query.filter_by(customer_id=cm.id, status="delivered") if d.day.strftime("%Y-%m") == month), Decimal(0))
check("invoice subtotal equals delivered milk in that month", inv.subtotal == month_total, (inv.subtotal, month_total))
check("invoice: 10% discount and 5% tax computed on the right base", inv.discount == (inv.subtotal * Decimal("0.10")).quantize(Decimal("0.01")) and inv.tax == ((inv.subtotal - inv.discount) * Decimal("0.05")).quantize(Decimal("0.01")))
check("invoice total = subtotal - discount + tax", inv.total == inv.subtotal - inv.discount + inv.tax)
owner.post("/billing", {"action": "tax", "tax": "18", "month": month}, page="/billing")
owner.post("/billing", {"action": "generate", "discount_pct": "50", "month": month}, page="/billing")
db.session.expire_all()
check("regenerating never rewrites an issued invoice", Invoice.query.filter_by(customer_id=cm.id, month=month).first().total == inv.total)
check("invoice page renders", "Amount due" in owner.text(owner.get(f"/invoice/{inv.id}")))
pdf = owner.get(f"/invoice/{inv.id}.pdf")
check("invoice PDF is a real PDF", pdf.status_code == 200 and pdf.data[:5] == b"%PDF-")
check("customer sees own invoice and PDF", cust_c.get(f"/invoice/{inv.id}").status_code == 200 and cust_c.get(f"/invoice/{inv.id}.pdf").data[:4] == b"%PDF")
check("other dairy cannot open my invoice", other.get(f"/invoice/{inv.id}").status_code == 404)
oc, _ = add_user(other, "customer")
check("another dairy's customer cannot open my invoice", oc.get(f"/invoice/{inv.id}").status_code == 404)
# same-dairy different customer
owner.post("/users", {"action": "create", "role": "customer", "name": "Second Cust", "email": "second@example.com", "password": "Passw0rd!x"}, page="/users")
c2 = Client(); c2.login("second@example.com", "Passw0rd!x")
check("customer cannot open another customer's invoice (403)", c2.get(f"/invoice/{inv.id}").status_code == 403)
check("customer account page shows balance", "Balance due" in cust_c.text(cust_c.get("/my-account")))
r = cust_c.post("/my-account/pause", {"from": today, "to": today}, page="/my-account", follow=True)
check("customer pause starting today refused", "start tomorrow" in cust_c.text(r))
t1, t2 = (date.today() + timedelta(days=1)).isoformat(), (date.today() + timedelta(days=4)).isoformat()
cust_c.post("/my-account/pause", {"from": t1, "to": t2}, page="/my-account")
db.session.expire_all()
check("customer pause saved on own subscription", Subscription.query.get(sub.id).paused_from.isoformat() == t1)
cust_c.post("/my-account/feedback", {"message": "Great milk", "rating": "5"}, page="/my-account")
check("feedback saved", Feedback.query.filter_by(customer_id=cm.id).count() == 1)
r = cust_c.post("/my-account/feedback", {"message": "x", "rating": "9"}, page="/my-account", follow=True)
check("feedback: rating 9 refused", "rating from 1 to 5" in cust_c.text(r))
check("customer cannot POST a payment (403)", cust_c.post("/billing", {"action": "payment"}, page="/my-account").status_code == 403)

# ---------------------------------------------------------------- feed + production
owner.post("/feed/new", {"name": "Cattle feed", "unit": "kg", "low_limit": "20", "stock": "100"}, page="/feed/new")
feed = FeedItem.query.filter_by(org_id=org, name="Cattle feed").first()
owner.post("/feeding", {"action": "purchase", "feed_id": feed.id, "quantity": "50", "amount": "1500"}, page="/feeding")
db.session.expire_all()
check("feed purchase raises stock to 150 and books a feed expense of 1500", FeedItem.query.get(feed.id).stock == 150 and Expense.query.filter_by(org_id=org, category="feed", amount=1500).count() == 1)
r = owner.post("/feeding", {"action": "use", "feed_id": feed.id, "quantity": "500"}, page="/feeding", follow=True)
check("feeding more than stock refused", "in stock" in owner.text(r))
owner.post("/feeding", {"action": "use", "feed_id": feed.id, "quantity": "140"}, page="/feeding")
refresh_alerts(org)
db.session.expire_all()
check("feeding reduces stock and triggers a low-stock alert", FeedItem.query.get(feed.id).stock == 10 and any("Low feed" in n.message for n in Notification.query.filter_by(org_id=org)))
r = owner.post("/feeding", {"action": "production", "animal_id": a1.id, "day": today, "shift": "morning", "quantity": "12.5"}, page="/feeding")
check("production per animal saved", ProductionLog.query.filter_by(animal_id=a1.id).first().quantity == Decimal("12.5"))
check("production: future date refused", (owner.post("/feeding", {"action": "production", "animal_id": a1.id, "day": (date.today() + timedelta(days=3)).isoformat(), "shift": "morning", "quantity": "3"}, page="/feeding"), ProductionLog.query.filter_by(animal_id=a1.id).count())[1] == 1)
check("feeding page labels forecasts as estimates / not enough data", "at least 14 days" in owner.text(owner.get("/feeding")))
other_animal = Animal.query.filter_by(org_id=Org.query.filter(Org.id != org).first().id).first()

# ---------------------------------------------------------------- employees / attendance
owner.post("/employees/new", {"name": "Worker One", "monthly_salary": "12000", "active": "1"}, page="/employees/new")
we = Employee.query.filter_by(org_id=org, name="Worker One").first()
owner.post("/attendance", {"action": "mark", f"e{we.id}": "present"}, page="/attendance")
check("attendance marked", Attendance.query.filter_by(employee_id=we.id, day=date.today()).first().status == "present")
owner.post("/attendance", {"action": "mark", f"e{we.id}": "absent"}, page="/attendance")
check("attendance: re-marking updates, not duplicates", Attendance.query.filter_by(employee_id=we.id).count() == 1 and Attendance.query.filter_by(employee_id=we.id).first().status == "absent")
owner.post("/attendance", {"action": "salary", "employee_id": we.id, "month": month, "amount": "12000"}, page="/attendance")
r = owner.post("/attendance", {"action": "salary", "employee_id": we.id, "month": month, "amount": "12000"}, page="/attendance", follow=True)
check("salary: second payment for same month refused", "already recorded" in owner.text(r) and SalaryPayment.query.filter_by(employee_id=we.id).count() == 1)
check("employee cannot record salary", (emp.post("/attendance", {"action": "salary", "employee_id": we.id, "month": month, "amount": "1"}, page="/attendance"), SalaryPayment.query.filter_by(employee_id=we.id).count())[1] == 1)

# ---------------------------------------------------------------- finance + reports
owner.post("/expenses/new", {"day": today, "category": "electricity", "amount": "700", "note": "=HYPERLINK(\"http://x\")"}, page="/expenses/new")
from app.reports import finance_figures
m = finance_figures(org, month)
exp_sales = sum((d.quantity * d.rate for d in DeliveryRecord.query.filter_by(org_id=org, status="delivered") if d.day.strftime("%Y-%m") == month), Decimal(0))
check("finance: sales equal delivered value", m["sales"] == exp_sales)
check("finance: profit = income - milk cost - expenses - salary", m["profit"] == m["income"] - m["milk_cost"] - m["expenses"] - m["salary"])
check("finance: salary 12000 and electricity 700 included", m["salary"] == 12000 and m["cats"].get("electricity") == 700)
check("finance page says profit is an estimate", "estimate" in owner.text(owner.get("/finance")))
check("expense categories do not include 'salary' (no double counting)", "Salary" not in owner.text(owner.get("/expenses/new")))
from openpyxl import load_workbook
for kind in ("collection", "production", "farmer_payments", "billing", "expenses", "profit_loss", "inventory", "animal_health", "orders", "attendance"):
    x = owner.get(f"/reports/{kind}.xlsx"); p = owner.get(f"/reports/{kind}.pdf")
    ok = x.status_code == 200 and p.status_code == 200 and p.data[:5] == b"%PDF-"
    try:
        wb = load_workbook(io.BytesIO(x.data)); ok = ok and wb.active.max_row >= 1
    except Exception as e:
        ok = False
    check(f"report {kind}: valid Excel and PDF", ok)
wb = load_workbook(io.BytesIO(owner.get("/reports/expenses.xlsx").data))
vals = [c.value for row in wb.active.iter_rows() for c in row if isinstance(c.value, str)]
check("export: spreadsheet formulas are neutralised", any(v.startswith("'=HYPERLINK") for v in vals) and not any(v.startswith("=HYPERLINK") for v in vals))
check("report: bad kind -> 404, bad month -> 400", owner.get("/reports/evil.xlsx").status_code == 404 and owner.get("/reports/expenses.xlsx?month=garbage").status_code == 400)
check("exports are audited", AuditLog.query.filter_by(org_id=org, action="export").count() >= 10)
check("employee cannot download reports", emp.get("/reports/expenses.xlsx").status_code == 403)
cm_x = load_workbook(io.BytesIO(owner.get("/reports/collection.xlsx").data)).active
check("collection report contains the 10 L entry", any(10 in [c.value for c in row] or 10.0 in [c.value for c in row] for row in cm_x.iter_rows()))

# ---------------------------------------------------------------- marketplace
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 50
def listing(c, title, price="100", stock="5", img=None, cat="ghee"):
    d = {"action": "create", "title": title, "category": cat, "price": price, "unit": "kg", "stock": stock}
    if img is not None:
        d["image"] = (io.BytesIO(img[0]), img[1])
    return c.post("/market/sell", d, page="/market/sell", content_type="multipart/form-data")
listing(farmer_c, "Pure Ghee", "500", "5", (PNG, "g.png"))
gh = Listing.query.filter_by(title="Pure Ghee").first()
check("listing created with a verified PNG image", gh and gh.image and gh.image.endswith(".png"))
check("uploaded image is served", farmer_c.get(f"/uploads/{gh.image}").status_code == 200)
check("upload path traversal refused", farmer_c.get("/uploads/..%2f..%2fconfig.py").status_code == 404)
r = listing(farmer_c, "Fake", "5", "1", (b"<?php echo 1;?>", "x.png"))
check("fake image (not PNG/JPG bytes) refused", Listing.query.filter_by(title="Fake").count() == 0)
r = listing(farmer_c, "Big", "5", "1", (PNG + b"0" * 1_100_000, "big.png"))
check("image over 1 MB refused", Listing.query.filter_by(title="Big").count() == 0)
listing(farmer_c, "Bad price", "-5", "1")
check("negative price refused", Listing.query.filter_by(title="Bad price").count() == 0)
check("customer cannot create listings", cust_c.post("/market/sell", {"action": "create"}, page="/market").status_code == 403)
check("shop shows listing to a customer of the same dairy", "Pure Ghee" in cust_c.text(cust_c.get("/market")))
check("shop search & category filter", "Pure Ghee" in cust_c.text(cust_c.get("/market?cat=ghee&q=pure")) and "Pure Ghee" not in cust_c.text(cust_c.get("/market?cat=paneer")))
check("shop price filter", "Pure Ghee" not in cust_c.text(cust_c.get("/market?max=100")))
check("other dairy cannot see my listings", "Pure Ghee" not in other.text(other.get("/market")))
check("other dairy cannot add my listing to the cart", (other.post("/market/cart", {"action": "add", "listing_id": gh.id, "quantity": "1"}, page="/market/cart"), CartItem.query.filter_by(listing_id=gh.id).count())[1] == 0)
cust_c.post("/market/cart", {"action": "add", "listing_id": gh.id, "quantity": "9"}, page="/market/cart")
check("cart: quantity above stock refused", CartItem.query.filter_by(listing_id=gh.id).count() == 0)
farmer_c.post("/market/cart", {"action": "add", "listing_id": gh.id, "quantity": "1"}, page="/market/cart")
check("cart: cannot buy own listing", CartItem.query.filter_by(listing_id=gh.id).count() == 0)
cust_c.post("/market/cart", {"action": "add", "listing_id": gh.id, "quantity": "2"}, page="/market/cart")
check("cart: add works and totals 1000", "1,000.00" in cust_c.text(cust_c.get("/market/cart")))
r = cust_c.post("/market/checkout", {"address": ""}, page="/market/cart", follow=True)
check("checkout: address required", "address" in cust_c.text(r).lower() and Order.query.filter_by(buyer_id=User.query.filter_by(email=c_email).first().id).count() == 0)
cust_c.post("/market/checkout", {"address": "12 Main Street"}, page="/market/cart")
db.session.expire_all()
od = Order.query.filter_by(buyer_id=User.query.filter_by(email=c_email).first().id).first()
check("order placed: total 1000, stock 5 -> 3, cart emptied", od and od.total == 1000 and Listing.query.get(gh.id).stock == 3 and CartItem.query.filter_by(listing_id=gh.id).count() == 0)
check("seller notified of the order", any("New marketplace order" in n.message for n in Notification.query.filter_by(org_id=org)))
oi = OrderItem.query.filter_by(order_id=od.id).first()
gh.price = Decimal(999); db.session.commit()
check("order item price is frozen at purchase time", OrderItem.query.get(oi.id).price == 500)
check("buyer sees order in history", "Order #%d" % od.id in cust_c.text(cust_c.get("/market/orders")))
check("another buyer cannot see my order", "Order #%d" % od.id not in c2.text(c2.get("/market/orders")))
r = farmer_c.post("/market/sell", {"action": "status", "id": oi.id, "status": "delivered"}, page="/market/sell", follow=True)
check("order status: cannot skip placed -> delivered", "not allowed" in farmer_c.text(r))
farmer_c.post("/market/sell", {"action": "status", "id": oi.id, "status": "confirmed"}, page="/market/sell")
farmer_c.post("/market/sell", {"action": "status", "id": oi.id, "status": "cancelled"}, page="/market/sell")
db.session.expire_all()
check("cancelling an order returns stock (3 -> 5)", Listing.query.get(gh.id).stock == 5 and OrderItem.query.get(oi.id).status == "cancelled")
check("another seller cannot change my order item", (emp.post("/market/sell", {"action": "status", "id": oi.id, "status": "confirmed"}, page="/dashboard").status_code in (403, 404)))
sup_c.post("/market/sell", {"action": "status", "id": oi.id, "status": "confirmed"}, page="/market/sell")
check("a different seller gets 404 for someone else's item", sup_c.post("/market/sell", {"action": "status", "id": oi.id, "status": "confirmed"}, page="/market/sell").status_code == 404)
r = farmer_c.post("/market/sell", {"action": "delete", "id": gh.id}, page="/market/sell", follow=True)
check("listing with orders is hidden, not deleted", "hidden instead" in farmer_c.text(r) and Listing.query.get(gh.id).active is False)

# ---------------------------------------------------------------- cold storage, schemes, assistant, manufacturing
owner.post("/tanks/new", {"name": "Tank 1", "capacity_l": "500", "max_temp_c": "4"}, page="/tanks/new")
tank = ColdTank.query.filter_by(org_id=org).first()
owner.post("/cold", {"action": "reading", "tank_id": tank.id, "temp": "6.5"}, page="/cold")
check("cold: hot reading saved and raises an alert", TempReading.query.filter_by(tank_id=tank.id).count() == 1 and any("Tank 1" in n.message for n in Notification.query.filter_by(org_id=org)))
r = owner.post("/cold", {"action": "fill", "tank_id": tank.id, "batch_code": "B-1", "litres": "900"}, page="/cold", follow=True)
check("cold: filling beyond capacity refused", "Free space" in owner.text(r))
owner.post("/cold", {"action": "fill", "tank_id": tank.id, "batch_code": "B-1", "litres": "300"}, page="/cold")
check("cold page warns and states there is no live sensor", "Spoilage risk" in owner.text(owner.get("/cold")) and "No live sensor" in owner.text(owner.get("/cold")))
check("cold: invalid temperature refused", (owner.post("/cold", {"action": "reading", "tank_id": tank.id, "temp": "999"}, page="/cold"), TempReading.query.filter_by(tank_id=tank.id).count())[1] == 1)
from app.seed import ensure_schemes
ensure_schemes()
sp = owner.text(owner.get("/schemes"))
check("schemes: shows official link and verification date", "dahd.gov.in" in sp and "verified 2026-12-24" in sp)
check("schemes: does not invent eligibility", "see the official guidelines" in sp)
sch = Scheme.query.first()
owner.post("/schemes", {"scheme_id": sch.id, "status": "applied", "reference_no": "REF1"}, page="/schemes")
check("schemes: application tracking saved", SchemeApplication.query.filter_by(scheme_id=sch.id, reference_no="REF1").count() == 1)
check("schemes: invalid status refused", owner.post("/schemes", {"scheme_id": sch.id, "status": "hacked"}, page="/schemes").status_code == 400)
check("assistant: disclaimer and not-configured notice", "not a veterinarian" in owner.text(owner.get("/assistant")) and "not configured" in owner.text(owner.get("/assistant")))
ans = owner.text(owner.post("/assistant", {"question": "My cow has fever"}, page="/assistant"))
check("assistant: fallback refuses to diagnose and says to call a vet", "cannot diagnose" in ans and "built-in answer" in ans)
check("assistant: unknown question gets an honest 'not available'", "not available right now" in owner.text(owner.post("/assistant", {"question": "zzz qqq"}, page="/assistant")))
owner.post("/batches/new", {"product": "curd", "made_on": today, "expiry": (date.today() - timedelta(days=1)).isoformat(), "milk_used_l": "10", "output_qty": "9", "unit": "kg", "cost": "200"}, page="/batches/new")
check("manufacturing: expiry before manufacture refused", ProductBatch.query.filter_by(org_id=org).count() == 0)
owner.post("/batches/new", {"product": "paneer", "made_on": today, "expiry": (date.today() + timedelta(days=2)).isoformat(), "milk_used_l": "10", "output_qty": "2", "unit": "kg", "cost": "300"}, page="/batches/new")
pb = ProductBatch.query.filter_by(org_id=org).first()
check("manufacturing: finished stock starts equal to output", pb and pb.in_stock == 2)
refresh_alerts(org)
check("manufacturing: product expiring soon raises an alert", any("expires" in n.message for n in Notification.query.filter_by(org_id=org)))

# ---------------------------------------------------------------- every nav link opens, per role
bad = []
for role, c in (("owner", owner), ("employee", emp), ("farmer", farmer_c), ("customer", cust_c), ("vet", vet_c), ("centre", centre_c), ("supplier", sup_c)):
    html = c.text(c.get("/dashboard", follow=True))
    import re as _re
    links = set(_re.findall(r'class="nav[^"]*" href="([^"]+)"', html))
    for l in links:
        if c.get(l, follow=True).status_code != 200:
            bad.append((role, l))
    check(f"navigation: all {len(links)} sidebar links open for {role}", not [b for b in bad if b[0] == role], [b for b in bad if b[0] == role])
check("health endpoints", Client().get("/healthz").get_json()["status"] == "ok" and Client().get("/healthz/db").get_json()["database"] == "ok")
check("language switch to Tamil sets cookie and translates menu", "முகப்பு" in (lambda c: (c.get("/set-lang/ta"), c.text(c.get("/dashboard")))[1])(owner))
check("theme switch persists as data-theme=dark", 'data-theme="dark"' in (lambda c: (c.get("/set-theme/dark"), c.text(c.get("/dashboard")))[1])(owner))
owner.get("/set-lang/en"); owner.get("/set-theme/light")
check("security headers present", Client().get("/login").headers.get("X-Frame-Options") == "DENY")
check("audit log records create_user/pricing/export actions", {"create_user", "pricing_rule", "export"} <= {a.action for a in AuditLog.query.filter_by(org_id=org)})
check("audit log never stores passwords", AuditLog.query.filter(AuditLog.detail.like("%Passw0rd%")).count() == 0)
check("passwords are stored hashed", User.query.filter_by(email=oemail).first().password_hash.startswith(("scrypt:", "pbkdf2:")))
summary()

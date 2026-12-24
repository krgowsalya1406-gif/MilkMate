"""All tables. Every business table carries org_id so one dairy never sees another's data."""
from datetime import datetime, date
from decimal import Decimal
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from .extensions import db

ROLES = ["super_admin", "owner", "farmer", "centre", "employee", "supplier", "customer", "vet"]
MONEY = db.Numeric(12, 2)
QTY = db.Numeric(10, 2)
PCT = db.Numeric(5, 2)


def _now():
    return datetime.utcnow()


class Org(db.Model):
    __tablename__ = "orgs"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    created_at = db.Column(db.DateTime, default=_now)
    tax_percent = db.Column(PCT, nullable=False, default=0)


class User(UserMixin, db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    org_id = db.Column(db.Integer, db.ForeignKey("orgs.id"), index=True)  # NULL only for super_admin
    email = db.Column(db.String(190), nullable=False, unique=True)
    name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(20))
    role = db.Column(db.String(20), nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    active = db.Column(db.Boolean, nullable=False, default=True)
    language = db.Column(db.String(5), default="en")
    created_at = db.Column(db.DateTime, default=_now)
    org = db.relationship("Org")

    def set_password(self, pw):
        self.password_hash = generate_password_hash(pw)

    def check_password(self, pw):
        return check_password_hash(self.password_hash, pw)

    @property
    def is_active(self):
        return bool(self.active)


class PasswordReset(db.Model):
    __tablename__ = "password_resets"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    token_hash = db.Column(db.String(64), nullable=False, unique=True)
    expires_at = db.Column(db.DateTime, nullable=False)
    used = db.Column(db.Boolean, nullable=False, default=False)


class LoginAttempt(db.Model):
    __tablename__ = "login_attempts"
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(200), nullable=False, index=True)
    at = db.Column(db.DateTime, default=_now, index=True)


class AuditLog(db.Model):
    __tablename__ = "audit_logs"
    id = db.Column(db.Integer, primary_key=True)
    org_id = db.Column(db.Integer, index=True)
    user_id = db.Column(db.Integer)
    action = db.Column(db.String(60), nullable=False)
    entity = db.Column(db.String(60))
    entity_id = db.Column(db.Integer)
    detail = db.Column(db.String(500))
    at = db.Column(db.DateTime, default=_now, index=True)


class Notification(db.Model):
    __tablename__ = "notifications"
    id = db.Column(db.Integer, primary_key=True)
    org_id = db.Column(db.Integer, index=True, nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True)  # NULL = all owners
    kind = db.Column(db.String(40), nullable=False)
    message = db.Column(db.String(300), nullable=False)
    dedupe_key = db.Column(db.String(120))
    read = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, default=_now)
    __table_args__ = (db.UniqueConstraint("org_id", "dedupe_key", name="uq_notif_dedupe"),)


class OrgScoped:
    """Mixin: org_id column + created_at."""
    org_id = db.Column(db.Integer, db.ForeignKey("orgs.id"), nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=_now)


# ---------------------------------------------------------------- people
class Centre(OrgScoped, db.Model):
    __tablename__ = "centres"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    address = db.Column(db.String(255))
    latitude = db.Column(db.Numeric(9, 6))
    longitude = db.Column(db.Numeric(9, 6))
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"))


class Farmer(OrgScoped, db.Model):
    __tablename__ = "farmers"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True)
    centre_id = db.Column(db.Integer, db.ForeignKey("centres.id"))
    name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(20))
    village = db.Column(db.String(120))
    upi_id = db.Column(db.String(80))
    active = db.Column(db.Boolean, nullable=False, default=True)


class Customer(OrgScoped, db.Model):
    __tablename__ = "customers"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True)
    name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(20))
    address = db.Column(db.String(255))
    active = db.Column(db.Boolean, nullable=False, default=True)
    opening_balance = db.Column(MONEY, nullable=False, default=0)


class Employee(OrgScoped, db.Model):
    __tablename__ = "employees"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True)
    name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(20))
    designation = db.Column(db.String(80))
    monthly_salary = db.Column(MONEY, nullable=False, default=0)
    active = db.Column(db.Boolean, nullable=False, default=True)


class Attendance(OrgScoped, db.Model):
    __tablename__ = "attendance"
    id = db.Column(db.Integer, primary_key=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("employees.id"), nullable=False, index=True)
    day = db.Column(db.Date, nullable=False)
    status = db.Column(db.String(12), nullable=False)  # present / absent / half / leave
    __table_args__ = (db.UniqueConstraint("employee_id", "day", name="uq_att"),)


class Leave(OrgScoped, db.Model):
    __tablename__ = "leaves"
    id = db.Column(db.Integer, primary_key=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("employees.id"), nullable=False, index=True)
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date, nullable=False)
    reason = db.Column(db.String(255))
    status = db.Column(db.String(12), nullable=False, default="pending")


class Shift(OrgScoped, db.Model):
    __tablename__ = "shifts"
    id = db.Column(db.Integer, primary_key=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("employees.id"), nullable=False, index=True)
    day = db.Column(db.Date, nullable=False)
    shift = db.Column(db.String(12), nullable=False)  # morning / evening
    task = db.Column(db.String(255))
    done = db.Column(db.Boolean, nullable=False, default=False)


class SalaryPayment(OrgScoped, db.Model):
    __tablename__ = "salary_payments"
    id = db.Column(db.Integer, primary_key=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("employees.id"), nullable=False, index=True)
    month = db.Column(db.String(7), nullable=False)  # YYYY-MM
    amount = db.Column(MONEY, nullable=False)
    paid_on = db.Column(db.Date, nullable=False, default=date.today)


class Supplier(OrgScoped, db.Model):
    __tablename__ = "suppliers"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True)
    name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(20))
    supplies = db.Column(db.String(120))
    active = db.Column(db.Boolean, nullable=False, default=True)


class SupplierPurchase(OrgScoped, db.Model):
    __tablename__ = "supplier_purchases"
    id = db.Column(db.Integer, primary_key=True)
    supplier_id = db.Column(db.Integer, db.ForeignKey("suppliers.id"), nullable=False, index=True)
    day = db.Column(db.Date, nullable=False, default=date.today)
    item = db.Column(db.String(120), nullable=False)
    quantity = db.Column(QTY, nullable=False)
    amount = db.Column(MONEY, nullable=False)
    paid = db.Column(MONEY, nullable=False, default=0)
    on_time = db.Column(db.Boolean, nullable=False, default=True)


# ---------------------------------------------------------------- cattle
class Animal(OrgScoped, db.Model):
    __tablename__ = "animals"
    id = db.Column(db.Integer, primary_key=True)
    tag = db.Column(db.String(40), nullable=False)
    kind = db.Column(db.String(10), nullable=False)  # cow / buffalo
    breed = db.Column(db.String(80))
    birth_date = db.Column(db.Date)
    purchase_price = db.Column(MONEY)
    purchase_date = db.Column(db.Date)
    status = db.Column(db.String(12), nullable=False, default="active")  # active / sold / transferred / dead
    pregnant = db.Column(db.Boolean, nullable=False, default=False)
    expected_calving = db.Column(db.Date)
    notes = db.Column(db.String(255))
    __table_args__ = (db.UniqueConstraint("org_id", "tag", name="uq_animal_tag"),)


class Calving(OrgScoped, db.Model):
    __tablename__ = "calvings"
    id = db.Column(db.Integer, primary_key=True)
    animal_id = db.Column(db.Integer, db.ForeignKey("animals.id"), nullable=False, index=True)
    day = db.Column(db.Date, nullable=False)
    calf_sex = db.Column(db.String(10))
    notes = db.Column(db.String(255))


class AnimalMovement(OrgScoped, db.Model):
    __tablename__ = "animal_movements"
    id = db.Column(db.Integer, primary_key=True)
    animal_id = db.Column(db.Integer, db.ForeignKey("animals.id"), nullable=False, index=True)
    day = db.Column(db.Date, nullable=False)
    kind = db.Column(db.String(12), nullable=False)  # sale / transfer
    counterparty = db.Column(db.String(120))
    amount = db.Column(MONEY)


class HealthRecord(OrgScoped, db.Model):
    __tablename__ = "health_records"
    id = db.Column(db.Integer, primary_key=True)
    animal_id = db.Column(db.Integer, db.ForeignKey("animals.id"), nullable=False, index=True)
    day = db.Column(db.Date, nullable=False)
    symptoms = db.Column(db.String(255))
    disease = db.Column(db.String(120))
    treatment = db.Column(db.String(255))
    medicine = db.Column(db.String(255))
    cost = db.Column(MONEY, nullable=False, default=0)
    vet_name = db.Column(db.String(120))


class Vaccination(OrgScoped, db.Model):
    __tablename__ = "vaccinations"
    id = db.Column(db.Integer, primary_key=True)
    animal_id = db.Column(db.Integer, db.ForeignKey("animals.id"), nullable=False, index=True)
    vaccine = db.Column(db.String(120), nullable=False)
    due_date = db.Column(db.Date, nullable=False, index=True)
    given_on = db.Column(db.Date)


class VetAppointment(OrgScoped, db.Model):
    __tablename__ = "vet_appointments"
    id = db.Column(db.Integer, primary_key=True)
    animal_id = db.Column(db.Integer, db.ForeignKey("animals.id"), index=True)
    vet_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    day = db.Column(db.Date, nullable=False)
    reason = db.Column(db.String(255))
    status = db.Column(db.String(12), nullable=False, default="booked")


class VetContact(OrgScoped, db.Model):
    __tablename__ = "vet_contacts"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(20), nullable=False)
    emergency = db.Column(db.Boolean, nullable=False, default=True)
    note = db.Column(db.String(255))


# ---------------------------------------------------------------- feed
class FeedItem(OrgScoped, db.Model):
    __tablename__ = "feed_items"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), nullable=False)
    unit = db.Column(db.String(10), nullable=False, default="kg")
    stock = db.Column(QTY, nullable=False, default=0)
    low_limit = db.Column(QTY, nullable=False, default=0)
    __table_args__ = (db.UniqueConstraint("org_id", "name", name="uq_feed_name"),)


class FeedPurchase(OrgScoped, db.Model):
    __tablename__ = "feed_purchases"
    id = db.Column(db.Integer, primary_key=True)
    feed_id = db.Column(db.Integer, db.ForeignKey("feed_items.id"), nullable=False, index=True)
    day = db.Column(db.Date, nullable=False, default=date.today)
    quantity = db.Column(QTY, nullable=False)
    amount = db.Column(MONEY, nullable=False)


class FeedLog(OrgScoped, db.Model):
    __tablename__ = "feed_logs"
    id = db.Column(db.Integer, primary_key=True)
    feed_id = db.Column(db.Integer, db.ForeignKey("feed_items.id"), nullable=False, index=True)
    animal_id = db.Column(db.Integer, db.ForeignKey("animals.id"), index=True)  # NULL = whole herd
    day = db.Column(db.Date, nullable=False, default=date.today)
    quantity = db.Column(QTY, nullable=False)


# ---------------------------------------------------------------- milk
class PricingRule(OrgScoped, db.Model):
    """Farmer rate = base_rate + (fat - base_fat)*fat_step + (snf - base_snf)*snf_step, never below min_rate."""
    __tablename__ = "pricing_rules"
    id = db.Column(db.Integer, primary_key=True)
    milk_type = db.Column(db.String(10), nullable=False)
    base_rate = db.Column(MONEY, nullable=False)
    base_fat = db.Column(PCT, nullable=False)
    fat_step = db.Column(db.Numeric(8, 2), nullable=False, default=0)  # Rs per litre per 1.0 fat
    base_snf = db.Column(PCT, nullable=False)
    snf_step = db.Column(db.Numeric(8, 2), nullable=False, default=0)
    min_rate = db.Column(MONEY, nullable=False, default=0)
    min_fat = db.Column(PCT, nullable=False, default=0)  # below -> rejected
    min_snf = db.Column(PCT, nullable=False, default=0)
    __table_args__ = (db.UniqueConstraint("org_id", "milk_type", name="uq_pricing"),)


class MilkCollection(OrgScoped, db.Model):
    __tablename__ = "milk_collections"
    id = db.Column(db.Integer, primary_key=True)
    farmer_id = db.Column(db.Integer, db.ForeignKey("farmers.id"), nullable=False, index=True)
    centre_id = db.Column(db.Integer, db.ForeignKey("centres.id"))
    day = db.Column(db.Date, nullable=False, index=True)
    shift = db.Column(db.String(10), nullable=False)
    milk_type = db.Column(db.String(10), nullable=False)
    quantity = db.Column(QTY, nullable=False)
    fat = db.Column(PCT)
    snf = db.Column(PCT)
    rate = db.Column(MONEY, nullable=False, default=0)   # frozen at entry time
    amount = db.Column(MONEY, nullable=False, default=0)
    rejected = db.Column(db.Boolean, nullable=False, default=False)
    reject_reason = db.Column(db.String(255))
    __table_args__ = (db.UniqueConstraint("farmer_id", "day", "shift", "milk_type", name="uq_collection"),)


class FarmerPayment(OrgScoped, db.Model):
    __tablename__ = "farmer_payments"
    id = db.Column(db.Integer, primary_key=True)
    farmer_id = db.Column(db.Integer, db.ForeignKey("farmers.id"), nullable=False, index=True)
    day = db.Column(db.Date, nullable=False, default=date.today)
    amount = db.Column(MONEY, nullable=False)
    method = db.Column(db.String(12), nullable=False, default="cash")
    kind = db.Column(db.String(10), nullable=False, default="payout")  # payout / advance
    note = db.Column(db.String(255))


class ProductionLog(OrgScoped, db.Model):
    __tablename__ = "production_logs"
    id = db.Column(db.Integer, primary_key=True)
    animal_id = db.Column(db.Integer, db.ForeignKey("animals.id"), nullable=False, index=True)
    day = db.Column(db.Date, nullable=False, index=True)
    shift = db.Column(db.String(10), nullable=False)
    quantity = db.Column(QTY, nullable=False)
    __table_args__ = (db.UniqueConstraint("animal_id", "day", "shift", name="uq_prod"),)


# ---------------------------------------------------------------- sales
class Subscription(OrgScoped, db.Model):
    __tablename__ = "subscriptions"
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customers.id"), nullable=False, index=True)
    milk_type = db.Column(db.String(10), nullable=False)
    morning_qty = db.Column(QTY, nullable=False, default=0)
    evening_qty = db.Column(QTY, nullable=False, default=0)
    rate = db.Column(MONEY, nullable=False)  # customer-specific price per litre
    start_date = db.Column(db.Date, nullable=False, default=date.today)
    paused_from = db.Column(db.Date)
    paused_to = db.Column(db.Date)
    active = db.Column(db.Boolean, nullable=False, default=True)


class DeliveryRecord(OrgScoped, db.Model):
    __tablename__ = "delivery_records"
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customers.id"), nullable=False, index=True)
    day = db.Column(db.Date, nullable=False, index=True)
    shift = db.Column(db.String(10), nullable=False)
    milk_type = db.Column(db.String(10), nullable=False)
    quantity = db.Column(QTY, nullable=False)
    rate = db.Column(MONEY, nullable=False)  # frozen at entry time
    status = db.Column(db.String(12), nullable=False, default="delivered")  # delivered / missed
    route_id = db.Column(db.Integer, db.ForeignKey("routes.id"))
    __table_args__ = (db.UniqueConstraint("customer_id", "day", "shift", "milk_type", name="uq_delivery"),)


class Invoice(OrgScoped, db.Model):
    __tablename__ = "invoices"
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customers.id"), nullable=False, index=True)
    month = db.Column(db.String(7), nullable=False)
    subtotal = db.Column(MONEY, nullable=False)
    discount = db.Column(MONEY, nullable=False, default=0)
    tax = db.Column(MONEY, nullable=False, default=0)
    total = db.Column(MONEY, nullable=False)
    previous_balance = db.Column(MONEY, nullable=False, default=0)
    __table_args__ = (db.UniqueConstraint("customer_id", "month", name="uq_invoice"),)


class CustomerPayment(OrgScoped, db.Model):
    __tablename__ = "customer_payments"
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customers.id"), nullable=False, index=True)
    day = db.Column(db.Date, nullable=False, default=date.today)
    amount = db.Column(MONEY, nullable=False)
    method = db.Column(db.String(12), nullable=False, default="cash")  # cash / upi / bank
    kind = db.Column(db.String(10), nullable=False, default="payment")  # payment / advance
    note = db.Column(db.String(255))


class Feedback(OrgScoped, db.Model):
    __tablename__ = "feedback"
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customers.id"), index=True)
    rating = db.Column(db.Integer)
    message = db.Column(db.String(500), nullable=False)


# ---------------------------------------------------------------- money
class Expense(OrgScoped, db.Model):
    __tablename__ = "expenses"
    id = db.Column(db.Integer, primary_key=True)
    day = db.Column(db.Date, nullable=False, default=date.today, index=True)
    category = db.Column(db.String(30), nullable=False)
    amount = db.Column(MONEY, nullable=False)
    note = db.Column(db.String(255))


# ---------------------------------------------------------------- transport
class Vehicle(OrgScoped, db.Model):
    __tablename__ = "vehicles"
    id = db.Column(db.Integer, primary_key=True)
    number = db.Column(db.String(30), nullable=False)
    kind = db.Column(db.String(40))
    driver_id = db.Column(db.Integer, db.ForeignKey("employees.id"))
    __table_args__ = (db.UniqueConstraint("org_id", "number", name="uq_vehicle"),)


class Route(OrgScoped, db.Model):
    __tablename__ = "routes"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    kind = db.Column(db.String(12), nullable=False, default="delivery")  # delivery / collection
    vehicle_id = db.Column(db.Integer, db.ForeignKey("vehicles.id"))
    stops = db.Column(db.String(500))


class TripLog(OrgScoped, db.Model):
    __tablename__ = "trip_logs"
    id = db.Column(db.Integer, primary_key=True)
    route_id = db.Column(db.Integer, db.ForeignKey("routes.id"), nullable=False, index=True)
    day = db.Column(db.Date, nullable=False, default=date.today)
    status = db.Column(db.String(12), nullable=False, default="planned")  # planned / on_way / done
    fuel_cost = db.Column(MONEY, nullable=False, default=0)


# ---------------------------------------------------------------- cold storage + manufacturing
class ColdTank(OrgScoped, db.Model):
    __tablename__ = "cold_tanks"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), nullable=False)
    capacity_l = db.Column(QTY, nullable=False)
    max_temp_c = db.Column(db.Numeric(4, 1), nullable=False, default=4)


class TankFill(OrgScoped, db.Model):
    __tablename__ = "tank_fills"
    id = db.Column(db.Integer, primary_key=True)
    tank_id = db.Column(db.Integer, db.ForeignKey("cold_tanks.id"), nullable=False, index=True)
    batch_code = db.Column(db.String(40), nullable=False)
    litres = db.Column(QTY, nullable=False)
    filled_at = db.Column(db.DateTime, nullable=False, default=_now)
    emptied_at = db.Column(db.DateTime)


class TempReading(OrgScoped, db.Model):
    """Manually entered readings only. No live sensor data is simulated."""
    __tablename__ = "temp_readings"
    id = db.Column(db.Integer, primary_key=True)
    tank_id = db.Column(db.Integer, db.ForeignKey("cold_tanks.id"), nullable=False, index=True)
    read_at = db.Column(db.DateTime, nullable=False, default=_now, index=True)
    temp_c = db.Column(db.Numeric(4, 1), nullable=False)
    source = db.Column(db.String(12), nullable=False, default="manual")


class ProductBatch(OrgScoped, db.Model):
    __tablename__ = "product_batches"
    id = db.Column(db.Integer, primary_key=True)
    product = db.Column(db.String(20), nullable=False)  # curd/ghee/butter/paneer/other
    made_on = db.Column(db.Date, nullable=False, default=date.today)
    expiry = db.Column(db.Date, nullable=False)
    milk_used_l = db.Column(QTY, nullable=False)
    output_qty = db.Column(QTY, nullable=False)
    unit = db.Column(db.String(10), nullable=False, default="kg")
    cost = db.Column(MONEY, nullable=False, default=0)
    packaging = db.Column(db.String(80))
    in_stock = db.Column(QTY, nullable=False, default=0)


# ---------------------------------------------------------------- marketplace
class Listing(OrgScoped, db.Model):
    __tablename__ = "listings"
    id = db.Column(db.Integer, primary_key=True)
    seller_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    title = db.Column(db.String(150), nullable=False)
    category = db.Column(db.String(30), nullable=False, index=True)
    description = db.Column(db.String(1000))
    price = db.Column(MONEY, nullable=False)
    unit = db.Column(db.String(12), nullable=False, default="unit")
    stock = db.Column(QTY, nullable=False, default=0)
    image = db.Column(db.String(190))
    active = db.Column(db.Boolean, nullable=False, default=True)


class CartItem(db.Model):
    __tablename__ = "cart_items"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    listing_id = db.Column(db.Integer, db.ForeignKey("listings.id"), nullable=False)
    quantity = db.Column(QTY, nullable=False)
    __table_args__ = (db.UniqueConstraint("user_id", "listing_id", name="uq_cart"),)


class Order(OrgScoped, db.Model):
    __tablename__ = "orders"
    id = db.Column(db.Integer, primary_key=True)
    buyer_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    total = db.Column(MONEY, nullable=False)
    status = db.Column(db.String(12), nullable=False, default="placed")  # placed/confirmed/shipped/delivered/cancelled
    address = db.Column(db.String(255))


class OrderItem(db.Model):
    __tablename__ = "order_items"
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=False, index=True)
    listing_id = db.Column(db.Integer, db.ForeignKey("listings.id"), nullable=False, index=True)
    seller_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    title = db.Column(db.String(150), nullable=False)  # frozen
    price = db.Column(MONEY, nullable=False)           # frozen
    quantity = db.Column(QTY, nullable=False)
    status = db.Column(db.String(12), nullable=False, default="placed")


# ---------------------------------------------------------------- schemes
class Scheme(db.Model):
    """Global reference data (not per dairy). Only entries with an official source URL are shown."""
    __tablename__ = "schemes"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(190), nullable=False)
    summary = db.Column(db.String(500))
    eligibility = db.Column(db.String(500))
    documents = db.Column(db.String(500))
    official_url = db.Column(db.String(300), nullable=False)
    last_verified = db.Column(db.Date, nullable=False)


class SchemeApplication(OrgScoped, db.Model):
    __tablename__ = "scheme_applications"
    id = db.Column(db.Integer, primary_key=True)
    scheme_id = db.Column(db.Integer, db.ForeignKey("schemes.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    status = db.Column(db.String(14), nullable=False, default="planning")
    reference_no = db.Column(db.String(80))
    note = db.Column(db.String(255))


class Report(OrgScoped, db.Model):
    __tablename__ = "reports"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    kind = db.Column(db.String(40), nullable=False)
    fmt = db.Column(db.String(6), nullable=False)
    params = db.Column(db.String(200))

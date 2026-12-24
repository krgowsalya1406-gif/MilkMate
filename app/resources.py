"""Declarative CRUD pages. Each is real: validated, org-scoped, role-checked, audited."""
from datetime import date
from .crud import Resource, F, register
from .models import *

FARM = ("employee",)
STAFF_R = ("employee", "centre")


def _animal_unique(data, row):
    pass


def _health_cost(data, row):
    if data.get("cost") is not None and data["cost"] < 0:
        raise ValueError("Cost cannot be negative.")


def _vacc(data, row):
    pass


def _batch_check(data, row):
    if data["expiry"] < data["made_on"]:
        raise ValueError("Expiry date cannot be before the manufacturing date.")
    if data["milk_used_l"] <= 0 or data["output_qty"] <= 0:
        raise ValueError("Milk used and output must be above zero.")


def _batch_after(obj, created):
    if created:
        obj.in_stock = obj.output_qty


def _sub_check(data, row):
    if data["morning_qty"] + data["evening_qty"] <= 0:
        raise ValueError("Enter a morning or evening quantity.")
    pf, pt = data.get("paused_from"), data.get("paused_to")
    if bool(pf) != bool(pt) or (pf and pt < pf):
        raise ValueError("Pause needs both dates, and 'to' cannot be before 'from'.")


def _feed_after(obj, created):
    pass


def _no_delete_if_used(model, fk, msg):
    def check(row):
        if model.query.filter(getattr(model, fk) == row.id).first():
            return msg
    return check


def _multi(*checks):
    def check(row):
        for c in checks:
            m = c(row)
            if m:
                return m
    return check


def _animal_used(row):
    for m, c in ((HealthRecord, "animal_id"), (Vaccination, "animal_id"), (Calving, "animal_id"),
                 (ProductionLog, "animal_id"), (FeedLog, "animal_id")):
        if m.query.filter(getattr(m, c) == row.id).first():
            return "This animal has records. Mark it Sold / Transferred / Dead instead of deleting."


def register_all(app):
    ms = ["cow", "buffalo"]
    R = Resource
    defs = [
        R("farmers", Farmer, "Farmers", [
            F("name", "Name", maxlen=120), F("phone", "Phone", "phone", required=False),
            F("village", "Village", required=False, maxlen=120), F("upi_id", "UPI ID", required=False, maxlen=80),
            F("centre_id", "Collection centre", "fk", required=False, fk=(Centre, "name")),
            F("active", "Active", "bool", default=True)],
          ["name", "phone", "village", ("centre_id", "Centre"), "active"], search=("name", "phone", "village"),
          read=("centre", "employee"), write=("employee",), order=[Farmer.name],
          can_delete=_multi(_no_delete_if_used(MilkCollection, "farmer_id", "This farmer has milk records. Set Active to No instead."),
                            _no_delete_if_used(FarmerPayment, "farmer_id", "This farmer has payments. Set Active to No instead."))),
        R("centres", Centre, "Collection centres", [
            F("name", "Name", maxlen=120), F("address", "Address", required=False),
            F("latitude", "Latitude", "decimal", required=False, minv=-90, maxv=90, help="Used for the map"),
            F("longitude", "Longitude", "decimal", required=False, minv=-180, maxv=180)],
          ["name", "address", "latitude", "longitude"], search=("name", "address"), write=(), order=[Centre.name],
          can_delete=_multi(_no_delete_if_used(Farmer, "centre_id", "Farmers are linked to this centre."),
                            _no_delete_if_used(MilkCollection, "centre_id", "Milk records use this centre."))),
        R("customers", Customer, "Customers", [
            F("name", "Name", maxlen=120), F("phone", "Phone", "phone", required=False), F("address", "Address", required=False),
            F("opening_balance", "Opening balance (Rs owed before using this system)", "decimal", default=0),
            F("active", "Active", "bool", default=True)],
          ["name", "phone", "address", "opening_balance", "active"], search=("name", "phone", "address"),
          read=("employee",), write=("employee",), order=[Customer.name],
          can_delete=_multi(_no_delete_if_used(DeliveryRecord, "customer_id", "This customer has deliveries. Set Active to No instead."),
                            _no_delete_if_used(CustomerPayment, "customer_id", "This customer has payments. Set Active to No instead."),
                            _no_delete_if_used(Invoice, "customer_id", "This customer has invoices."))),
        R("subscriptions", Subscription, "Subscriptions", [
            F("customer_id", "Customer", "fk", fk=(Customer, "name")), F("milk_type", "Milk", "choice", choices=ms),
            F("morning_qty", "Morning litres", "decimal", minv=0, maxv=100, default=0),
            F("evening_qty", "Evening litres", "decimal", minv=0, maxv=100, default=0),
            F("rate", "Price per litre (Rs)", "decimal", minv=0, maxv=10000),
            F("start_date", "Start date", "date", default=date.today),
            F("paused_from", "Pause from (vacation)", "date", required=False), F("paused_to", "Pause to", "date", required=False),
            F("active", "Active", "bool", default=True)],
          ["customer_id", "milk_type", "morning_qty", "evening_qty", "rate", "paused_from", "paused_to", "active"],
          read=("employee",), write=("employee",), validate=_sub_check),
        R("animals", Animal, "Cattle", [
            F("tag", "Animal ID / ear tag", maxlen=40), F("kind", "Type", "choice", choices=ms),
            F("breed", "Breed", required=False, maxlen=80), F("birth_date", "Date of birth", "date", required=False),
            F("purchase_price", "Purchase price (Rs)", "decimal", required=False, minv=0),
            F("purchase_date", "Purchase date", "date", required=False),
            F("status", "Status", "choice", choices=["active", "sold", "transferred", "dead"], default="active"),
            F("pregnant", "Pregnant", "bool"), F("expected_calving", "Expected calving", "date", required=False),
            F("notes", "Notes", required=False)],
          ["tag", "kind", "breed", "status", "pregnant", "expected_calving"], search=("tag", "breed"),
          read=("employee", "vet"), write=("employee",), order=[Animal.tag], filters=("status", "kind"),
          can_delete=_animal_used),
        R("health", HealthRecord, "Animal health records", [
            F("animal_id", "Animal", "fk", fk=(Animal, "tag")), F("day", "Date", "date", default=date.today),
            F("symptoms", "Symptoms", required=False), F("disease", "Disease / diagnosis", required=False, maxlen=120),
            F("treatment", "Treatment", required=False), F("medicine", "Medicines", required=False),
            F("cost", "Cost (Rs)", "decimal", minv=0, default=0), F("vet_name", "Veterinarian", required=False, maxlen=120)],
          ["animal_id", "day", "disease", "treatment", "cost", "vet_name"], search=("disease", "symptoms", "vet_name"),
          read=("employee", "vet"), write=("employee", "vet"), order=[HealthRecord.day.desc()]),
        R("vaccinations", Vaccination, "Vaccinations", [
            F("animal_id", "Animal", "fk", fk=(Animal, "tag")), F("vaccine", "Vaccine", maxlen=120),
            F("due_date", "Due date", "date"), F("given_on", "Given on (leave empty if pending)", "date", required=False)],
          ["animal_id", "vaccine", "due_date", "given_on"], search=("vaccine",),
          read=("employee", "vet"), write=("employee", "vet"), order=[Vaccination.due_date]),
        R("feed", FeedItem, "Feed stock", [
            F("name", "Feed name", maxlen=80), F("unit", "Unit", "choice", choices=["kg", "bag", "litre"], default="kg"),
            F("low_limit", "Alert when stock is at or below", "decimal", minv=0, default=0),
            F("stock", "Opening stock", "decimal", minv=0, default=0, readonly_on_edit=True,
              help="Later changes: use purchases and daily feeding so history stays correct.")],
          ["name", "unit", "stock", "low_limit"], search=("name",), read=("employee",), write=("employee",), order=[FeedItem.name],
          can_delete=_multi(_no_delete_if_used(FeedPurchase, "feed_id", "Feed has purchase records."),
                            _no_delete_if_used(FeedLog, "feed_id", "Feed has feeding records."))),
        R("expenses", Expense, "Expenses", [
            F("day", "Date", "date", default=date.today),
            F("category", "Category", "choice", choices=["feed", "veterinary", "electricity", "transport", "equipment", "other"]),
            F("amount", "Amount (Rs)", "decimal", minv=0.01, maxv=100000000), F("note", "Note", required=False)],
          ["day", "category", "amount", "note"], search=("note",), write=(), order=[Expense.day.desc()], filters=("category",)),
        R("suppliers", Supplier, "Suppliers", [
            F("name", "Name", maxlen=120), F("phone", "Phone", "phone", required=False),
            F("supplies", "Supplies", required=False, maxlen=120), F("active", "Active", "bool", default=True)],
          ["name", "phone", "supplies", "active"], search=("name", "supplies"), write=(), order=[Supplier.name],
          can_delete=_no_delete_if_used(SupplierPurchase, "supplier_id", "Supplier has purchases. Set Active to No.")),
        R("supply", SupplierPurchase, "Supplier purchases", [
            F("supplier_id", "Supplier", "fk", fk=(Supplier, "name")), F("day", "Date", "date", default=date.today),
            F("item", "Item", maxlen=120), F("quantity", "Quantity", "decimal", minv=0.01),
            F("amount", "Amount (Rs)", "decimal", minv=0), F("paid", "Paid so far (Rs)", "decimal", minv=0, default=0),
            F("on_time", "Delivered on time", "bool", default=True)],
          ["supplier_id", "day", "item", "quantity", "amount", "paid", "on_time"], search=("item",), write=(),
          order=[SupplierPurchase.day.desc()],
          validate=lambda d, r: (_ for _ in ()).throw(ValueError("Paid cannot be more than the amount.")) if d["paid"] > d["amount"] else None),
        R("employees", Employee, "Employees", [
            F("name", "Name", maxlen=120), F("phone", "Phone", "phone", required=False),
            F("designation", "Designation", required=False, maxlen=80),
            F("monthly_salary", "Monthly salary (Rs)", "decimal", minv=0, default=0), F("active", "Active", "bool", default=True)],
          ["name", "designation", "phone", "monthly_salary", "active"], search=("name", "designation"), write=(), order=[Employee.name],
          can_delete=_multi(_no_delete_if_used(Attendance, "employee_id", "Employee has attendance. Set Active to No."),
                            _no_delete_if_used(SalaryPayment, "employee_id", "Employee has salary records."))),
        R("vehicles", Vehicle, "Vehicles", [
            F("number", "Registration number", maxlen=30), F("kind", "Type", required=False, maxlen=40),
            F("driver_id", "Driver", "fk", required=False, fk=(Employee, "name"))],
          ["number", "kind", ("driver_id", "Driver")], search=("number", "kind"), read=("employee",), write=(), order=[Vehicle.number],
          can_delete=_no_delete_if_used(Route, "vehicle_id", "Vehicle is used on a route.")),
        R("routes", Route, "Routes", [
            F("name", "Route name", maxlen=120), F("kind", "Type", "choice", choices=["delivery", "collection"]),
            F("vehicle_id", "Vehicle", "fk", required=False, fk=(Vehicle, "number")),
            F("stops", "Stops (comma separated)", "textarea", required=False, maxlen=500)],
          ["name", "kind", ("vehicle_id", "Vehicle"), "stops"], search=("name", "stops"), read=("employee",), write=(), order=[Route.name],
          can_delete=_multi(_no_delete_if_used(TripLog, "route_id", "Route has trip records."),
                            _no_delete_if_used(DeliveryRecord, "route_id", "Deliveries use this route."))),
        R("trips", TripLog, "Trips", [
            F("route_id", "Route", "fk", fk=(Route, "name")), F("day", "Date", "date", default=date.today),
            F("status", "Status", "choice", choices=["planned", "on_way", "done"]),
            F("fuel_cost", "Fuel / transport cost (Rs)", "decimal", minv=0, default=0)],
          ["route_id", "day", "status", "fuel_cost"], read=("employee",), write=("employee",), order=[TripLog.day.desc()]),
        R("tanks", ColdTank, "Chilling tanks", [
            F("name", "Tank name", maxlen=80), F("capacity_l", "Capacity (litres)", "decimal", minv=1),
            F("max_temp_c", "Alert above (deg C)", "decimal", minv=0, maxv=30, default=4)],
          ["name", "capacity_l", "max_temp_c"], read=("employee",), write=(), order=[ColdTank.name],
          can_delete=_multi(_no_delete_if_used(TankFill, "tank_id", "Tank has batch records."),
                            _no_delete_if_used(TempReading, "tank_id", "Tank has temperature readings."))),
        R("batches", ProductBatch, "Dairy products (manufacturing)", [
            F("product", "Product", "choice", choices=["curd", "ghee", "butter", "paneer", "other"]),
            F("made_on", "Manufactured on", "date", default=date.today), F("expiry", "Expiry date", "date"),
            F("milk_used_l", "Raw milk used (litres)", "decimal", minv=0.01),
            F("output_qty", "Quantity produced", "decimal", minv=0.01),
            F("unit", "Unit", "choice", choices=["kg", "litre", "pack"], default="kg"),
            F("cost", "Production cost (Rs)", "decimal", minv=0, default=0), F("packaging", "Packaging", required=False, maxlen=80),
            F("in_stock", "Finished stock now", "decimal", minv=0, required=False, help="Starts equal to quantity produced")],
          ["product", "made_on", "expiry", "milk_used_l", "output_qty", "unit", "cost", "in_stock"], read=("employee",),
          write=("employee",), order=[ProductBatch.made_on.desc()], validate=_batch_check, after_save=_batch_after, filters=("product",)),
        R("vetcontacts", VetContact, "Emergency veterinary contacts", [
            F("name", "Name", maxlen=120), F("phone", "Phone", "phone"), F("emergency", "24x7 / emergency", "bool", default=True),
            F("note", "Note", required=False)],
          ["name", "phone", "emergency", "note"], search=("name",), read=("employee", "vet"), write=(), order=[VetContact.name]),
        R("appointments", VetAppointment, "Veterinary appointments", [
            F("animal_id", "Animal", "fk", required=False, fk=(Animal, "tag")), F("day", "Date", "date"),
            F("reason", "Reason", required=False), F("status", "Status", "choice", choices=["booked", "done", "cancelled"], default="booked")],
          ["animal_id", "day", "reason", "status"], read=("employee", "vet"), write=("employee", "vet"), order=[VetAppointment.day.desc()]),
        R("calvings", Calving, "Calving history", [
            F("animal_id", "Animal", "fk", fk=(Animal, "tag")), F("day", "Date", "date", default=date.today),
            F("calf_sex", "Calf", "choice", choices=["female", "male"], required=False), F("notes", "Notes", required=False)],
          ["animal_id", "day", "calf_sex", "notes"], read=("employee", "vet"), write=("employee", "vet"), order=[Calving.day.desc()]),
        R("movements", AnimalMovement, "Animal sale / transfer records", [
            F("animal_id", "Animal", "fk", fk=(Animal, "tag")), F("day", "Date", "date", default=date.today),
            F("kind", "Type", "choice", choices=["sale", "transfer"]), F("counterparty", "Buyer / new place", required=False),
            F("amount", "Amount (Rs)", "decimal", required=False, minv=0)],
          ["animal_id", "day", "kind", "counterparty", "amount"], read=("employee",), write=("employee",), order=[AnimalMovement.day.desc()]),
    ]
    for d in defs:
        register(app, d)

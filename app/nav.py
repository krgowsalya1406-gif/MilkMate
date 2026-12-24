"""Sidebar per role. (endpoint, label, roles) - every link maps to a real page."""
OWNER_ALL = None
ITEMS = [
    ("core.dashboard", "Dashboard", "*", "home"),
    ("r_farmers.index", "Farmers", ("owner", "centre", "employee"), ""),
    ("r_centres.index", "Collection centres", ("owner",), ""),
    ("milk.collection", "Milk collection", ("owner", "centre", "employee"), ""),
    ("milk.pricing", "Pricing rules", ("owner",), ""),
    ("milk.payouts", "Farmer payments", ("owner",), ""),
    ("r_animals.index", "Cattle", ("owner", "employee", "vet"), ""),
    ("r_health.index", "Animal health", ("owner", "employee", "vet"), ""),
    ("r_vaccinations.index", "Vaccinations", ("owner", "employee", "vet"), ""),
    ("r_feed.index", "Feed stock", ("owner", "employee"), ""),
    ("farm.feed_log", "Feeding & production", ("owner", "employee"), ""),
    ("r_customers.index", "Customers", ("owner", "employee"), ""),
    ("r_subscriptions.index", "Subscriptions", ("owner", "employee"), ""),
    ("sales.deliveries", "Deliveries", ("owner", "employee"), ""),
    ("sales.invoices", "Billing", ("owner",), ""),
    ("sales.my_account", "My account", ("customer",), ""),
    ("milk.my_farm", "My milk & payments", ("farmer",), ""),
    ("r_expenses.index", "Expenses", ("owner",), ""),
    ("reports.finance", "Profit & loss", ("owner",), ""),
    ("r_suppliers.index", "Suppliers", ("owner",), ""),
    ("r_employees.index", "Employees", ("owner",), ""),
    ("extras.attendance", "Attendance", ("owner", "employee"), ""),
    ("r_vehicles.index", "Vehicles & routes", ("owner", "employee"), ""),
    ("extras.cold", "Cold storage", ("owner", "employee"), ""),
    ("r_batches.index", "Manufacturing", ("owner", "employee"), ""),
    ("market.shop", "Marketplace", "*", ""),
    ("market.cart", "Cart", ("farmer", "customer", "owner", "supplier", "vet"), ""),
    ("market.my_orders", "My orders", "*", ""),
    ("market.seller", "Seller dashboard", ("owner", "farmer", "supplier", "vet"), ""),
    ("extras.schemes", "Govt schemes", ("owner", "farmer"), ""),
    ("extras.assistant", "AI assistant", ("owner", "farmer", "employee", "vet"), ""),
    ("reports.index", "Reports", ("owner",), ""),
    ("core.notifications", "Notifications", "*", ""),
    ("core.users", "Users & roles", ("owner",), ""),
]


def nav_for(user):
    out = []
    for ep, label, roles, _ in ITEMS:
        if user.role == "super_admin":
            if ep in ("core.dashboard", "core.notifications"):
                out.append((ep, label))
            continue
        if roles == "*" or user.role in roles or (user.role == "owner" and roles != ("customer",) and ep not in ("milk.my_farm",)):
            out.append((ep, label))
    return out

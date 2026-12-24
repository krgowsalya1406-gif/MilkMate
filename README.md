# MilkMate Hub - dairy business & farm management (new build)

Flask + MySQL (SQLAlchemy, Flask-Login, Flask-Migrate) + Chart.js + ReportLab + OpenPyXL. Separate from the earlier MilkMate-Hub vendor app.

## What works (all covered by `tests/test_platform.py`, 205 checks)
Registration/login/logout/password reset (email needs SMTP) - 8 roles with server-side checks - dashboard from live DB data - cattle, health, vaccinations, calving, sale/transfer records, vet appointments and contacts - feed stock/purchases/feeding - production per animal, unusual-change flags, labelled 7-day estimate - milk collection with FAT/SNF pricing rules, rejection, farmer payouts/advances/statements - customers, subscriptions with vacation pause, deliveries, monthly invoices (discount, tax, previous balance, PDF) - expenses, salaries, profit & loss (an estimate) - marketplace (listings, image upload, cart, orders, status tracking) - cold-storage manual readings and spoilage warnings - dairy product batches - attendance, leave, shifts - 10 Excel/PDF reports - English/Tamil switch (partial) and light/dark theme - audit log, CSRF, login throttling.

## Not built / limited (be aware)
Online payments, WhatsApp/email notifications (in-app only), IoT sensors, marketplace across different dairies (it is per dairy), a full super-admin console (counts only), animal-wise nutrition reports, complete Tamil coverage (menu and key labels only; unreviewed), Tamil PDFs. Government schemes: one entry whose official page was checked; add more only after verifying the source. AI assistant: real calls untested (needs `AI_*` keys); otherwise short built-in answers.

## Run locally
```
python -m venv venv && venv\Scripts\activate      (Mac/Linux: source venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env      (fill SECRET_KEY and DB_*)
set FLASK_APP=app:create_app
flask db upgrade            # creates all tables
flask seed-schemes
flask create-super-admin    # optional, asks for a password
flask run
```
Open http://127.0.0.1:5000 and register your dairy; add other people under **Users & roles**.

## Tests
Create an empty MySQL database whose name starts with `mmplat` and run `python tests/test_platform.py` with DB_* set. The test **drops and recreates all tables** in that database.

## Deploy on Render
Create a MySQL database elsewhere, put its URL in `DB_URL`, use `render.yaml` (it runs `flask db upgrade` before each deploy). The free plan sleeps after ~15 minutes and uploaded images are lost on redeploy (no persistent disk), so use a paid disk or object storage for real use.

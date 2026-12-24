from datetime import date
from .extensions import db
from .models import Scheme

# Only entries whose official page was checked are included. Eligibility and documents are NOT
# invented here: the app tells users to read them on the official page.
VERIFIED = [dict(
    name="Rashtriya Gokul Mission (Dept. of Animal Husbandry & Dairying)",
    summary="Central scheme for development and conservation of indigenous bovine breeds, running since December 2014. "
            "Revised administrative approval for 2026-27 is published on the official page.",
    eligibility=None, documents=None,
    official_url="https://www.dahd.gov.in/schemes/programmes/rashtriya_gokul_mission",
    last_verified=date(2026, 12, 24))]


def ensure_schemes():
    for s in VERIFIED:
        if not Scheme.query.filter_by(official_url=s["official_url"]).first():
            db.session.add(Scheme(**s))
    db.session.commit()

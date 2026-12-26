"""Seed script: creates DB tables, seed KB files, centers.json, faqs.csv, admin user."""
import csv
import json
import os
from pathlib import Path

from passlib.hash import bcrypt
from ..core.config import get_settings
from .database import init_db, SessionLocal
from . import models

SEED_URLS = [
    "https://ahf.com.pk/",
    "https://alkhidmat.org/donations/area-of-work/health",
    "https://alkhidmat.com/programs/health-services",
    "https://alkhidmat.org/about-us/latest/blog/a-complete-description-of-alkhidmat-health-program",
    "https://alkhidmat.com/",
]

SEED_KB_FILES = {
    "about-alkhidmat.md": """# About Alkhidmat Foundation

Alkhidmat Foundation is a leading humanitarian and disaster relief organization in Pakistan.
It provides free medical camps, mobile health units, clean drinking water, food, shelter,
and rehabilitation services across Pakistan and internationally.
""",
    "health-programs.md": """# Alkhidmat Health Programs

Alkhidmat runs general medical camps, mobile medical units (MMUs), dental camps,
maternal & child health services, eye camps, and free medicine distribution.
Services are free of cost for the public, especially the underprivileged.
""",
    "donations.md": """# Donations

You can donate to Alkhidmat via its official website or bank transfer. Donations fund
health camps, ambulances, food, and disaster relief. Receipts are issued for contributions.
""",
    "contact.md": """# Contact & Centers

Alkhidmat headquarters: Garden City, Rawalpindi, Pakistan.
For inquiries contact the head office or the nearest center listed in centers.json.
""",
}

SEED_CENTERS = [
    {"name": "Alkhidmat Head Office", "city": "Rawalpindi", "address": "Garden City, Rawalpindi, Pakistan",
     "phone": "+92-51-111-786-786", "hours": "Mon-Sun 9:00-18:00", "lat": 33.5651, "lng": 73.0169},
    {"name": "Alkhidmat Karachi Center", "city": "Karachi", "address": "Tairo II, Karachi, Pakistan",
     "phone": "+92-21-111-786-786", "hours": "Mon-Sun 9:00-18:00", "lat": 24.8607, "lng": 67.0011},
    {"name": "Alkhidmat Lahore Center", "city": "Lahore", "address": "Garden Town, Lahore, Pakistan",
     "phone": "+92-42-111-786-786", "hours": "Mon-Sun 9:00-18:00", "lat": 31.5204, "lng": 74.3587},
    {"name": "Alkhidmat Peshawar Center", "city": "Peshawar", "address": "University Town, Peshawar, Pakistan",
     "phone": "+92-91-111-786-786", "hours": "Mon-Sat 9:00-17:00", "lat": 34.0151, "lng": 71.5249},
]

SEED_FAQS = [
    ("What does Alkhidmat do?", "Alkhidmat is a humanitarian organization providing free medical camps, food, water, shelter, and disaster relief.", "about-alkhidmat.md", "seed"),
    ("Are Alkhidmat medical services free?", "Yes, Alkhidmat medical camps and mobile units provide free healthcare services to the public.", "health-programs.md", "seed"),
    ("How can I donate to Alkhidmat?", "You can donate via the official website or bank transfer; receipts are issued for contributions.", "donations.md", "seed"),
]


def seed():
    settings = get_settings()
    init_db()
    kb = settings.kb_path
    for name, content in SEED_KB_FILES.items():
        p = kb / name
        if not p.exists():
            p.write_text(content, encoding="utf-8")

    centers = Path(settings.centers_file)
    centers.parent.mkdir(parents=True, exist_ok=True)
    if not centers.exists():
        centers.write_text(json.dumps(SEED_CENTERS, indent=2), encoding="utf-8")

    faq = Path(settings.faq_file)
    faq.parent.mkdir(parents=True, exist_ok=True)
    if not faq.exists():
        with faq.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["question", "answer", "source", "status", "timestamp"])
            import datetime
            for q, a, s, st in SEED_FAQS:
                w.writerow([q, a, s, st, datetime.datetime.utcnow().isoformat()])

    db = SessionLocal()
    try:
        # trusted IPs from env
        for ip in settings.trusted_ip_set:
            if not db.query(models.TrustedIP).filter_by(ip_address=ip).first():
                db.add(models.TrustedIP(ip_address=ip, note="env default"))
        # default admin password hash if none provided
        if not settings.admin_password_hash and not db.query(models.AdminNotification).first():
            h = bcrypt.hash("admin123")
            print("[seed] WARNING: ADMIN_PASSWORD_HASH not set. Default admin password is 'admin123'. "
                  "Set ADMIN_PASSWORD_HASH in .env and restart.")
            db.add(models.AdminNotification(kind="info", detail="Default admin password in use; change ADMIN_PASSWORD_HASH."))
        db.commit()
    finally:
        db.close()
    print("[seed] Database, KB files, centers.json and faqs.csv ready.")


if __name__ == "__main__":
    seed()

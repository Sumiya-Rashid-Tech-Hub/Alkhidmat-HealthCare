"""Center locations: load centers.json and nearest-neighbor (Haversine)."""
import json
import math
import re
from pathlib import Path

from ..core.config import get_settings

settings = get_settings()


def load_centers() -> list[dict]:
    p = Path(settings.centers_file)
    if not p.exists():
        return []
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return []


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    R = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))


def nearest(lat: float, lng: float, limit: int = 3) -> list[dict]:
    centers = load_centers()
    scored = []
    for c in centers:
        if c.get("lat") is None or c.get("lng") is None:
            continue
        d = haversine_km(lat, lng, float(c["lat"]), float(c["lng"]))
        scored.append((d, c))
    scored.sort(key=lambda x: x[0])
    return [{**c, "distance_km": round(d, 1)} for d, c in scored[:limit]]


def find_by_city_or_area(query: str) -> list[dict]:
    q = query.lower()
    out = []
    tokens = [t for t in re.findall(r"[a-zA-Z']+", q) if len(t) >= 4]
    for c in load_centers():
        hay = f"{c.get('name','')} {c.get('city','')} {c.get('address','')}".lower()
        city = (c.get("city") or "").strip().lower()
        matched = False
        # exact city-name substring (skip empty)
        if city and city in q:
            matched = True
        # token match with word boundaries (handles plurals via stem)
        if not matched:
            for t in tokens:
                stem = t[:-1] if t.endswith("s") else t
                if re.search(rf"\b{re.escape(stem)}", hay):
                    matched = True
                    break
        if matched:
            out.append(c)
    return out


def is_location_query(query: str) -> bool:
    keywords = ["center", "centre", "campus", "location", "where", "address",
                "hospital", "clinic", "office", "branch", "city", "near", "nearest", "find"]
    q = query.lower()
    return any(k in q for k in keywords)

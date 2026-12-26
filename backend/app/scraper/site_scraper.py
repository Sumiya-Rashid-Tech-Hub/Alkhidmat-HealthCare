"""Full-site scraper: fetches seed URLs (+ discovered health subpages), extracts
structured data — services, logo/images, videos, events, contacts, locations —
and persists it to the DB (scraped_pages), KB markdown files, and centers.json."""
import json
import re
import time
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from ..core.config import get_settings
from ..db.database import SessionLocal
from ..db import models

settings = get_settings()

SEED_URLS = [
    "https://ahf.com.pk/",
    "https://alkhidmat.org/donations/area-of-work/health",
    "https://alkhidmat.com/programs/health-services",
    "https://alkhidmat.org/about-us/latest/blog/a-complete-description-of-alkhidmat-health-program",
    "https://alkhidmat.com/",
]

UA = {"User-Agent": "Mozilla/5.0 (Windows/Dell; AlkhidmatKB-Bot/1.0)"}
PHONE_RE = re.compile(r"(?:\+92|0092|0)?3\d{2}[-\s]?\d{7}|\+92-\d{2,3}-\d{6,8}|\b0\d{2,4}[-\s]?\d{6,8}\b")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
SKIP_TAGS = {"script", "style", "noscript", "svg", "iframe", "form"}
EVENT_RE = re.compile(r"\b(event|webinar|camp|drive|campaign|fair|exhibition|walk|marathon)\b", re.I)
LOCATION_RE = re.compile(r"\b(center|centre|campus|office|branch|hospital|clinic|address|location)\b", re.I)
VIDEO_HOSTS = ("youtube.com", "youtu.be", "vimeo.com", "facebook.com/.*video", "dailymotion.com")


def _slug(url: str) -> str:
    p = urlparse(url).path.strip("/").replace("/", "-")
    return re.sub(r"[^a-zA-Z0-9\-]", "", p)[:80] or "home"


def fetch(url: str, timeout: float = 25.0) -> dict | None:
    try:
        r = httpx.get(url, timeout=timeout, follow_redirects=True, headers=UA)
        if r.status_code != 200 or "html" not in r.headers.get("content-type", ""):
            return None
        return {"url": str(r.url), "html": r.text}
    except Exception:
        return None


def extract_structured(url: str, html: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    for t in soup(SKIP_TAGS):
        t.decompose()

    title = soup.title.string.strip() if soup.title and soup.title.string else ""
    meta_desc = ""
    md = soup.find("meta", attrs={"name": "description"}) or soup.find("meta", attrs={"property": "og:description"})
    if md and md.get("content"):
        meta_desc = md["content"].strip()
    og_image = ""
    og = soup.find("meta", attrs={"property": "og:image"})
    if og and og.get("content"):
        og_image = og["content"].strip()

    base = url
    # logo: img whose src/alt/class mentions logo, else og:image, else first large img
    logo = ""
    for img in soup.find_all("img"):
        hay = " ".join([img.get("src", ""), img.get("alt", ""), " ".join(img.get("class", []))]).lower()
        if "logo" in hay and img.get("src"):
            logo = urljoin(base, img["src"]); break
    if not logo:
        logo = og_image or ""

    images, videos = [], []
    for img in soup.find_all("img"):
        src = img.get("src") or img.get("data-src") or ""
        if src and not src.startswith("data:"):
            u = urljoin(base, src)
            if u not in images:
                images.append(u)
    for a in soup.find_all("a", href=True):
        href = urljoin(base, a["href"])
        if any(re.search(h, href.lower()) for h in VIDEO_HOSTS) or re.search(r"\.(mp4|webm|m3u8)(\?|$)", href, re.I):
            if href not in videos:
                videos.append(href)
    for v in soup.find_all("video"):
        src = v.get("src") or (v.find("source") or {}).get("src")
        if src:
            u = urljoin(base, src)
            if u not in videos:
                videos.append(u)

    text = re.sub(r"\n{3,}", "\n\n", soup.get_text("\n", strip=True))

    phones = sorted(set(PHONE_RE.findall(text)))[:20]
    emails = sorted(set(EMAIL_RE.findall(text)))[:10]
    addresses = []
    for line in text.split("\n"):
        l = line.strip()
        if 15 < len(l) < 200 and LOCATION_RE.search(l) and not EVENT_RE.search(l):
            if l not in addresses:
                addresses.append(l)
    addresses = addresses[:15]

    # events/campaigns: headings or bold lines mentioning events/camps
    events = []
    for tag in soup.find_all(["h1", "h2", "h3", "h4", "h5", "strong", "b"]):
        t = tag.get_text(" ", strip=True)
        if 10 < len(t) < 160 and EVENT_RE.search(t) and t not in events:
            events.append(t)
    events = events[:15]

    # services: headings under programs/services sections — keep all h2/h3 as candidate service names
    services = []
    for tag in soup.find_all(["h2", "h3"]):
        t = tag.get_text(" ", strip=True)
        if 5 < len(t) < 120 and t.lower() not in ("contact us", "follow us", "quick links"):
            if t not in services:
                services.append(t)
    services = services[:25]

    # internal links worth following for health content
    links = []
    for a in soup.find_all("a", href=True):
        href = urljoin(base, a["href"])
        if urlparse(href).netloc == urlparse(base).netloc and href not in links:
            links.append(href)

    return {
        "url": url, "final_url": base, "slug": _slug(url),
        "title": title, "meta_description": meta_desc,
        "logo": logo, "images": images[:60], "videos": videos[:30],
        "phones": phones, "emails": emails, "addresses": addresses,
        "events": events, "services_headings": services,
        "text": text[:30000], "links": links[:150],
    }


def to_markdown(data: dict) -> str:
    """Convert structured page data into clean KB markdown."""
    lines = [f"# {data['title'] or data['slug']}", ""]
    if data["meta_description"]:
        lines += [data["meta_description"], ""]
    if data["services_headings"]:
        lines.append("## Services / Programs")
        lines += [f"- {s}" for s in data["services_headings"]]
        lines.append("")
    if data["events"]:
        lines.append("## Events & Campaigns")
        lines += [f"- {e}" for e in data["events"]]
        lines.append("")
    if data["phones"] or data["emails"] or data["addresses"]:
        lines.append("## Contact & Locations")
        lines += [f"- Phone: {p}" for p in data["phones"]]
        lines += [f"- Email: {e}" for e in data["emails"]]
        lines += [f"- {a}" for a in data["addresses"]]
        lines.append("")
    if data["images"]:
        lines.append("## Images")
        lines += [f"![image]({u})" for u in data["images"][:12]]
        lines.append("")
    if data["logo"]:
        lines.append(f"Logo: {data['logo']}")
        lines.append("")
    if data["videos"]:
        lines.append("## Videos")
        lines += [f"- {v}" for v in data["videos"][:10]]
        lines.append("")
    lines.append("## Page Content")
    lines.append(data["text"][:12000])
    return "\n".join(lines)


def discover_subpages(data: dict, max_extra: int = 6) -> list[str]:
    """Pick relevant internal links (health/programs/events/contact) to scrape too."""
    wanted = re.compile(r"(health|program|service|event|camp|contact|about|donat|center|centre|location|blog)", re.I)
    out = []
    for l in data["links"]:
        if wanted.search(l) and l != data["final_url"] and l not in out:
            out.append(l)
        if len(out) >= max_extra:
            break
    return out


def run_scrape(extra_urls: list[str] | None = None, follow_subpages: bool = True) -> dict:
    from ..db.database import init_db
    init_db()
    settings = get_settings()
    kb = settings.kb_path
    out_dir = settings.data_path / "scraped"
    out_dir.mkdir(parents=True, exist_ok=True)

    urls = list(SEED_URLS) + [u for u in (extra_urls or []) if u not in SEED_URLS]
    scraped: list[dict] = []
    all_links: list[str] = []

    # first pass: seeds
    for url in urls:
        page = fetch(url)
        if not page:
            continue
        data = extract_structured(url, page["html"])
        scraped.append(data)
        all_links.extend(discover_subpages(data))
        time.sleep(0.3)

    # second pass: discovered relevant subpages (dedup, cap)
    seen = {s["final_url"] for s in scraped}
    extra = []
    for l in all_links:
        if l not in seen and l not in extra:
            extra.append(l)
        if len(extra) >= 12:
            break
    for url in extra:
        if not follow_subpages:
            break
        page = fetch(url)
        if not page:
            continue
        data = extract_structured(url, page["html"])
        scraped.append(data)
        seen.add(data["final_url"])
        time.sleep(0.3)

    # persist: KB markdown per page
    for d in scraped:
        (kb / f"page-{d['slug']}.md").write_text(to_markdown(d), encoding="utf-8")
        (out_dir / f"{d['slug']}.json").write_text(
            json.dumps({k: v for k, v in d.items() if k != "text"}, ensure_ascii=False, indent=2),
            encoding="utf-8")

    # merge discovered addresses into centers.json (only plausible location lines)
    _merge_centers(scraped)

    # persist structured payloads to DB
    db = SessionLocal()
    try:
        for d in scraped:
            payload = json.dumps(d, ensure_ascii=False)
            row = db.query(models.ScrapedPage).filter_by(url=d["final_url"]).first()
            if row:
                row.payload = payload
                row.title = d["title"]
                row.slug = d["slug"]
            else:
                db.add(models.ScrapedPage(url=d["final_url"], slug=d["slug"],
                                          title=d["title"], payload=payload))
        db.commit()
    finally:
        db.close()

    summary = {
        "pages": len(scraped),
        "urls": [s["final_url"] for s in scraped],
        "total_images": sum(len(s["images"]) for s in scraped),
        "total_videos": sum(len(s["videos"]) for s in scraped),
        "total_events": sum(len(s["events"]) for s in scraped),
        "total_addresses": sum(len(s["addresses"]) for s in scraped),
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def _merge_centers(scraped: list[dict]):
    """Add scraped address lines that look like real centers (contain city-ish keywords)."""
    centers_path = Path(settings.centers_file)
    try:
        centers = json.loads(centers_path.read_text(encoding="utf-8")) if centers_path.exists() else []
    except Exception:
        centers = []
    existing = {c.get("address", "").lower() for c in centers}
    city_re = re.compile(r"(karachi|lahore|islamabad|rawalpindi|peshawar|quetta|multan|hyderabad|sialkot|faisalabad|gujranwala|sargodha|bahawalpur|quetta|gwadar|skardu|gilgit|jhang|sheikhupura|okara|sahiwal|vehari|dadu|larkana|sukkur|dera|bannu|d.i\.\s*khan|abbottabad|mansehra|swat|mingora|dera|sibi|khuzdar|turbat|panjgur|lahji|washuk)", re.I)
    added = 0
    for d in scraped:
        for addr in d.get("addresses", []):
            if city_re.search(addr) and addr.lower() not in existing and len(addr) < 160:
                centers.append({
                    "name": f"Alkhidmat Center — {addr[:60]}",
                    "city": "",
                    "address": addr,
                    "phone": d["phones"][0] if d.get("phones") else "",
                    "hours": "", "lat": None, "lng": None,
                    "source": d["final_url"],
                })
                existing.add(addr.lower())
                added += 1
                if added >= 25:
                    break
        if added >= 25:
            break
    centers_path.parent.mkdir(parents=True, exist_ok=True)
    centers_path.write_text(json.dumps(centers, indent=2, ensure_ascii=False), encoding="utf-8")

"""Web scraper: fetch pages, extract clean text, video/image URLs, center-like data."""
import re
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

_SKIP = {"script", "style", "noscript", "svg", "iframe", "form", "header", "footer", "nav"}
_VIDEO_HOSTS = ("youtube.com", "youtu.be", "vimeo.com", "dailymotion.com")


def fetch_page(url: str, timeout: float = 20.0) -> dict:
    """Returns {url, title, text, images, videos, links}."""
    resp = httpx.get(url, timeout=timeout, follow_redirects=True,
                     headers={"User-Agent": "AlkhidmatBot/1.0 (+knowledge-base)"})
    resp.raise_for_status()
    ctype = resp.headers.get("content-type", "")
    if "html" not in ctype and "text" not in ctype:
        return {"url": url, "title": "", "text": "", "images": [], "videos": [], "links": []}
    soup = BeautifulSoup(resp.text, "lxml")
    for tag in soup(_SKIP):
        tag.decompose()
    title = soup.title.string.strip() if soup.title and soup.title.string else ""
    text = re.sub(r"\n{3,}", "\n\n", soup.get_text("\n", strip=True))
    base = resp.url
    images = [urljoin(base, img["src"]) for img in soup.find_all("img") if img.get("src")]
    videos = []
    for a in soup.find_all("a", href=True):
        href = urljoin(base, a["href"])
        if any(h in href.lower() for h in _VIDEO_HOSTS) or re.search(r"\.(mp4|webm|m3u8)(\?|$)", href, re.I):
            videos.append(href)
    for v in soup.find_all("video"):
        src = v.get("src") or (v.find("source") or {}).get("src")
        if src:
            videos.append(urljoin(base, src))
    links = [urljoin(base, a["href"]) for a in soup.find_all("a", href=True)]
    return {"url": str(resp.url), "title": title, "text": text[:20000],
            "images": images[:50], "videos": list(dict.fromkeys(videos))[:20],
            "links": links[:200]}


def diff_against_kb(page: dict, existing_texts: dict[str, str]) -> dict:
    """Naive meaningful-diff: return page content sections not covered by existing KB.

    existing_texts: {filename: content}. Returns {new_facts: [...], matched_files: [...]}.
    """
    text = page.get("text", "")
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if len(s.strip()) > 40]
    existing_blob = "\n".join(existing_texts.values()).lower()
    new_facts = []
    for s in sentences[:400]:
        key = s[:80].lower()
        if key and key not in existing_blob:
            # crude novelty check: skip nav-like fragments
            if not re.match(r"^(home|menu|login|sign|search|copyright|all rights)", s.lower()):
                new_facts.append(s)
    matched = [name for name, content in existing_texts.items()
               if any(tok in content.lower() for tok in re.findall(r"[A-Za-z]{6,}", page.get("title", ""))[:5])]
    return {"url": page["url"], "title": page.get("title", ""),
            "new_facts": new_facts[:60], "matched_files": matched,
            "images": page.get("images", []), "videos": page.get("videos", [])}

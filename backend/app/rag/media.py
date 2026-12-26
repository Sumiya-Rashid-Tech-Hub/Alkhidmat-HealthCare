"""Extract image/video URLs and metadata from KB markdown files."""
import re
from pathlib import Path

_IMG_RE = re.compile(r"!\[[^\]]*\]\((https?://[^)\s]+)[^)]*\)")
_LINK_RE = re.compile(r"(?<!!)\[[^\]]*\]\((https?://[^)\s]+)[^)]*\)")
_VIDEO_EXT = (".mp4", ".webm", ".mov", ".m3u8", ".youtube.com", ".youtu.be", "vimeo.com")


def extract_media(kb_dir: Path | None = None) -> dict[str, dict]:
    """Returns {source_file: {images: [...], videos: [...]}}"""
    from ..core.config import get_settings
    kb_dir = kb_dir or get_settings().kb_path
    out: dict[str, dict] = {}
    for f in sorted(kb_dir.glob("*.md")):
        text = f.read_text(encoding="utf-8")
        images = _IMG_RE.findall(text)
        videos = []
        for url in _LINK_RE.findall(text):
            if any(v in url.lower() for v in _VIDEO_EXT):
                videos.append(url)
        # bare video URLs
        for m in re.findall(r"https?://[^\s)\]]+", text):
            if any(v in m.lower() for v in (".mp4", ".webm", ".m3u8", "youtube.com/watch", "youtu.be/")):
                if m not in videos:
                    videos.append(m)
        if images or videos:
            out[f.name] = {"images": images, "videos": videos}
    return out


def media_for_sources(sources: list[str]) -> dict:
    media = extract_media()
    return {s: media[s] for s in sources if s in media}

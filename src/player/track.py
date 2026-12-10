"""Pleyer uchun umumiy turlar va yordamchilar."""
from __future__ import annotations

import re
import time
import urllib.parse
from dataclasses import dataclass, field

EXPIRY_MARGIN = 15 * 60
DEFAULT_TTL = 5 * 60 * 60

KIND_DEFAULT = "default"
KIND_LIVE = "live"
KIND_DIRECT = "direct"
KIND_LOCAL = "local"

YT_URL_RE = re.compile(
    r"(?:youtube\.com/(?:watch\?|shorts/|live/)|youtu\.be/|music\.youtube\.com/watch\?)",
    re.I,
)


@dataclass
class Entry:
    """Ro'yxatdagi bitta trek (hali oqim havolasisiz).

    service: yt | vk | yam | url — qaysi provayder ochadi
    id:      provayder ichidagi kalit (YouTube video ID, Yandex track ID ...)
    url:     sahifa havolasi (YouTube) yoki to'g'ridan-to'g'ri oqim / fayl yo'li
    """
    service: str = "yt"
    id: str = ""
    title: str = ""
    duration: float = 0.0
    url: str = ""
    kind: str = KIND_DEFAULT

    @property
    def key(self) -> str:
        return f"{self.service}:{self.id or self.url}"

    def to_dict(self) -> dict:
        return {"service": self.service, "id": self.id, "title": self.title,
                "duration": self.duration, "url": self.url, "kind": self.kind}

    @classmethod
    def from_dict(cls, d: dict) -> "Entry | None":
        service = str(d.get("service") or "yt")
        eid = str(d.get("id") or "")
        url = str(d.get("url") or "")
        if service == "yt" and eid and not url:
            url = f"https://www.youtube.com/watch?v={eid}"
        if not (eid or url):
            return None
        return cls(service=service, id=eid, title=str(d.get("title") or ""),
                   duration=float(d.get("duration") or 0.0), url=url,
                   kind=str(d.get("kind") or KIND_DEFAULT))


def yt_entry(video_id: str, title: str = "", duration: float = 0.0) -> Entry:
    return Entry(service="yt", id=video_id, title=title, duration=duration,
                 url=f"https://www.youtube.com/watch?v={video_id}")


@dataclass
class Stream:
    """Ijro uchun tayyor oqim."""
    url: str
    headers: dict = field(default_factory=dict)
    title: str = ""
    duration: float = 0.0
    expires_at: float = 0.0
    client: str = ""
    kind: str = KIND_DEFAULT

    def fresh(self) -> bool:
        return not self.expires_at or time.time() < self.expires_at - EXPIRY_MARGIN


@dataclass
class Track:
    title: str = ""
    url: str = ""
    state: str = "stopped"
    position: float = 0.0
    duration: float = 0.0
    requested_by: str = ""
    extra: dict = field(default_factory=dict)


def clean_watch_url(url: str) -> str:
    """Havoladan faqat video ID ni olib, toza watch URL qaytaradi.

    Qidiruv natijalari `&list=RD...&start_radio=1` bilan keladi — bu qo'shiq
    tugagach YouTube radio aralashmasini davom ettiradi. Bizga bitta trek kerak.
    """
    parts = urllib.parse.urlsplit(url if url.startswith("http") else "https://" + url)
    vid = ""
    if "youtu.be" in parts.netloc:
        vid = parts.path.strip("/").split("/")[0]
    else:
        query = urllib.parse.parse_qs(parts.query)
        vid = (query.get("v") or [""])[0]
        if not vid:
            for marker in ("/shorts/", "/live/", "/embed/"):
                if marker in parts.path:
                    vid = parts.path.split(marker, 1)[1].split("/")[0]
                    break
    vid = vid.split("&")[0].strip()
    if vid:
        return f"https://www.youtube.com/watch?v={vid}"
    return url


def _fmt_time(seconds: float) -> str:
    try:
        seconds = max(0, int(seconds))
    except (ValueError, TypeError, OverflowError):
        return "?"
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"

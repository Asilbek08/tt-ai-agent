"""Radio kutubxonasi: `data/radio` papkasidagi .m3u / .m3u8 fayllar.

Har bir fayl — bitta radio (ichida bir nechta #EXTINF bo'lsa, har biri alohida
radio). Radio nomi fayl nomidan olinadi ("003 HIT FM.m3u8" -> "HIT FM"),
#EXTINF dagi chastota (FM 90.8) nomga qo'shiladi. Fayl nomi buzilgan
(noma'lum kodirovka) bo'lsa — #EXTINF dagi nom ishlatiladi.

Yangi radio qo'shish:
  - papkaga .m3u8 fayl tashlash (bot o'zi qayta o'qiydi, qayta ishga tushirish shart emas)
  - yoki admin buyrug'i: ra NOM HAVOLA  (o'chirish: rd NOM|RAQAM)

Havolalar foydalanuvchiga hech qachon ko'rsatilmaydi.
"""
from __future__ import annotations

import os
import re
import threading
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

from ..logger import get_logger
from .errors import N_, PlayerError
from .track import KIND_DIRECT, Entry

log = get_logger("player.radio")

PLAYLIST_EXT = (".m3u", ".m3u8")
ALLOWED_SCHEMES = ("http", "https", "rtmp", "rtsp", "rtmps", "mms")
_FREQ_RE = re.compile(r"(?:FM\s*)?(\d{2,3}[.,]\d{1,2})\s*$", re.I)
_NUM_PREFIX_RE = re.compile(r"^\s*\d+[\s._-]+")
_APOS = str.maketrans("", "", "'ʻʼ’‘`´")
_CYR = dict(zip(
    "абвгдеёжзийклмнопрстуфхцчшщъыьэюяўқғҳ",
    ["a", "b", "v", "g", "d", "e", "yo", "j", "z", "i", "y", "k", "l", "m", "n", "o",
     "p", "r", "s", "t", "u", "f", "x", "ts", "ch", "sh", "sh", "", "i", "", "e", "yu",
     "ya", "o", "q", "g", "h"]))
_STOP = {"fm", "radio", "radiosi", "radiosini", "radiyo", "радио", "фм", "qoy", "yoq"}


def normalize(text: str) -> str:
    text = text.lower().translate(_APOS)
    text = "".join(_CYR.get(ch, ch) for ch in text)
    text = re.sub(r"[^\w.]+", " ", text).replace("_", " ")
    return " ".join(text.split())


def _tokens(text: str) -> list[str]:
    return [t for t in normalize(text).split() if t not in _STOP]


@dataclass
class Station:
    key: str
    title: str
    url: str
    path: str

    def entry(self) -> Entry:
        return Entry(service="radio", id=self.key, title=self.title, url=self.url,
                     kind=KIND_DIRECT)


def _parse_file(path: Path) -> list[Station]:
    try:
        text = path.read_bytes().decode("utf-8-sig", errors="replace")
    except OSError as exc:
        log.warning("radio fayli o'qilmadi %s: %s", path.name, exc)
        return []
    items: list[tuple[str, str]] = []
    pending = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.upper().startswith("#EXTINF"):
            pending = line.split(",", 1)[1].strip() if "," in line else ""
        elif line.startswith("#"):
            continue
        else:
            items.append((pending, line))
            pending = ""
    stem = _NUM_PREFIX_RE.sub("", path.stem).strip()
    stations = []
    for i, (extinf, url) in enumerate(items):
        if urllib.parse.urlsplit(url).scheme.lower() not in ALLOWED_SCHEMES:
            continue
        m = _FREQ_RE.search(extinf)
        freq = m.group(1).replace(",", ".") if m else ""
        ext_name = " ".join(_FREQ_RE.sub("", extinf).split())
        if len(items) == 1 and stem and "�" not in stem:
            name = stem
        else:
            name = ext_name or stem
        name = name or f"Radio {i + 1}"
        title = f"{name} {freq}" if freq and freq not in name else name
        key = path.name if len(items) == 1 else f"{path.name}#{i + 1}"
        stations.append(Station(key=key, title=title, url=url, path=str(path)))
    return stations


class RadioLibrary:
    def __init__(self, directory: Path):
        self.dir = directory
        self._lock = threading.Lock()
        self._stamp: tuple | None = None
        self._stations: list[Station] = []


    def _scan_stamp(self) -> tuple:
        try:
            files = sorted((e.name, e.stat().st_mtime_ns) for e in os.scandir(self.dir)
                           if e.is_file() and e.name.lower().endswith(PLAYLIST_EXT))
        except FileNotFoundError:
            files = []
        return tuple(files)

    def stations(self) -> list[Station]:
        """Papka o'zgargan bo'lsa qayta o'qiydi (yangi fayllar darhol ko'rinadi)."""
        with self._lock:
            stamp = self._scan_stamp()
            if stamp != self._stamp:
                result: list[Station] = []
                for name, _mtime in stamp:
                    result.extend(_parse_file(self.dir / name))
                self._stations = result
                self._stamp = stamp
                log.info("radio kutubxonasi: %d ta radio (%s)", len(result), self.dir)
            return list(self._stations)

    def titles(self) -> list[str]:
        return [s.title for s in self.stations()]

    def by_key(self, key: str) -> Station | None:
        return next((s for s in self.stations() if s.key == key), None)


    def find(self, query: str) -> list[Station]:
        """Nom, nom bo'lagi yoki chastota bo'yicha; eng mosi birinchi."""
        stations = self.stations()
        q = normalize(query)
        qt = _tokens(query)
        if not q:
            return []
        scored = []
        for idx, s in enumerate(stations):
            n = normalize(s.title)
            nt = _tokens(s.title)
            core = [t for t in nt if not re.fullmatch(r"\d+\.\d+", t)]
            if q == n:
                score = 100
            elif qt and qt == core:
                score = 95
            elif qt and qt == nt[:len(qt)]:
                score = 80
            elif qt and all(t in nt for t in qt):
                score = 60
            elif qt and all(any(w.startswith(t) for w in nt) for t in qt):
                score = 50
            elif len(q) >= 3 and q in n:
                score = 40
            else:
                continue
            scored.append((-score, idx, s))
        if not scored and q.isdigit() and 1 <= int(q) <= len(stations):
            return [stations[int(q) - 1]]
        return [s for _sc, _i, s in sorted(scored)]


    def add(self, name: str, url: str) -> str:
        name = " ".join(name.split())
        url = url.strip()
        if not name or urllib.parse.urlsplit(url).scheme.lower() not in ALLOWED_SCHEMES:
            raise PlayerError(N_("Incorrect protocol"))
        if any(normalize(s.title) == normalize(name) for s in self.stations()):
            raise PlayerError(N_("This radio is already in the list: {}"), name)
        safe = re.sub(r'[\\/:*?"<>|\r\n]+', " ", name).strip()[:80]
        self.dir.mkdir(parents=True, exist_ok=True)
        numbers = [int(m.group(0)) for p in self.dir.iterdir()
                   if (m := re.match(r"\d+", p.name))]
        path = self.dir / f"{(max(numbers) + 1) if numbers else 1:03d} {safe}.m3u8"
        path.write_text(f"#EXTM3U\n#EXTINF:-1,{name}\n{url}\n", encoding="utf-8")
        log.info("radio qo'shildi: %s (%s)", name, path.name)
        return name

    def remove(self, query: str) -> str:
        stations = self.stations()
        q = query.strip()
        target = None
        if q.isdigit() and 1 <= int(q) <= len(stations):
            target = stations[int(q) - 1]
        else:
            exact = [s for s in stations if normalize(s.title) == normalize(q)]
            found = exact or self.find(q)
            if len(found) > 1 and not exact:
                raise PlayerError(N_("Several radios match, be more precise: {}"),
                                  ", ".join(s.title for s in found[:8]))
            target = found[0] if found else None
        if target is None:
            raise PlayerError(N_("This radio is not in the list: {}"), query)
        siblings = [s for s in stations if s.path == target.path]
        if len(siblings) > 1:
            raise PlayerError(N_("This radio is in a shared playlist file, remove it "
                                 "on the server: {}"), os.path.basename(target.path))
        os.remove(target.path)
        log.info("radio o'chirildi: %s (%s)", target.title, os.path.basename(target.path))
        return target.title

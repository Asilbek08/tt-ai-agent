"""Oxirgi ijro etilganlar va sevimlilar (TTMediaBot dagi `r` va `f`).

JSON faylda saqlanadi; faqat pleyer jarayoni ichida ishlatiladi.
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

from ..logger import get_logger
from .errors import N_, PlayerError
from .track import Entry

log = get_logger("player.library")

MAX_RECENTS = 30
MAX_FAVORITES = 100


def _to_dict(e: Entry) -> dict:
    return e.to_dict()


def _from_dict(d: dict) -> Entry | None:
    return Entry.from_dict(d)


def _copy(e: Entry) -> Entry:
    return Entry(**e.to_dict())


class Library:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        self.recents: list[Entry] = []
        self.favorites: dict[str, list[Entry]] = {}
        self._load()


    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except Exception as exc:
            log.warning("kutubxona fayli o'qilmadi (%s): %s", self.path, exc)
            return
        self.recents = [e for e in map(_from_dict, data.get("recents", [])) if e]
        for user, items in (data.get("favorites") or {}).items():
            self.favorites[user] = [e for e in map(_from_dict, items) if e]

    def _save(self) -> None:
        data = {
            "recents": [_to_dict(e) for e in self.recents],
            "favorites": {u: [_to_dict(e) for e in lst] for u, lst in self.favorites.items()},
        }
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, self.path)
        except Exception as exc:
            log.warning("kutubxona saqlanmadi: %s", exc)


    def add_recent(self, entry: Entry) -> None:
        with self._lock:
            self.recents = [e for e in self.recents if e.key != entry.key]
            self.recents.insert(0, _copy(entry))
            del self.recents[MAX_RECENTS:]
            self._save()


    def fav_list(self, user: str) -> list[Entry]:
        return list(self.favorites.get(user, []))

    def fav_add(self, user: str, entry: Entry) -> bool:
        with self._lock:
            lst = self.favorites.setdefault(user, [])
            if any(e.key == entry.key for e in lst):
                return False
            lst.append(_copy(entry))
            del lst[:-MAX_FAVORITES]
            self._save()
            return True

    def fav_remove(self, user: str, index: int) -> Entry:
        with self._lock:
            lst = self.favorites.get(user, [])
            if not 0 <= index < len(lst):
                raise PlayerError(N_("Out of list"))
            entry = lst.pop(index)
            if not lst:
                self.favorites.pop(user, None)
            self._save()
            return entry

    def fav_remove_key(self, user: str, key: str) -> Entry | None:
        lst = self.favorites.get(user, [])
        for i, e in enumerate(lst):
            if e.key == key:
                return self.fav_remove(user, i)
        return None

    def clear(self, what: str = "") -> None:
        """/cc: r — oxirgilar, f — sevimlilar, bo'sh — hammasi."""
        with self._lock:
            if what in ("", "r"):
                self.recents.clear()
            if what in ("", "f"):
                self.favorites.clear()
            self._save()

"""Foydalanuvchi hodisa ishlovchilari (TTMediaBot: event_handlers.py, `eh` buyrug'i).

Admin o'z serverida `event_handlers.py` faylini yozadi; unda
`on_<hodisa>(bot, ...)` funksiyalari bo'lsa, hodisa yuz berganda chaqiriladi.
Namuna: `event_handlers.example.py`. Yoqish: `.env` da BOT_EVENT_HANDLERS=true
yoki admin `/eh` buyrug'i.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any

from .logger import get_logger

log = get_logger("events")


class EventHandlers:
    def __init__(self, root: Path, file_name: str):
        self.path = Path(file_name)
        if not self.path.is_absolute():
            self.path = root / self.path
        self.module: ModuleType | None = None

    def load(self) -> bool:
        self.module = None
        target = self.path / "__init__.py" if self.path.is_dir() else self.path
        if not target.is_file() or target.suffix != ".py":
            log.warning("hodisa ishlovchilari fayli topilmadi: %s", self.path)
            return False
        try:
            spec = importlib.util.spec_from_file_location("tt_event_handlers", target)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        except Exception:
            log.exception("hodisa ishlovchilari yuklanmadi: %s", target)
            return False
        self.module = module
        names = [n for n in dir(module) if n.startswith("on_")]
        log.info("hodisa ishlovchilari yuklandi: %s", ", ".join(names) or "yo'q")
        return True

    def unload(self) -> None:
        self.module = None

    def dispatch(self, event: str, *args: Any) -> None:
        fn = getattr(self.module, f"on_{event}", None) if self.module else None
        if fn is None:
            return
        try:
            fn(*args)
        except Exception:
            log.exception("on_%s ishlovchisi xatosi", event)

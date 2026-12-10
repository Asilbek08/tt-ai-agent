"""AI xabarlari navbati.

Har bir suhbat (shaxsiy yozishma yoki kanal) o'z navbatiga ega:
  - bitta suhbatdagi xabarlar tartib bilan, birma-bir javob oladi (tarix
    aralashmaydi);
  - turli suhbatlar parallel ishlaydi (umumiy ishchilar soni cheklangan);
  - suhbat band paytida bir odam ketma-ket yozgan xabarlari bitta so'rovga
    birlashtiriladi — Gemini ga ortiqcha so'rov ketmaydi;
  - navbat juda uzayib ketsa eng eski xabarlar tashlanadi (bot ortda qolmaydi).
"""
from __future__ import annotations

import threading
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from ..logger import get_logger

log = get_logger("ai.dispatcher")

Handler = Callable[[str, list[tuple[Any, str]]], None]


class ChatDispatcher:
    def __init__(self, handler: Handler, workers: int = 6, max_pending: int = 8):
        self.handler = handler
        self.max_pending = max(1, max_pending)
        self._pool = ThreadPoolExecutor(max_workers=max(1, workers),
                                        thread_name_prefix="ai")
        self._lock = threading.Lock()
        self._pending: dict[str, deque] = {}
        self._active: set[str] = set()

    def submit(self, key: str, ctx: Any, text: str) -> None:
        with self._lock:
            q = self._pending.setdefault(key, deque())
            q.append((ctx, text))
            while len(q) > self.max_pending:
                dropped = q.popleft()
                log.warning("AI navbati to'ldi (%s): eski xabar tashlandi: %.60s",
                            key, dropped[1])
            if key in self._active:
                return
            self._active.add(key)
        self._pool.submit(self._drain, key)

    def _drain(self, key: str) -> None:
        while True:
            with self._lock:
                q = self._pending.get(key)
                if not q:
                    self._pending.pop(key, None)
                    self._active.discard(key)
                    return
                items = list(q)
                q.clear()
            try:
                self.handler(key, items)
            except Exception:
                log.exception("AI ishlovchisi xatosi (%s)", key)

    def pending(self) -> int:
        with self._lock:
            return sum(len(q) for q in self._pending.values())

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)

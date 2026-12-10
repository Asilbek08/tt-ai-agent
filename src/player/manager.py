"""Pleyerni boshqarish: istalgan ipdan chaqirish mumkin, holat kuzatiladi.

Pleyerning o'zi (libmpv + yt-dlp + provayderlar) alohida jarayonda (proc.py).
Bu yerdagi ip faqat holatni kuzatadi: trek yoki holat o'zgarsa bot uzatishni
yoqadi/o'chiradi va TeamTalk statusini yangilaydi (TTMediaBot: TTPlayerConnector).
"""
from __future__ import annotations

import importlib
import threading
from typing import Any, Callable

from ..config import Config
from ..logger import get_logger
from .errors import N_, PlayerError
from .track import Track

log = get_logger("player.manager")

_TICK_SECONDS = 1.0


def make_player(cfg: Config):
    """libmpv + yt-dlp pleyeri, alohida jarayonda.

    libmpv topilmasa (Linux: `libmpv2` paketi, Windows: `mpv-2.dll`)
    tushunarli xato bilan to'xtaydi.
    """
    try:
        importlib.import_module("mpv")
    except (ImportError, OSError) as exc:
        raise RuntimeError(
            "libmpv topilmadi. Linux: apt install libmpv2; "
            "Windows: mpv-2.dll ni loyiha papkasiga qo'ying"
        ) from exc
    from .proc import MpvProcessPlayer

    return MpvProcessPlayer(cfg)


class PlayerManager(threading.Thread):
    """`on_status_change(Track)` — holat yoki trek o'zgarganda."""

    def __init__(self, cfg: Config,
                 on_status_change: Callable[[Track], None] | None = None,
                 on_ready: Callable[[], None] | None = None):
        super().__init__(name="player", daemon=True)
        self.cfg = cfg
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._player = None
        self._last: tuple[str, str] = ("stopped", "")
        self.on_status_change = on_status_change
        self.on_ready = on_ready


    def call(self, action: str, *args, timeout: float | None = None, **kwargs) -> Any:
        """Pleyer metodini chaqiradi (bloklaydi, istalgan ipdan)."""
        if not self._ready.wait(timeout=30) or self._player is None:
            raise PlayerError(N_("The player did not start"))
        return self._player.call(action, *args, timeout=timeout, **kwargs)

    def shutdown(self) -> None:
        self._stop.set()


    def run(self) -> None:
        try:
            self._player = make_player(self.cfg)
            self._player.start()
            log.info("pleyer ipi ishga tushdi (%s)", type(self._player).__name__)
        except Exception:
            log.exception("pleyerni ishga tushirib bo'lmadi")
        self._ready.set()
        if self.on_ready is not None and self._player is not None:
            try:
                self.on_ready()
            except Exception:
                log.exception("on_ready xatosi")

        while not self._stop.wait(_TICK_SECONDS):
            self._tick()

        if self._player is not None:
            self._player.close()
        log.info("pleyer ipi tugadi")

    def _tick(self) -> None:
        """Ijro holati yoki trek o'zgarganini kuzatadi (avtomatik o'tish, radio nomi)."""
        p = self._player
        if p is None:
            return
        try:
            track = p.status()
        except Exception:
            return
        key = (track.state, track.title if track.state != "stopped" else "")
        if key == self._last:
            return
        self._last = key
        if self.on_status_change is not None:
            try:
                self.on_status_change(track)
            except Exception:
                log.exception("on_status_change xatosi")

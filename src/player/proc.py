"""MpvPlayer ni alohida jarayonda ishlatish.

libmpv TeamTalk SDK bilan bitta jarayonda yuklansa, Linux serverda ijro
boshlanishi bilan butun bot SEGV bilan yiqilardi (ikkalasi ham libpulse va
o'z audio iplarini ishlatadi). Shuning uchun mpv + yt-dlp + provayderlar
alohida bola jarayonda yashaydi, bot esa unga Pipe orqali buyruq yuboradi.

Protokol ko'p so'rovli: har bir so'rov raqam oladi va bola jarayonda
alohida ipda bajariladi. Shu sababli uzoq qidiruv paytida ham /v, /np,
pauza kabi buyruqlar darhol javob beradi.

Bola jarayon yiqilsa bot tirik qoladi: keyingi buyruqda jarayon qayta
ishga tushiriladi va oxirgi sozlamalar (ovoz, rejim, provayder) qaytariladi.
"""
from __future__ import annotations

import itertools
import multiprocessing as mp
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Any

from ..config import Config
from ..logger import get_logger
from .errors import N_, PlayerError
from .track import Track

log = get_logger("player.proc")

READY_TIMEOUT = 30
CALL_TIMEOUT = 120
QUICK_TIMEOUT = 15

REMOTE = {
    "play": CALL_TIMEOUT, "play_url": CALL_TIMEOUT, "jump": CALL_TIMEOUT,
    "select": CALL_TIMEOUT, "play_recent": CALL_TIMEOUT, "fav_play": CALL_TIMEOUT,
    "queue_add": CALL_TIMEOUT, "queue_list": QUICK_TIMEOUT, "queue_clear": QUICK_TIMEOUT,
    "queue_remove": QUICK_TIMEOUT,
    "set_pitch": QUICK_TIMEOUT, "get_pitch": QUICK_TIMEOUT,
    "output_devices": QUICK_TIMEOUT,
    "radio_list": QUICK_TIMEOUT, "radio_add": QUICK_TIMEOUT, "radio_remove": QUICK_TIMEOUT,
    "pause": QUICK_TIMEOUT, "resume": QUICK_TIMEOUT, "toggle": QUICK_TIMEOUT,
    "stop": QUICK_TIMEOUT, "seek": QUICK_TIMEOUT, "set_speed": QUICK_TIMEOUT,
    "set_volume": QUICK_TIMEOUT, "get_volume": QUICK_TIMEOUT,
    "set_mode": QUICK_TIMEOUT, "get_mode": QUICK_TIMEOUT,
    "results": QUICK_TIMEOUT, "link": QUICK_TIMEOUT, "recents": QUICK_TIMEOUT,
    "fav_list": QUICK_TIMEOUT, "fav_add": QUICK_TIMEOUT, "fav_remove": QUICK_TIMEOUT,
    "clear_cache": QUICK_TIMEOUT, "services_info": QUICK_TIMEOUT,
    "set_service": QUICK_TIMEOUT, "get_service": QUICK_TIMEOUT,
    "current_entry": QUICK_TIMEOUT, "status": QUICK_TIMEOUT, "snapshot": QUICK_TIMEOUT,
}
RESTORE = ("set_volume", "set_mode", "set_service", "set_speed", "set_pitch")


class PlayerCrashed(PlayerError):
    pass


def _child_main(cfg: Config, conn) -> None:
    from ..logger import setup_logging

    setup_logging(cfg.log_level, None)
    try:
        from .mpv_player import MpvPlayer

        player = MpvPlayer(cfg)
        player.start()
    except BaseException as exc:
        conn.send((0, "error", f"{type(exc).__name__}: {exc}"))
        return
    conn.send((0, "ready", None))

    send_lock = threading.Lock()
    pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="req")

    def reply(msg) -> None:
        with send_lock:
            try:
                conn.send(msg)
            except Exception:
                pass

    def run(rid: int, name: str, args, kwargs) -> None:
        try:
            if name not in REMOTE:
                raise PlayerError(N_("Unknown command"))
            reply((rid, "ok", getattr(player, name)(*args, **kwargs)))
        except PlayerError as exc:
            reply((rid, "err", exc))
        except Exception as exc:
            log.exception("'%s' xatosi", name)
            reply((rid, "err", PlayerError(N_("Error: {}"), str(exc)[:200])))

    while True:
        try:
            msg = conn.recv()
        except (EOFError, OSError):
            break
        if msg is None:
            break
        rid, name, args, kwargs = msg
        pool.submit(run, rid, name, args, kwargs)
    pool.shutdown(wait=False, cancel_futures=True)
    try:
        player.close()
    except Exception:
        pass


class MpvProcessPlayer:
    """MpvPlayer bilan bir xil interfeys, lekin ish bola jarayonda. Ip-xavfsiz."""

    EAGER_START = True

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self._ctx = mp.get_context("spawn")
        self._proc = None
        self._conn = None
        self._spawn_lock = threading.Lock()
        self._send_lock = threading.Lock()
        self._pending: dict[int, Future] = {}
        self._pending_lock = threading.Lock()
        self._ids = itertools.count(1)
        self._restore: dict[str, tuple] = {}


    def _alive(self) -> bool:
        return self._proc is not None and self._proc.is_alive() and self._conn is not None

    def start(self) -> None:
        with self._spawn_lock:
            if not self._alive():
                self._spawn()

    def _spawn(self) -> None:
        self._kill()
        parent, child = self._ctx.Pipe()
        proc = self._ctx.Process(
            target=_child_main, args=(self.cfg, child), name="mpv-player", daemon=True
        )
        proc.start()
        child.close()
        if not parent.poll(READY_TIMEOUT):
            proc.kill()
            raise PlayerCrashed(N_("The player did not start"))
        try:
            _rid, kind, info = parent.recv()
        except (EOFError, OSError):
            proc.join(1)
            log.error("pleyer jarayoni ishga tushishda yiqildi (kod %s)", proc.exitcode)
            raise PlayerCrashed(N_("The player did not start"))
        if kind != "ready":
            proc.join(1)
            log.error("pleyer ishga tushmadi: %s", info)
            raise PlayerCrashed(N_("The player did not start"))
        self._proc, self._conn = proc, parent
        threading.Thread(target=self._reader, args=(parent, proc), name="player-reader",
                         daemon=True).start()
        log.info("pleyer jarayoni tayyor (pid %s)", proc.pid)
        for name, args in list(self._restore.items()):
            try:
                self._send(name, args, {}).result(timeout=QUICK_TIMEOUT)
            except Exception:
                pass

    def _reader(self, conn, proc) -> None:
        while True:
            try:
                rid, kind, value = conn.recv()
            except (EOFError, OSError):
                break
            except Exception:
                log.exception("pleyer javobini o'qib bo'lmadi")
                continue
            with self._pending_lock:
                fut = self._pending.pop(rid, None)
            if fut is None:
                continue
            if kind == "ok":
                fut.set_result(value)
            else:
                fut.set_exception(value if isinstance(value, PlayerError)
                                  else PlayerError(N_("Error: {}"), str(value)))
        if proc.exitcode not in (0, None):
            log.error("pleyer jarayoni to'xtadi (kod %s)", proc.exitcode)
        with self._pending_lock:
            pending, self._pending = self._pending, {}
        for fut in pending.values():
            if not fut.done():
                fut.set_exception(PlayerCrashed(
                    N_("The player crashed and will be restarted, please try again")))

    def _kill(self) -> None:
        conn, proc = self._conn, self._proc
        self._proc = self._conn = None
        if conn is not None:
            try:
                with self._send_lock:
                    conn.send(None)
            except Exception:
                pass
            try:
                conn.close()
            except Exception:
                pass
        if proc is not None:
            proc.join(3)
            if proc.is_alive():
                proc.kill()
                proc.join(2)

    def _send(self, name: str, args: tuple, kwargs: dict) -> Future:
        fut: Future = Future()
        rid = next(self._ids)
        with self._pending_lock:
            self._pending[rid] = fut
        try:
            with self._send_lock:
                self._conn.send((rid, name, args, kwargs))
        except Exception:
            with self._pending_lock:
                self._pending.pop(rid, None)
            raise PlayerCrashed(N_("The player crashed and will be restarted, please try again"))
        return fut

    def call(self, name: str, *args, timeout: float | None = None, **kwargs) -> Any:
        if name not in REMOTE:
            raise AttributeError(name)
        with self._spawn_lock:
            if not self._alive():
                if self._proc is not None:
                    log.warning("pleyer jarayoni to'xtagan — qayta ishga tushirilmoqda")
                self._spawn()
            fut = self._send(name, args, kwargs)
        try:
            result = fut.result(timeout=timeout or REMOTE[name])
        except FutureTimeout:
            log.error("pleyer '%s' ga javob bermadi", name)
            raise PlayerError(N_("The player did not respond in time")) from None
        if name in RESTORE:
            self._restore[name] = args or (result,)
        return result

    def close(self) -> None:
        with self._spawn_lock:
            self._kill()


    def __getattr__(self, name: str):
        if name not in REMOTE:
            raise AttributeError(name)
        return lambda *a, **kw: self.call(name, *a, **kw)

    def status(self) -> Track:
        if not self._alive():
            return Track(state="stopped")
        return self.call("status")

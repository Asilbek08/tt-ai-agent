"""libmpv pleyeri: Windows va Linux da bir xil ishlaydi.

TTMediaBot (gumerov-amir, MIT) dagi Player asosida:
  - bitta doimiy mpv instansiyasi — trek almashtirish shunchaki `play(url)`;
  - trek tugaganda (`end-file`, eof) rejimga qarab keyingisi avtomatik
    qo'yiladi: st / rt / tl / rtl / rnd;
  - provayderlar: YouTube, VK, Yandex Music, to'g'ridan-to'g'ri oqim, fayl;
  - radio oqimlarida qo'shiq nomi oqim metama'lumotidan olinadi;
  - ovoz, pauza, vaqt, tezlik, seek — mpv xususiyatlari orqali;
  - ovoz mpv ning o'zidan kerakli qurilmaga chiqadi:
      Linux:   pulse/tt_sink        (null-sink, bot uning .monitor ini tinglaydi)
      Windows: wasapi/{...} Line 1  (Virtual Audio Cable)

Bu klass pleyer JARAYONI ichida yashaydi (proc.py) va buyruqlarni bir
nechta ipdan qabul qiladi. Trek almashtiruvchi amallar (`_op` qulfi bilan)
ketma-ket bajariladi; ovoz, pauza, holat kabi tezkor amallar qulf kutmaydi —
qidiruv davom etayotganda ham darhol javob beradi.

Foydalanuvchiga ko'rinadigan xatolar `PlayerError` (inglizcha msgid) —
tarjimani bot jarayoni qiladi.
"""
from __future__ import annotations

import html
import queue
import random
import threading
import time

import mpv

from ..config import Config
from ..logger import get_logger
from .errors import N_, PlayerError
from .library import Library
from .services import ServiceManager
from ..sound_devices import SoundDevice, pick
from .track import KIND_DIRECT, KIND_LIVE, KIND_LOCAL, Entry, Track, _fmt_time

log = get_logger("player.mpv")

RESOLVE_TIMEOUT = 45
START_TIMEOUT = 15
MAX_AUTO_FAILS = 3
LIST_LIMIT = 300

MODES = ("st", "rt", "tl", "rtl", "rnd")
MODE_NAMES = {
    "st": N_("Single Track"),
    "rt": N_("Repeat Track"),
    "tl": N_("Track list"),
    "rtl": N_("Repeat track list"),
    "rnd": N_("Random"),
}


class Cancelled(PlayerError):
    pass


MPV_OPTIONS = {
    "demuxer_lavf_o": "http_persistent=false",
    "demuxer_max_back_bytes": 1048576,
    "demuxer_max_bytes": 2097152,
    "video": False,
    "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "ytdl": False,
}
PITCH_LIMIT = 6.0


def output_devices(m: "mpv.MPV | None" = None) -> list[SoundDevice]:
    """TTMediaBot: Player.get_output_devices() — mpv audio-device-list."""
    own = m is None
    if own:
        m = mpv.MPV(**MPV_OPTIONS)
    try:
        return [SoundDevice(index=i, id=d.get("name", ""),
                            name=d.get("description") or d.get("name", ""))
                for i, d in enumerate(m.audio_device_list or [])]
    finally:
        if own:
            m.terminate()


class MpvPlayer:
    EAGER_START = True

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.scfg = cfg.stream
        self._volume = min(cfg.player.volume, cfg.player.max_volume)
        self._fade_lock = threading.Lock()
        self._fade_gen = 0
        self._mode = cfg.player.mode
        self._track = Track()
        self._entry: Entry | None = None
        self._op = threading.RLock()
        self._seq = 0
        self._seq_lock = threading.Lock()

        self._entries: list[Entry] = []
        self._index = 0
        self._label = ""
        self._order: list[int] = []
        self._queue: list[tuple[Entry, str]] = []
        self._queue_playing = False
        self._pitch = 0.0

        self.services = ServiceManager(cfg, cfg.player.default_service)
        self.library = Library(cfg.root / "data" / "player.json")

        self._mpv: mpv.MPV | None = None
        self._count_lock = threading.Lock()
        self._plays = 0
        self._start_files = 0
        self._loading = threading.Event()
        self._started = threading.Event()
        self._ended = threading.Event()
        self._end_error = ""
        self._gen = 0
        self._live = False
        self._advance_q: queue.Queue[int | None] = queue.Queue()
        self._advancer: threading.Thread | None = None


    def start(self) -> None:
        if self._mpv is not None:
            return
        m = mpv.MPV(
            **MPV_OPTIONS,
            idle=True,
            cache=True,
            network_timeout=15,
            volume=self._volume,
            volume_max=max(100, self.cfg.player.max_volume),
        )
        device = self._pick_device(m)
        if device:
            m["audio-device"] = device
        if self._pitch:
            self._apply_pitch(m)
        self._mpv = m

        @m.event_callback("start-file")
        def _on_start_file(_event):
            with self._count_lock:
                self._start_files += 1
                if self._start_files >= self._plays:
                    self._loading.set()

        @m.event_callback("playback-restart")
        def _on_restart(_event):
            if self._loading.is_set():
                self._started.set()

        @m.event_callback("end-file")
        def _on_end(event):
            if not self._loading.is_set():
                return
            data = getattr(event, "data", None)
            reason = getattr(data, "reason", None)
            is_eof = reason == 0 or str(reason).lower() == "eof"
            is_err = reason == 4 or str(reason).lower() == "error"
            if not (is_eof or is_err):
                return
            if is_err:
                self._end_error = str(getattr(data, "error", None) or "ijro xatosi")
            self._ended.set()
            if self._live:
                self._live = False
                self._advance_q.put(self._gen)

        @m.property_observer("metadata")
        def _on_metadata(_name, value):
            self._on_metadata(value)

        self._advancer = threading.Thread(target=self._advance_loop, name="advance",
                                          daemon=True)
        self._advancer.start()
        threading.Thread(target=self.services.initialize, name="services-init",
                         daemon=True).start()
        log.info("mpv pleyeri tayyor (%s) -> %s, rejim: %s", m.mpv_version,
                 device or "standart qurilma", self._mode)

    def _pick_device(self, m: mpv.MPV) -> str:
        """SOUND_OUTPUT_DEVICE: raqam (TTMediaBot) yoki mpv qurilma nomi."""
        value = self.cfg.sound_devices.output_device
        device = pick(output_devices(m), value)
        if device is None:
            log.error("SOUND_OUTPUT_DEVICE=%s noto'g'ri: bunday chiqish qurilmasi yo'q "
                      "(ro'yxat: python run.py devices). Avtomatik qurilma ishlatiladi.",
                      value)
            return ""
        return "" if device.id == "auto" else str(device.id)

    def output_devices(self) -> list[str]:
        """devices buyrug'i uchun: chiqish qurilmalari (TTMediaBot ko'rinishida)."""
        m = self._ensure()
        try:
            current = str(m["audio-device"])
        except Exception:
            current = ""
        return [f"{d.index}: {d.name}" + (" *" if d.id == current else "")
                for d in output_devices(m)]


    def _apply_pitch(self, m: mpv.MPV) -> None:
        if not self._pitch:
            m.af = ""
            return
        scale = 2 ** (self._pitch * 2 / 12)
        m.af = (f"@pitch:rubberband=pitch-scale={scale:.6f}:pitch=quality:"
                f"formant=preserved")

    def set_pitch(self, tones: float) -> float:
        """Tonni o'zgartiradi (ton birligida: 1 = bir ton, 0.5 = yarim ton)."""
        tones = round(float(tones) * 2) / 2
        if not -PITCH_LIMIT <= tones <= PITCH_LIMIT:
            raise PlayerError(N_("Incorrect key"))
        self._pitch = tones
        if self._mpv is not None:
            try:
                self._apply_pitch(self._mpv)
            except Exception as exc:
                self._pitch = 0.0
                raise PlayerError(N_("Cannot change the key: {}"), str(exc)[:100]) from exc
        log.info("ton: %+g", tones)
        return self._pitch

    def get_pitch(self) -> float:
        return self._pitch

    def close(self) -> None:
        self._advance_q.put(None)
        if self._mpv is not None:
            try:
                self._mpv.terminate()
            except Exception:
                pass
            self._mpv = None
        self.services.close()

    def _ensure(self) -> mpv.MPV:
        if self._mpv is None:
            self.start()
        assert self._mpv is not None
        return self._mpv

    def _begin(self) -> int:
        with self._seq_lock:
            self._seq += 1
            return self._seq

    def _check(self, seq: int | None) -> None:
        if seq is not None and seq != self._seq:
            raise Cancelled(N_("Cancelled"))


    def play(self, query: str, requested_by: str = "") -> Track:
        """/p: joriy provayderda qidirib, birinchi natijani qo'yadi."""
        seq = self._begin()
        entries = self.services.search(query.strip(), self.scfg.search_limit)
        self._check(seq)
        with self._op:
            self._check(seq)
            return self._set_list(entries[:LIST_LIMIT], query.strip(), 0, requested_by, seq)

    def play_url(self, url: str, is_admin: bool = False, requested_by: str = "") -> Track:
        """/u: havola (YouTube, VK, Yandex, radio ...) yoki admin uchun fayl/papka."""
        seq = self._begin()
        entries = self.services.from_url(url, is_admin)
        self._check(seq)
        with self._op:
            self._check(seq)
            label = entries[0].title if len(entries) == 1 else url
            return self._set_list(entries[:LIST_LIMIT], label, 0, requested_by, seq)


    def queue_add(self, query: str, is_admin: bool = False,
                  requested_by: str = "") -> dict:
        """qa: trekni navbatga qo'shadi; hech narsa ijro etilmasa — darhol qo'yadi."""
        query = query.strip()
        if "://" in query:
            entries = self.services.from_url(query, is_admin)
        else:
            entries = self.services.search(query, 1)
        entry = entries[0]
        with self._op:
            if self._track.state == "stopped":
                seq = self._begin()
                track = self._play_queued(entry, requested_by, seq)
                return {"title": track.title, "position": 0}
            self._queue.append((entry, requested_by))
            log.info("navbatga qo'shildi (%d): %s", len(self._queue), entry.title)
            if len(self._queue) == 1:
                self.services.prefetch(entry)
            return {"title": entry.title or entry.url, "position": len(self._queue)}

    def queue_list(self) -> list[str]:
        return [e.title or e.url for e, _rb in self._queue]

    def queue_clear(self) -> int:
        n = len(self._queue)
        self._queue.clear()
        return n

    def queue_remove(self, number: int) -> str:
        if not 1 <= number <= len(self._queue):
            raise PlayerError(N_("Out of list"))
        entry, _rb = self._queue.pop(number - 1)
        return entry.title or entry.url

    def _play_queued(self, entry: Entry, requested_by: str, seq: int | None) -> Track:
        """Navbatdagi trek: joriy ro'yxat (va undagi o'rin) o'zgarmaydi."""
        self._ensure()
        t0 = time.monotonic()
        try:
            stream = self._resolve(entry)
            self._start_stream(entry, stream, requested_by, seq)
        except Cancelled:
            raise
        except PlayerError as first:
            if entry.kind in (KIND_DIRECT, KIND_LOCAL):
                raise
            log.warning("navbat: 1-urinish muvaffaqiyatsiz (%s)", first.render(str))
            self.services.invalidate(entry)
            stream = self._resolve(entry)
            self._start_stream(entry, stream, requested_by, seq)
        self._queue_playing = True
        self._track.extra = {"queue": True, "queue_left": len(self._queue)}
        log.info("navbatdan ijro: %s — %.1f s (navbatda yana %d)", self._track.title,
                 time.monotonic() - t0, len(self._queue))
        if entry.kind not in (KIND_DIRECT,):
            recent = Entry(**entry.to_dict())
            recent.title = self._track.title
            recent.duration = self._track.duration or entry.duration
            self.library.add_recent(recent)
        if self._queue:
            self.services.prefetch(self._queue[0][0])
        return self._track

    def _play_next_queued(self, seq: int | None) -> Track | None:
        """Navbatdan keyingisini qo'yadi (ochilmaganini tashlab); navbat bo'sh — None."""
        while self._queue:
            entry, rb = self._queue.pop(0)
            try:
                return self._play_queued(entry, rb, seq)
            except Cancelled:
                raise
            except PlayerError as exc:
                log.warning("navbatdagi trek ochilmadi (%s): %s", exc.render(str), entry.title)
        return None

    def _set_list(self, entries: list[Entry], label: str, index: int,
                  requested_by: str, seq: int | None) -> Track:
        self._ensure()
        self._entries = list(entries)
        self._label = label
        self._index = index
        self._shuffle()
        return self._play_index(index, requested_by, seq)

    def jump(self, step: int, requested_by: str = "") -> Track:
        """/n va /b: rejimga qarab keyingi yoki oldingi trek."""
        seq = self._begin()
        with self._op:
            if step > 0 and self._queue:
                track = self._play_next_queued(seq)
                if track is not None:
                    return track
            if not self._entries:
                raise PlayerError(N_("Nothing is playing"))
            new = self._neighbour(step, manual=True)
            if new is None:
                raise PlayerError(N_("No previous track") if step < 0 else N_("No next track"))
            return self._play_index(new, requested_by, seq)

    def select(self, number: int, requested_by: str = "") -> Track:
        """/c N: ro'yxatdan N-trek (manfiy — oxiridan)."""
        seq = self._begin()
        with self._op:
            if not self._entries:
                raise PlayerError(N_("The list is empty"))
            n = len(self._entries)
            if number == 0:
                raise PlayerError(N_("Incorrect number"))
            if not -n <= number <= n:
                raise PlayerError(N_("Out of list"))
            index = number - 1 if number > 0 else n + number
            return self._play_index(index, requested_by, seq)

    def _neighbour(self, step: int, manual: bool) -> int | None:
        """Rejimga qarab qo'shni trek indeksi; yo'q bo'lsa None."""
        n = len(self._entries)
        if n == 0:
            return None
        if self._mode == "rnd":
            if len(self._order) != n:
                self._shuffle()
            pos = self._order.index(self._index) if self._index in self._order else 0
            pos += step
            if pos >= n:
                self._shuffle(first=self._index)
                pos = 1 if n > 1 else 0
            return self._order[pos % n]
        if self._mode == "rt" and not manual:
            return self._index
        new = self._index + step
        if 0 <= new < n:
            return new
        if self._mode == "rtl":
            return new % n
        return None

    def _shuffle(self, first: int | None = None) -> None:
        order = list(range(len(self._entries)))
        random.shuffle(order)
        first = self._index if first is None else first
        if first in order:
            order.remove(first)
            order.insert(0, first)
        self._order = order


    def _advance_loop(self) -> None:
        while True:
            gen = self._advance_q.get()
            if gen is None:
                return
            try:
                self._on_track_finished(gen)
            except Exception:
                log.exception("avtomatik o'tishda xato")

    def _on_track_finished(self, gen: int) -> None:
        with self._op:
            if gen != self._gen or self._track.state != "playing":
                return
            if self._end_error:
                log.warning("ijro uzildi: %s", self._end_error)
            kind = self._entry.kind if self._entry else ""
            if self._queue:
                try:
                    if self._play_next_queued(self._seq) is not None:
                        return
                except Cancelled:
                    return
            if self._queue_playing and not self._entries:
                self._set_stopped()
                return
            if self._mode == "st" or kind in (KIND_DIRECT, KIND_LIVE):
                log.info("trek tugadi (rejim %s, tur %s) — to'xtatildi", self._mode, kind)
                self._set_stopped()
                return

            requested_by = self._track.requested_by
            seq = self._seq
            fails = 0
            while fails < MAX_AUTO_FAILS:
                new = self._neighbour(1, manual=False)
                if new is None:
                    log.info("ro'yxat tugadi — ijro to'xtatildi")
                    self._set_stopped()
                    return
                try:
                    self._play_index(new, requested_by, seq)
                    log.info("avtomatik o'tildi: %d/%d", new + 1, len(self._entries))
                    return
                except Cancelled:
                    return
                except PlayerError as exc:
                    fails += 1
                    log.warning("%d-trek ochilmadi (%s), keyingisi", new + 1, exc.render(str))
                    self._index = new
            log.error("ketma-ket %d trek ochilmadi — ijro to'xtatildi", MAX_AUTO_FAILS)
            self._set_stopped()

    def _set_stopped(self) -> None:
        self._live = False
        if self._mpv is not None:
            try:
                self._mpv.stop()
            except Exception:
                pass
        self._track.state = "stopped"
        self._track.position = 0.0


    def _play_index(self, index: int, requested_by: str, seq: int | None) -> Track:
        entry = self._entries[index]
        t0 = time.monotonic()
        try:
            stream = self._resolve(entry)
            self._start_stream(entry, stream, requested_by, seq)
        except Cancelled:
            raise
        except PlayerError as first:
            if entry.kind in (KIND_DIRECT, KIND_LOCAL):
                raise
            log.warning("1-urinish muvaffaqiyatsiz (%s), qayta olinmoqda", first.render(str))
            self.services.invalidate(entry)
            stream = self._resolve(entry)
            self._start_stream(entry, stream, requested_by, seq)

        self._index = index
        self._queue_playing = False
        self._track.extra = {"index": index + 1, "total": len(self._entries)}
        log.info("ijro: %s (%s) — %.1f s", self._track.title,
                 _fmt_time(self._track.duration), time.monotonic() - t0)
        if entry.kind not in (KIND_DIRECT,):
            recent = Entry(**entry.to_dict())
            recent.title = self._track.title
            recent.duration = self._track.duration or entry.duration
            self.library.add_recent(recent)
        self._prefetch_neighbours()
        return self._track

    def _resolve(self, entry: Entry):
        return self.services.resolve(entry, RESOLVE_TIMEOUT)

    def _start_stream(self, entry: Entry, stream, requested_by: str, seq: int | None) -> None:
        m = self._ensure()
        self._check(seq)
        self._live = False
        self._loading.clear()
        self._started.clear()
        self._ended.clear()
        self._end_error = ""

        headers = [f"{k}: {v}".replace(",", "\\,") for k, v in (stream.headers or {}).items()]
        if headers:
            m["http-header-fields"] = ",".join(headers)
        else:
            m.command("change-list", "http-header-fields", "clr", "")
        m.pause = False
        with self._count_lock:
            self._plays += 1
        m.play(stream.url)

        timeout = START_TIMEOUT * (2 if entry.kind == KIND_DIRECT else 1)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._started.wait(0.1):
                break
            if self._ended.is_set():
                raise PlayerError(N_("Cannot open the stream: {}"),
                                  self._end_error or "no data")
            if seq is not None and seq != self._seq:
                m.stop()
                raise Cancelled(N_("Cancelled"))
        else:
            m.stop()
            raise PlayerError(N_("The stream did not start in time"))

        self._apply_volume()
        self._gen += 1
        kind = stream.kind if stream.kind != "default" else entry.kind
        self._entry = Entry(**{**entry.to_dict(), "kind": kind})
        self._track = Track(
            title=stream.title or entry.title or entry.url,
            url=entry.url,
            state="playing",
            duration=stream.duration or entry.duration,
            requested_by=requested_by,
        )
        self._live = True
        if self._ended.is_set():
            self._live = False
            self._advance_q.put(self._gen)

    def _prefetch_neighbours(self) -> None:
        if not self.scfg.prefetch or not self._entries:
            return
        nxt = self._neighbour(1, manual=True)
        prev = self._neighbour(-1, manual=True) if self._mode != "rnd" else None
        for i in (nxt, prev):
            if i is not None and i != self._index:
                self.services.prefetch(self._entries[i])

    def _on_metadata(self, meta) -> None:
        """Radio va fayllar: qo'shiq nomini oqim metama'lumotidan olamiz."""
        e = self._entry
        if not meta or e is None or e.kind not in (KIND_DIRECT, KIND_LOCAL):
            return
        if e.service == "radio":
            return
        try:
            low = {str(k).lower(): html.unescape(str(v)) for k, v in dict(meta).items()}
        except Exception:
            return
        title = low.get("icy-title") or low.get("title") or ""
        artist = low.get("artist") or ""
        name = " - ".join(x for x in (artist, title) if x) or low.get("icy-name", "")
        if name and name != self._track.title:
            self._track.title = name
            log.info("oqimda: %s", name)


    def set_mode(self, mode: str = "") -> str:
        mode = (mode or "").strip().lower()
        if mode:
            if mode not in MODES:
                raise PlayerError(N_("Incorrect mode"))
            if mode == "rnd" and self._mode != "rnd":
                self._shuffle()
            self._mode = mode
            log.info("rejim: %s", mode)
            self._prefetch_neighbours()
        return self._mode

    def get_mode(self) -> str:
        return self._mode


    def _is_radio(self) -> bool:
        return self._entry is not None and self._entry.service == "radio"

    def seek(self, seconds: float) -> Track:
        if self._track.state == "stopped" or self._mpv is None:
            raise PlayerError(N_("Nothing is playing"))
        if self._is_radio():
            raise PlayerError(N_("Seeking does not work for radio"))
        try:
            self._mpv.seek(seconds, reference="relative")
        except SystemError as exc:
            raise PlayerError(N_("Cannot seek here")) from exc
        return self.status()

    def set_speed(self, value: float | None = None) -> float:
        m = self._ensure()
        if value is not None:
            if not 0.25 <= value <= 4:
                raise PlayerError(N_("Speed must be from 0.25 to 4"))
            m.speed = value
        return float(m.speed or 1.0)


    def _apply_volume(self) -> None:
        if self._mpv is not None:
            self._mpv.volume = self._volume

    def set_volume(self, value: int) -> int:
        self._volume = max(0, min(self.cfg.player.max_volume, int(value)))
        pc = self.cfg.player
        if pc.volume_fading and self._mpv is not None and self._track.state == "playing":
            self._fade_gen += 1
            threading.Thread(target=self._fade, args=(self._fade_gen, self._volume),
                             name="fade", daemon=True).start()
        else:
            self._apply_volume()
        log.info("ovoz: %d", self._volume)
        return self._volume

    def _fade(self, gen: int, target: int) -> None:
        with self._fade_lock:
            m = self._mpv
            if m is None:
                return
            try:
                cur = int(round(float(m.volume or 0)))
            except Exception:
                cur = target
            step = 1 if cur < target else -1
            for v in range(cur, target, step):
                if gen != self._fade_gen:
                    return
                try:
                    m.volume = v
                except Exception:
                    return
                time.sleep(self.cfg.player.volume_fading_interval)
            if gen == self._fade_gen:
                self._apply_volume()

    def get_volume(self) -> int:
        return self._volume


    def pause(self) -> Track:
        if self._track.state == "playing" and self._mpv is not None:
            self._mpv.pause = True
            self._track.state = "paused"
            log.info("pauza")
        return self.status()

    def resume(self) -> Track:
        if self._track.state == "paused" and self._mpv is not None:
            self._mpv.pause = False
            self._track.state = "playing"
            log.info("davom etmoqda")
        return self.status()

    def toggle(self) -> Track:
        if self._track.state == "playing":
            return self.pause()
        if self._track.state == "paused":
            return self.resume()
        raise PlayerError(N_("Nothing is playing"))

    def stop(self) -> Track:
        was = self._track.state
        self._begin()
        self._queue.clear()
        self._set_stopped()
        if was == "stopped":
            raise PlayerError(N_("Nothing is playing"))
        log.info("ijro to'xtatildi")
        return self._track


    def results(self) -> dict:
        return {
            "label": self._label,
            "index": self._index,
            "active": self._track.state != "stopped",
            "mode": self._mode,
            "items": [(e.title or e.url, e.duration) for e in self._entries],
        }

    def link(self) -> str:
        if self._track.state == "stopped":
            raise PlayerError(N_("Nothing is playing"))
        e = self._entry
        if self._is_radio():
            raise PlayerError(N_("This is not allowed for radio"))
        if e is None or not e.url or e.kind == KIND_LOCAL:
            raise PlayerError(N_("URL is not available"))
        return e.url

    def recents(self) -> list[str]:
        return [e.title or e.url for e in self.library.recents]

    def play_recent(self, number: int, requested_by: str = "") -> Track:
        items = list(self.library.recents)
        if not items:
            raise PlayerError(N_("The list is empty"))
        if not 1 <= number <= len(items):
            raise PlayerError(N_("Out of list"))
        seq = self._begin()
        with self._op:
            return self._set_list(items, "recents", number - 1, requested_by, seq)

    def fav_list(self, user: str) -> list[str]:
        return [e.title or e.url for e in self.library.fav_list(user)]

    def fav_add(self, user: str, number: int = 0) -> tuple[bool, str]:
        """/f + — joriy trek; /f +N — joriy ro'yxatdan N-trek."""
        if number:
            if not 1 <= number <= len(self._entries):
                raise PlayerError(N_("Out of list"))
            entry = self._entries[number - 1]
        else:
            if self._track.state == "stopped" or self._entry is None:
                raise PlayerError(N_("Nothing is playing"))
            entry = Entry(**self._entry.to_dict())
            entry.title = self._track.title
            entry.duration = self._track.duration
        if entry.kind == KIND_LOCAL:
            raise PlayerError(N_("Local files cannot be added to favorites"))
        return self.library.fav_add(user, entry), entry.title

    def fav_remove(self, user: str, number: int = 0) -> str:
        if number:
            return self.library.fav_remove(user, number - 1).title
        if self._entry is None or self._track.state == "stopped":
            raise PlayerError(N_("Nothing is playing"))
        removed = self.library.fav_remove_key(user, self._entry.key)
        if removed is None:
            raise PlayerError(N_("This track is not in favorites"))
        return removed.title

    def fav_play(self, user: str, number: int, requested_by: str = "") -> Track:
        items = self.library.fav_list(user)
        if not items:
            raise PlayerError(N_("The list is empty"))
        if not 1 <= number <= len(items):
            raise PlayerError(N_("Out of list"))
        seq = self._begin()
        with self._op:
            return self._set_list(items, "favorites", number - 1, requested_by, seq)

    def clear_cache(self, what: str = "") -> None:
        self.library.clear(what)


    def services_info(self) -> list[dict]:
        return self.services.info()

    def set_service(self, name: str) -> dict:
        s = self.services.set_current(name.strip().lower())
        log.info("provayder: %s", s.name)
        return {"name": s.name, "warning": s.warning}

    def get_service(self) -> str:
        return self.services.current.name


    def _radio(self):
        return self.services.services["radio"].library

    def radio_list(self) -> list[str]:
        return self._radio().titles()

    def radio_add(self, name: str, url: str) -> str:
        return self._radio().add(name, url)

    def radio_remove(self, query: str) -> str:
        return self._radio().remove(query)

    def current_entry(self) -> dict | None:
        """/dl uchun: joriy trek (provayder va havola bilan)."""
        if self._track.state == "stopped" or self._entry is None:
            return None
        d = self._entry.to_dict()
        d["title"] = self._track.title or d["title"]
        return d


    def status(self) -> Track:
        t = self._track
        if t.state in ("playing", "paused") and self._mpv is not None:
            try:
                pos = self._mpv.time_pos
                dur = self._mpv.duration
            except Exception:
                pos = dur = None
            if pos is not None:
                t.position = float(pos)
            if dur:
                t.duration = float(dur)
        e = self._entry
        t.extra = {**(t.extra or {}), "mode": self._mode,
                   "service": e.service if e else "", "kind": e.kind if e else ""}
        return t

    def snapshot(self) -> dict:
        """Holat haqida ma'lumot (/np, /status va AI uchun)."""
        t = self.status()
        try:
            speed = float(self._mpv.speed) if self._mpv is not None else 1.0
        except Exception:
            speed = 1.0
        return {
            "state": t.state, "title": t.title, "position": t.position,
            "duration": t.duration, "requested_by": t.requested_by,
            "url": self._entry.url if self._entry and self._entry.kind != KIND_LOCAL
            and self._entry.service != "radio" else "",
            "kind": self._entry.kind if self._entry else "",
            "service": self.services.current.name,
            "track_service": self._entry.service if self._entry else "",
            "volume": self._volume, "mode": self._mode, "speed": speed,
            "pitch": self._pitch,
            "label": self._label, "index": self._index + 1, "total": len(self._entries),
            "queue": [e.title or e.url for e, _rb in self._queue],
            "queue_playing": self._queue_playing,
        }

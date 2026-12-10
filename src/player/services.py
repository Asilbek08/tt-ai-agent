"""Musiqa provayderlari (TTMediaBot: bot/services + modules/streamer).

  yt   — YouTube (bizning sozlamalar: cookie, Node, PO token, web_embedded)
         va yt-dlp biladigan boshqa saytlar (SoundCloud, Bandcamp ...)
  vk   — VK audio (VK_TOKEN kerak)
  yam  — Yandex Music (YANDEX_MUSIC_TOKEN bo'lmasa 30 s lik parcha)
  radio — radio kutubxonasi (data/radio dagi .m3u8 fayllar, nomi bilan qidiriladi)
  url  — to'g'ridan-to'g'ri oqim (radio) va serverdagi fayllar (faqat admin)

Hammasi pleyer jarayoni ichida ishlaydi.
"""
from __future__ import annotations

import os
import re
import threading
import urllib.parse
import urllib.request
from concurrent.futures import Future
from pathlib import Path
from typing import Callable

from ..config import Config
from ..logger import get_logger
from .errors import N_, PlayerError, ServiceError
from .radio import RadioLibrary
from .track import KIND_DEFAULT, KIND_DIRECT, KIND_LOCAL, Entry, Stream
from .youtube import YouTubeResolver

log = get_logger("player.services")

ALLOWED_SCHEMES = ("http", "https", "rtmp", "rtsp", "rtmps", "mms")
DIRECT_EXT = re.compile(r"\.(mp3|aac|aacp|ogg|oga|opus|flac|wav|m4a|m3u8?|pls|xspf)(\?|$)", re.I)
AUDIO_FILE_EXT = (".mp3", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".flac", ".wav",
                  ".wma", ".webm", ".mp4", ".mka", ".ape", ".alac", ".aiff")


class Service:
    name = ""
    title = ""
    hostnames: tuple[str, ...] = ()
    hidden = False
    help = ""

    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        self.error: PlayerError | None = None
        self.warning = ""

    def initialize(self) -> None:
        pass

    def search(self, query: str, limit: int) -> list[Entry]:
        raise ServiceError(N_("This service does not support search"))

    def get(self, url: str) -> list[Entry]:
        raise ServiceError(N_("Cannot process stream URL"))

    def resolve(self, entry: Entry) -> Stream:
        return Stream(url=entry.url, title=entry.title, duration=entry.duration,
                      kind=entry.kind)

    def resolve_future(self, entry: Entry) -> Future | None:
        return None

    def prefetch(self, entry: Entry) -> None:
        pass

    def invalidate(self, entry: Entry) -> None:
        pass

    def download(self, entry: Entry, directory: str) -> str:
        stream = self.resolve(entry)
        return http_download(stream.url, entry.title or self.name, directory,
                             headers=stream.headers)

    def close(self) -> None:
        pass


class YouTubeService(Service):
    name = "yt"
    title = "YouTube"
    hostnames = ("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
                 "youtu.be")
    help = N_("YouTube search. You can also send a video or playlist link to p or u. "
              "Other sites supported by yt-dlp (SoundCloud, Bandcamp and so on) work "
              "through u.")

    def __init__(self, cfg: Config):
        super().__init__(cfg.services.yt_enabled)
        self.cfg = cfg
        self.resolver = YouTubeResolver(cfg.stream)

    def search(self, query: str, limit: int) -> list[Entry]:
        return self.resolver.search(query, limit)

    def get(self, url: str) -> list[Entry]:
        return self.resolver.extract(url)

    def resolve_future(self, entry: Entry) -> Future:
        return self.resolver.get(entry)

    def resolve(self, entry: Entry) -> Stream:
        return self.resolver.get(entry).result(timeout=60)

    def prefetch(self, entry: Entry) -> None:
        self.resolver.prefetch(entry)

    def invalidate(self, entry: Entry) -> None:
        self.resolver.invalidate(entry)

    def download(self, entry: Entry, directory: str, video: bool = False) -> str:
        return self.resolver.download(entry, directory, video=video)

    def close(self) -> None:
        self.resolver.close()


class VkService(Service):
    name = "vk"
    title = "VK"
    hostnames = ("vk.com", "www.vk.com", "m.vk.com", "vkontakte.ru", "www.vkontakte.ru",
                 "m.vkontakte.ru", "vk.ru", "m.vk.ru")
    help = N_("VK audio. Needs VK_TOKEN in .env. Links to a user, group, playlist or "
              "single audio work through u.")

    def __init__(self, cfg: Config):
        super().__init__(cfg.services.vk_enabled)
        self.token = cfg.services.vk_token
        self.api = None

    def initialize(self) -> None:
        if not self.token:
            raise ServiceError(N_("Token is not provided"))
        try:
            import requests
            import vk_api
        except ImportError as exc:
            raise ServiceError(N_("Library is not installed: {}"), "vk_api") from exc
        http = requests.Session()
        http.headers.update({"User-agent": "VKAndroidApp/6.2-5091 (Android 9; SDK 28; "
                                           "samsungexynos7870; samsung j6lte; 720x1450)"})
        session = vk_api.VkApi(token=self.token, session=http, api_version="5.89")
        self.api = session.get_api()
        try:
            self.api.account.getInfo()
        except Exception as exc:
            raise ServiceError(N_("Error: {}"), str(exc)[:150]) from exc

    def _tracks(self, items) -> list[Entry]:
        out = []
        for a in items or []:
            url = a.get("url")
            if not url:
                continue
            out.append(Entry(service=self.name, id=f"{a.get('owner_id')}_{a.get('id')}",
                             title=f"{a.get('artist', '')} - {a.get('title', '')}",
                             duration=float(a.get("duration") or 0), url=url))
        if not out:
            raise PlayerError(N_("Nothing is found for your query"))
        return out

    def search(self, query: str, limit: int) -> list[Entry]:
        res = self.api.audio.search(q=query, count=min(300, max(limit, 50)), sort=0)
        return self._tracks(res.get("items"))

    def get(self, url: str) -> list[Entry]:
        path = urllib.parse.urlsplit(url).path.lstrip("/")
        if path.startswith("video"):
            raise ServiceError(N_("Cannot process stream URL"))
        if "music/" in path:
            o_id, p_id = path.split("/")[-1].split("_")[:2]
            res = self.api.audio.get(owner_id=int(o_id), album_id=int(p_id))
            return self._tracks(res.get("items"))
        if path.startswith("audio"):
            return self._tracks(self.api.audio.getById(audios=[path[5:]]))
        obj = self.api.utils.resolveScreenName(screen_name=path)
        oid = -obj["object_id"] if obj.get("type") == "group" else obj["object_id"]
        return self._tracks(self.api.audio.get(owner_id=oid, count=6000).get("items"))


class YandexService(Service):
    name = "yam"
    title = "Yandex Music"
    hostnames = ("music.yandex.ru", "music.yandex.com", "music.yandex.by",
                 "music.yandex.kz", "music.yandex.uz")
    help = N_("Yandex Music. Without YANDEX_MUSIC_TOKEN only 30 second previews are "
              "available. Album, artist, playlist and track links work through u.")

    def __init__(self, cfg: Config):
        super().__init__(cfg.services.yam_enabled)
        self.token = cfg.services.yam_token
        self.client = None

    def initialize(self) -> None:
        try:
            from yandex_music import Client
        except ImportError as exc:
            raise ServiceError(N_("Library is not installed: {}"), "yandex-music") from exc
        try:
            self.client = Client(token=self.token or None).init()
        except Exception as exc:
            raise ServiceError(N_("Error: {}"), str(exc)[:150]) from exc
        if not self.token:
            self.warning = N_("Token is not provided")
            return
        try:
            status = self.client.account_status()
            if not status.account.uid:
                self.warning = N_("Token is not provided")
            elif not (status.plus and status.plus.has_plus):
                self.warning = N_("You don't have Yandex Plus")
        except Exception:
            pass

    def _entry(self, t) -> Entry:
        artists = " & ".join(a.name for a in (t.artists or []) if a.name)
        title = f"{artists} - {t.title}" if artists else (t.title or "")
        return Entry(service=self.name, id=str(t.track_id), title=title,
                     duration=(t.duration_ms or 0) / 1000)

    def search(self, query: str, limit: int) -> list[Entry]:
        res = self.client.search(text=query, nocorrect=True, type_="all")
        out = [self._entry(t) for t in ((res.tracks.results if res and res.tracks else [])
                                        or [])]
        if not out:
            pods = self.client.search(text=query, nocorrect=True, type_="podcast_episode")
            if pods and pods.podcast_episodes:
                out = [self._entry(t) for t in pods.podcast_episodes.results]
        if not out:
            raise PlayerError(N_("Nothing is found for your query"))
        return out[:max(limit, 50)]

    def get(self, url: str) -> list[Entry]:
        parts = [p for p in urllib.parse.urlsplit(url).path.split("/") if p]
        tracks = []
        if "album" in parts and "track" in parts:
            tid = f"{parts[parts.index('track') + 1]}:{parts[parts.index('album') + 1]}"
            tracks = self.client.tracks([tid])
        elif "album" in parts:
            album = self.client.albums_with_tracks(parts[parts.index("album") + 1])
            tracks = [t for vol in (album.volumes or []) for t in vol]
        elif "artist" in parts:
            tracks = self.client.artists_tracks(parts[parts.index("artist") + 1],
                                                page_size=100).tracks
        elif "users" in parts and "playlists" in parts:
            pl = self.client.users_playlists(kind=parts[parts.index("playlists") + 1],
                                             user_id=parts[parts.index("users") + 1])
            tracks = [s.track or s.fetch_track() for s in (pl.tracks or [])]
        out = [self._entry(t) for t in tracks if t]
        if not out:
            raise ServiceError(N_("Cannot process stream URL"))
        return out

    def resolve(self, entry: Entry) -> Stream:
        t = self.client.tracks([entry.id])[0]
        infos = t.get_download_info(get_direct_links=True)
        mp3 = [i for i in infos if i.codec == "mp3"] or infos
        best = max(mp3, key=lambda i: i.bitrate_in_kbps or 0)
        e = self._entry(t)
        return Stream(url=best.direct_link, title=e.title, duration=e.duration)


class RadioService(Service):
    """Radio kutubxonasi: faqat ro'yxatdagi radiolar, havolalar yashirin."""
    name = "radio"
    title = "Radio"
    help = N_("Radio library. p NAME plays a radio from the list (by name, part of the "
              "name or frequency), rl shows the list. Links are hidden, gl, dl, sf and "
              "sb do not work for radio.")

    def __init__(self, cfg: Config):
        super().__init__(cfg.services.radio_enabled)
        path = Path(cfg.services.radio_dir)
        self.library = RadioLibrary(path if path.is_absolute() else cfg.root / path)

    def initialize(self) -> None:
        self.library.stations()

    def search(self, query: str, limit: int) -> list[Entry]:
        found = self.library.find(query)
        if not found:
            raise PlayerError(N_("This radio is not in the list: {}"), query.strip())
        return [s.entry() for s in found]

    def resolve(self, entry: Entry) -> Stream:
        station = self.library.by_key(entry.id)
        url = station.url if station else entry.url
        return Stream(url=url, title=entry.title, kind=KIND_DIRECT)

    def download(self, entry: Entry, directory: str) -> str:
        raise PlayerError(N_("This is not allowed for radio"))


class DirectService(Service):
    """Radio oqimlari va fayllar (TTMediaBot: Streamer). Qidiruvi yo'q."""
    name = "url"
    title = "URL"
    hidden = True

    def resolve(self, entry: Entry) -> Stream:
        return Stream(url=entry.url, title=entry.title, kind=entry.kind)

    def download(self, entry: Entry, directory: str) -> str:
        if entry.kind == KIND_LOCAL:
            return entry.url
        return super().download(entry, directory)


class ServiceManager:
    def __init__(self, cfg: Config, default: str = "yt"):
        self.cfg = cfg
        self.services: dict[str, Service] = {
            "yt": YouTubeService(cfg),
            "vk": VkService(cfg),
            "yam": YandexService(cfg),
            "radio": RadioService(cfg),
            "url": DirectService(),
        }
        self.current = self.services.get(default) or self.services["yt"]
        self._init_lock = threading.Lock()

    def initialize(self) -> None:
        for s in self.services.values():
            if not s.enabled:
                s.error = s.error or PlayerError(N_("Disabled in settings"))
                continue
            try:
                s.initialize()
            except PlayerError as exc:
                s.enabled = False
                s.error = exc
                log.info("provayder %s o'chirildi: %s", s.name, exc.render(str))
            except Exception as exc:
                s.enabled = False
                s.error = PlayerError(N_("Error: {}"), str(exc)[:150])
                log.warning("provayder %s ishga tushmadi: %s", s.name, exc)
        if not self.current.enabled:
            self.current = self.services["yt"]

    def get(self, name: str) -> Service:
        s = self.services.get(name)
        if s is None or s.hidden:
            raise PlayerError(N_("Unknown service"))
        return s

    def for_entry(self, entry: Entry) -> Service:
        return self.services.get(entry.service) or self.services["url"]

    def set_current(self, name: str) -> Service:
        s = self.get(name)
        if not s.enabled:
            raise PlayerError(N_("{service} is disabled"), service=s.name)
        self.current = s
        return s

    def info(self) -> list[dict]:
        return [{"name": s.name, "title": s.title, "enabled": s.enabled, "error": s.error,
                 "warning": s.warning, "help": s.help, "current": s is self.current}
                for s in self.services.values() if not s.hidden]

    def search(self, query: str, limit: int) -> list[Entry]:
        s = self.current
        try:
            entries = s.search(query, limit)
        except PlayerError:
            raise
        except Exception as exc:
            log.warning("%s qidiruvi xatosi: %s", s.name, exc)
            raise PlayerError(N_("The selected service is currently unavailable")) from exc
        if not entries:
            raise PlayerError(N_("Nothing is found for your query"))
        return entries

    def from_url(self, url: str, is_admin: bool) -> list[Entry]:
        """/u: havola yoki (admin uchun) serverdagi fayl/papka."""
        url = url.strip()
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme.lower() in ALLOWED_SCHEMES:
            host = (parsed.hostname or "").lower()
            direct = Entry(service="url", id=url, title=url, url=url, kind=KIND_DIRECT)
            if parsed.scheme.lower() not in ("http", "https") or DIRECT_EXT.search(parsed.path):
                return [direct]
            for s in self.services.values():
                if s.enabled and host in s.hostnames:
                    try:
                        return s.get(url)
                    except PlayerError:
                        raise
                    except Exception as exc:
                        log.warning("%s havolasi ochilmadi: %s", s.name, exc)
                        raise PlayerError(N_("Cannot process stream URL")) from exc
            if _probe_direct(url):
                return [direct]
            yt = self.services["yt"]
            if yt.enabled:
                try:
                    entries = yt.get(url)
                    if entries and not (len(entries) == 1 and entries[0].url == url
                                        and entries[0].title in ("", url)):
                        return entries
                except Exception as exc:
                    log.info("yt-dlp '%s' ni tanimadi (%s) — oqim sifatida ochiladi", url, exc)
            return [direct]
        if is_admin:
            if os.path.isfile(url):
                return [_local_entry(url)]
            if os.path.isdir(url):
                files = []
                for root, _dirs, names in os.walk(url):
                    for n in sorted(names):
                        if n.lower().endswith(AUDIO_FILE_EXT):
                            files.append(_local_entry(os.path.join(root, n)))
                if not files:
                    raise PlayerError(N_("Nothing is found for your query"))
                return files
            raise PlayerError(N_("The path cannot be found"))
        raise PlayerError(N_("Incorrect protocol"))

    def resolve_future(self, entry: Entry) -> Future | None:
        return self.for_entry(entry).resolve_future(entry)

    def resolve(self, entry: Entry, timeout: float) -> Stream:
        s = self.for_entry(entry)
        fut = s.resolve_future(entry)
        if fut is not None:
            try:
                return fut.result(timeout=timeout)
            except TimeoutError as exc:
                raise PlayerError(N_("The service did not respond in time")) from exc
        try:
            return s.resolve(entry)
        except PlayerError:
            raise
        except Exception as exc:
            raise PlayerError(N_("Cannot open the stream: {}"), str(exc)[:150]) from exc

    def prefetch(self, entry: Entry) -> None:
        try:
            self.for_entry(entry).prefetch(entry)
        except Exception:
            pass

    def invalidate(self, entry: Entry) -> None:
        self.for_entry(entry).invalidate(entry)

    def close(self) -> None:
        for s in self.services.values():
            try:
                s.close()
            except Exception:
                pass


def _local_entry(path: str) -> Entry:
    name = os.path.basename(path)
    return Entry(service="url", id=path, title=os.path.splitext(name)[0], url=path,
                 kind=KIND_LOCAL)


def http_download(url: str, name: str, directory: str, headers: dict | None = None,
                  progress: Callable[[int], None] | None = None) -> str:
    """Oddiy HTTP yuklab olish (VK, Yandex, to'g'ridan-to'g'ri fayllar)."""
    import urllib.request

    safe = re.sub(r'[\\/:*?"<>|\r\n]+', " ", name).strip()[:150] or "track"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", **(headers or {})})
    with urllib.request.urlopen(req, timeout=30) as resp:
        ctype = resp.headers.get("Content-Type", "")
        ext = os.path.splitext(urllib.parse.urlsplit(url).path)[1]
        if not ext or len(ext) > 6:
            ext = ".m4a" if "mp4" in ctype else ".ogg" if "ogg" in ctype else ".mp3"
        path = os.path.join(directory, safe + ext)
        with open(path, "wb") as f:
            while True:
                chunk = resp.read(1 << 16)
                if not chunk:
                    break
                f.write(chunk)
    return path


__all__ = ["ServiceManager", "Service", "KIND_DEFAULT"]


DIRECT_TYPES = ("audio/", "video/", "application/ogg", "application/octet-stream",
                "application/vnd.apple.mpegurl", "application/x-mpegurl",
                "application/pls", "application/xspf")


def _probe_direct(url: str, timeout: float = 5.0) -> bool:
    """Havola sahifa emas, balki audio oqimmi (radio)? Faqat sarlavhalar o'qiladi."""
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) TT-AI-Agent", "Icy-MetaData": "1"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            icy = any(k.lower().startswith("icy-") for k in resp.headers.keys())
    except Exception as exc:
        log.debug("havolani tekshirib bo'lmadi (%s): %s", url, exc)
        return False
    return icy or ctype.startswith(DIRECT_TYPES)

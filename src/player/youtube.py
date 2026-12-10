"""YouTube: qidiruv va oqim havolasini olish (yt-dlp kutubxona sifatida).

Tezlik uchun (TTMediaBot dagi yondashuv):
  - yt-dlp har safar yangi jarayon sifatida emas, shu jarayon ichida
    ishlaydi: Python ishga tushishi, YouTube player JS ini yuklash va
    JS jumboqlarini yechish natijalari keyingi so'rovlar uchun keshlanadi;
  - havolalar oldindan olinadi (prefetch): /n va /b bosilganda URL tayyor
    turadi va trek deyarli darhol almashadi.

Mijoz tanlash (serverda o'lchangan):
  - `web_embedded` — `available_at` kutishisiz, ~2 s;
  - `web`, `web_safari`, `mweb`, `web_music` — har trekda ~5 s majburiy kutish.
  Asosiy mijoz ishlamasa (masalan, video embed qilishni taqiqlagan) zaxira
  mijozga o'tamiz va kerak bo'lsa `available_at` gacha kutamiz.
"""
from __future__ import annotations

import os
import shutil
import threading
import time
import urllib.parse
from concurrent.futures import Future, ThreadPoolExecutor

import yt_dlp

from ..config import StreamConfig
from ..logger import get_logger
from .errors import N_, PlayerError
from .track import (DEFAULT_TTL, KIND_DEFAULT, KIND_LIVE, YT_URL_RE, Entry, Stream,
                    clean_watch_url, yt_entry)

log = get_logger("player.youtube")

SEARCH_TIMEOUT = 30
PLAYLIST_LIMIT = 200


class _Silent:
    """yt-dlp xabarlarini bizning logga yo'naltiradi (ekranni ifloslamaydi)."""

    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        log.debug("yt-dlp: %s", msg)

    def error(self, msg):
        log.debug("yt-dlp: %s", msg)


class YouTubeResolver:
    def __init__(self, cfg: StreamConfig):
        self.cfg = cfg
        self._local = threading.local()
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="yt")
        self._lock = threading.Lock()
        self._cache: dict[str, Future] = {}


    def _argv(self, client: str) -> list[str]:
        c = self.cfg
        argv = ["--quiet", "--no-warnings", "--no-playlist", "-f", c.format]
        if c.cookies_file:
            argv += ["--cookies", c.cookies_file]
        if c.node_path:
            argv += ["--js-runtimes", f"node:{c.node_path}"]
        if client:
            argv += ["--extractor-args", f"youtube:player_client={client}"]
        if c.pot_base_url:
            argv += ["--extractor-args",
                     f"youtubepot-bgutilhttp:base_url={c.pot_base_url}"]
        return argv

    def _ydl(self, kind: str) -> yt_dlp.YoutubeDL:
        """Har bir ip uchun alohida, qayta ishlatiladigan YoutubeDL.

        YoutubeDL ip-xavfsiz emas, lekin bitta ip ichida qayta ishlatish
        tezlikning asosiy manbai (player JS va yechimlar keshi).
        """
        cache = self._local.__dict__.setdefault("ydl", {})
        if kind not in cache:
            client = {
                "search": self.cfg.player_client,
                "main": self.cfg.player_client,
                "fallback": self.cfg.fallback_client,
            }[kind]
            opts = yt_dlp.parse_options(self._argv(client)).ydl_opts
            opts.update(skip_download=True, logger=_Silent(), noprogress=True,
                        socket_timeout=10, ignoreerrors=False)
            if kind == "search":
                opts["extract_flat"] = "in_playlist"
            cache[kind] = yt_dlp.YoutubeDL(opts)
        return cache[kind]


    def search(self, query: str, limit: int) -> list[Entry]:
        query = query.strip()
        if not query:
            return []
        if YT_URL_RE.search(query) or _is_playlist(query):
            return self.extract(query)
        fut = self._pool.submit(self._search, query, limit)
        return fut.result(timeout=SEARCH_TIMEOUT)

    def extract(self, url: str) -> list[Entry]:
        """Havoladan treklar: YouTube video/pleylist yoki yt-dlp biladigan boshqa sayt."""
        if YT_URL_RE.search(url) and not _is_playlist(url):
            vid = _video_id(clean_watch_url(url))
            if vid:
                return [yt_entry(vid)]
        fut = self._pool.submit(self._extract, url)
        return fut.result(timeout=SEARCH_TIMEOUT)

    def _extract(self, url: str) -> list[Entry]:
        t = time.monotonic()
        info = self._ydl("search").extract_info(url, download=False, process=True)
        entries: list[Entry] = []
        items = (info or {}).get("entries")
        for e in (items if items is not None else [info]):
            if not e:
                continue
            entry = _entry_from_info(e)
            if entry is not None:
                entries.append(entry)
            if len(entries) >= PLAYLIST_LIMIT:
                break
        log.info("havola '%s': %d trek (%.1f s)", url[:60], len(entries), time.monotonic() - t)
        return entries

    def _search(self, query: str, limit: int) -> list[Entry]:
        t = time.monotonic()
        info = self._ydl("search").extract_info(
            f"ytsearch{max(1, limit)}:{query}", download=False
        )
        entries: list[Entry] = []
        seen: set[str] = set()
        for e in (info or {}).get("entries") or []:
            vid = (e or {}).get("id")
            if not vid or vid in seen:
                continue
            seen.add(vid)
            entries.append(yt_entry(vid, e.get("title") or "", float(e.get("duration") or 0)))
        log.info("qidiruv '%s': %d natija (%.1f s)", query, len(entries),
                 time.monotonic() - t)
        return entries


    def get(self, entry: Entry) -> Future:
        """Oqim havolasini qaytaradi (keshdan yoki yangidan olib)."""
        key = entry.key
        with self._lock:
            fut = self._cache.get(key)
            if fut is not None:
                if not fut.done():
                    return fut
                if fut.exception() is None and fut.result().fresh():
                    return fut
            fut = self._pool.submit(self._resolve, entry)
            self._cache[key] = fut
            if len(self._cache) > 64:
                for k in list(self._cache)[:16]:
                    if self._cache[k].done():
                        self._cache.pop(k, None)
            return fut

    def prefetch(self, entry: Entry) -> None:
        self.get(entry)

    def invalidate(self, entry: Entry) -> None:
        with self._lock:
            self._cache.pop(entry.key, None)

    def _resolve(self, entry: Entry) -> Stream:
        url = entry.url or f"https://www.youtube.com/watch?v={entry.id}"
        video_id = entry.id or url
        errors: list[str] = []
        kinds = ["main"]
        if self.cfg.fallback_client and self.cfg.fallback_client != self.cfg.player_client:
            kinds.append("fallback")

        for kind in kinds:
            t = time.monotonic()
            try:
                info = self._ydl(kind).extract_info(url, download=False)
            except Exception as exc:
                errors.append(_short(exc))
                log.debug("%s mijozi %s ni ocholmadi: %s", kind, video_id, exc)
                continue
            stream = _to_stream(info)
            if stream is None:
                errors.append("oqim havolasi yo'q")
                continue
            stream.client = self.cfg.player_client if kind == "main" else self.cfg.fallback_client

            wait = _available_in(info)
            if wait > 0:
                log.info("YouTube %.1f s kutishni talab qildi (%s)", wait, stream.client)
                time.sleep(min(wait, 15))

            log.info("havola tayyor: %s [%s, %.1f s]", stream.title[:50] or video_id,
                     stream.client, time.monotonic() - t)
            return stream

        raise PlayerError(N_("Cannot open the stream: {}"),
                          errors[-1] if errors else "no stream URL")

    def download(self, entry: Entry, directory: str, video: bool = False) -> str:
        """/dl: faylni yuklab oladi (yuklash jarayonida chaqiriladi).

        Audio: mp3 (ffmpeg bilan o'giriladi; ffmpeg yo'q bo'lsa m4a/asl format).
        video=True (/dl mp4): 720p gacha mp4 video ovozi bilan.
        """
        url = entry.url or f"https://www.youtube.com/watch?v={entry.id}"
        opts = yt_dlp.parse_options(self._argv(self.cfg.player_client)).ydl_opts
        opts.update(logger=_Silent(), noprogress=True, socket_timeout=20,
                    outtmpl={"default": os.path.join(directory, "%(title).150B.%(ext)s")},
                    restrictfilenames=False, windowsfilenames=True)
        ffmpeg = bool(shutil.which("ffmpeg"))
        if video:
            opts["format"] = ("best[height<=720][ext=mp4][acodec!=none]/"
                              "best[height<=720][acodec!=none]/18/best")
            if ffmpeg:
                opts["merge_output_format"] = "mp4"
                opts["postprocessors"] = [{"key": "FFmpegVideoRemuxer",
                                           "preferedformat": "mp4"}]
        else:
            opts["format"] = "bestaudio/18/best"
            if ffmpeg:
                opts["postprocessors"] = [{"key": "FFmpegExtractAudio",
                                           "preferredcodec": "mp3",
                                           "preferredquality": "192"}]
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            path = ""
            for d in info.get("requested_downloads") or []:
                path = d.get("filepath") or path
            path = path or ydl.prepare_filename(info)
        if not os.path.isfile(path):
            raise RuntimeError("yuklangan fayl topilmadi")
        return path

    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)


def _is_playlist(url: str) -> bool:
    if not url.startswith(("http://", "https://")):
        return False
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    lst = (q.get("list") or [""])[0]
    return bool(lst) and not lst.startswith("RD") and "youtube" in url or "/playlist" in url


def _entry_from_info(e: dict) -> Entry | None:
    extractor = (e.get("ie_key") or e.get("extractor_key") or e.get("extractor") or "").lower()
    vid = e.get("id")
    url = e.get("webpage_url") or e.get("url") or ""
    title = e.get("title") or ""
    duration = float(e.get("duration") or 0)
    if extractor.startswith("youtube") and vid and len(str(vid)) == 11:
        return yt_entry(str(vid), title, duration)
    if not url:
        return None
    kind = KIND_LIVE if e.get("is_live") else KIND_DEFAULT
    return Entry(service="yt", id=url, title=title or url, duration=duration, url=url,
                 kind=kind)


def _video_id(url: str) -> str:
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    return (q.get("v") or [""])[0]


def _to_stream(info: dict | None) -> Stream | None:
    if not info:
        return None
    fmt = info
    if not fmt.get("url") and info.get("requested_formats"):
        fmt = info["requested_formats"][0]
    url = fmt.get("url")
    if not url:
        return None
    return Stream(
        url=url,
        headers=dict(fmt.get("http_headers") or info.get("http_headers") or {}),
        title=info.get("title") or "",
        duration=float(info.get("duration") or 0),
        expires_at=_expires(url),
        kind=KIND_LIVE if info.get("is_live") else KIND_DEFAULT,
    )


def _available_in(info: dict) -> float:
    fmts = info.get("requested_formats") or [info]
    at = max((f.get("available_at") or 0) for f in fmts)
    return at - time.time() if at else 0.0


def _expires(url: str) -> float:
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    try:
        return float((q.get("expire") or [""])[0])
    except ValueError:
        return time.time() + DEFAULT_TTL


def _short(exc: Exception) -> str:
    msg = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
    if "] " in msg and msg.startswith("ERROR"):
        msg = msg.split(": ", 2)[-1]
    return msg[:200]

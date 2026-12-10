"""TeamTalk AI bot: Gemini bilan suhbat + TTMediaBot imkoniyatlari bilan media pleyer.

Iplar:
  asosiy   — TeamTalk hodisa sikli; SDK chaqiruvlari faqat shu yerda
  cmd-*    — buyruqlar (har biri alohida; Gemini ni kutmaydi)
  ai-*     — Gemini so'rovlari (sekin bo'lishi mumkin)
  player   — pleyer holatini kuzatadi (status, uzatish)
"""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import Future
from datetime import datetime
from typing import Any, Callable

from . import i18n
from .ai import make_chat
from .ai.dispatcher import ChatDispatcher
from .commands import CommandProcessor
from .commands.base import Ctx
from .config import Config
from .events import EventHandlers
from .i18n import N_, tr
from .logger import get_logger
from .player.manager import PlayerManager
from .player.track import KIND_DIRECT, KIND_LIVE, KIND_LOCAL, Track, _fmt_time
from .settings import SettingsStore
from .sound_devices import pick
from .tt.sdk import TextMsgType, buildTextMessage, sdk_version, tt, ttstr
from .tt.sound import input_devices

log = get_logger("bot")

RECONNECT_DELAY = 5.0
EVENT_WAIT_MS = 50
USERTYPE_DEFAULT = 0x01
USERTYPE_ADMIN = 0x02
USERRIGHTS_DEFAULT = (0x00000001 | 0x00000002 | 0x00000004 | 0x00000200 | 0x00000400 |
                      0x00001000 | 0x00002000 | 0x00004000 | 0x00008000 | 0x00010000 |
                      0x00020000 | 0x00400000 | 0x00800000)
USERRIGHTS_ALL = 0xFFFFFFFF
BANTYPE_IPADDR = 0x02
BANTYPE_USERNAME = 0x04
USERRIGHT_UPLOAD_FILES = 0x00000200
GENDER_BITS = {"m": 0, "f": 256, "n": 4096}
EXIT_QUIT = 64


class TTBot(tt.TeamTalk):
    def __init__(self, cfg: Config):
        super().__init__()
        self.cfg = cfg
        self.settings = SettingsStore(cfg)
        self._set_language(self.settings.language)

        self._running = False
        self._main_thread = threading.get_ident()
        self._my_user_id = 0
        self._logged_in = False
        self._in_channel = False
        self._reconnect_at = 0.0
        self._transmitting = False
        self._manual_tx = False
        self._track = Track()
        self._connected_at = 0.0
        self._user_rights = 0
        self._user_type = 0
        self.restart_requested = False
        self._join_target: tuple[str, str] = (cfg.tt.channel or "/", cfg.tt.channel_password)
        self._start_commands_done = False
        self._player_ready = False
        self._exit_request: tuple[str, float] | None = None
        self._uptime_ms = 0
        self._uptime_at = 0.0
        self._stats_asked = 0.0
        self._stats_cmd = 0
        self._login_times: dict[int, float] = {}
        self._cmd_waiters: dict[int, Future] = {}
        self._uploads: dict[str, Future] = {}
        self._accounts: list[str] = []
        self._bans: list[dict] = []

        self._partial: dict[tuple, list[str]] = {}
        self._outbox: queue.Queue[tuple[int, int, int, str]] = queue.Queue()
        self._actions: queue.Queue[Callable[[], None]] = queue.Queue()

        self.processor = CommandProcessor(self)
        self._chat = ChatDispatcher(self._handle_chat, workers=cfg.ai.workers)
        self.events = EventHandlers(cfg.root, cfg.bot.event_handlers_file)
        if self.settings.event_handling:
            self.events.load()

        cfg.player.default_service = self.settings.default_service or "yt"
        self.player = PlayerManager(cfg, on_status_change=self._on_status_change,
                                    on_ready=self._on_player_ready)
        self.ai = make_chat(cfg.ai, self._player_state, cfg.command_prefix,
                            server_provider=self._server_state,
                            commands_provider=self._commands_reference,
                            max_volume=cfg.player.max_volume)


    def run_forever(self) -> int:
        log.info("TeamTalk SDK %s, til: %s", sdk_version(), i18n.get_language())
        self._running = True
        self._main_thread = threading.get_ident()

        self.player.start()
        self._init_sound()
        self._connect()

        try:
            while self._running:
                self.runEventLoop(EVENT_WAIT_MS)
                self._drain(self._actions)
                self._flush_outbox()
                self._maybe_reconnect()
                if self._exit_request and time.monotonic() >= self._exit_request[1]:
                    break
        except KeyboardInterrupt:
            log.info("to'xtatish so'raldi")
        finally:
            self._flush_outbox()
            self.shutdown()

        if self._exit_request and self._exit_request[0] == "restart":
            self.restart_requested = True
        if self._exit_request and self._exit_request[0] == "quit":
            return EXIT_QUIT
        return 0

    def shutdown(self) -> None:
        if not self._running:
            return
        self._running = False
        log.info("yopilmoqda...")
        self.processor.shutdown()
        self._chat.shutdown()
        self.player.shutdown()
        self.player.join(timeout=6)
        try:
            if self._transmitting:
                self.enableVoiceTransmission(False)
            self.disconnect()
        except Exception:
            pass

    def request_exit(self, restart: bool) -> None:
        """/rs, /q: javob yuborilishi uchun biroz kutib to'xtaymiz."""
        self._exit_request = ("restart" if restart else "quit", time.monotonic() + 1.0)

    @staticmethod
    def restart_process() -> None:
        log.info("qayta ishga tushirilmoqda")
        args = [sys.executable, *sys.argv]
        if sys.platform == "win32":
            subprocess.Popen(args)
            return
        os.execv(sys.executable, args)

    def _set_language(self, language: str) -> None:
        for lang in (language, "uz", "en"):
            try:
                i18n.set_language(lang)
                return
            except LookupError:
                continue


    def on_main(self, fn: Callable[[], Any], timeout: float = 10.0) -> Any:
        """SDK bilan ishlashni asosiy ipda bajaradi va natijani qaytaradi."""
        if threading.get_ident() == self._main_thread:
            return fn()
        fut: Future = Future()

        def run() -> None:
            try:
                fut.set_result(fn())
            except Exception as exc:
                fut.set_exception(exc)

        self._actions.put(run)
        return fut.result(timeout=timeout)

    def _send_cmd(self, fn: Callable[[], int]) -> tuple[int, Future]:
        """TeamTalk buyrug'ini asosiy ipda yuboradi; natija Future ga tushadi.

        Future shu ipning o'zida ro'yxatga olinadi, shuning uchun javob
        (onCmdError/onCmdProcessing) undan oldin kelib qolmaydi.
        """
        def run() -> tuple[int, Future]:
            fut: Future = Future()
            cmd = fn()
            if cmd > 0:
                self._cmd_waiters[cmd] = fut
            else:
                fut.set_result("command was not sent")
            return cmd, fut

        return self.on_main(run)

    def _wait_cmd(self, cmd: int, fut: Future, timeout: float = 10.0) -> str | None:
        """None — muvaffaqiyat, aks holda xato matni."""
        try:
            return fut.result(timeout=timeout)
        except Exception:
            return None
        finally:
            self._cmd_waiters.pop(cmd, None)


    def _init_sound(self) -> None:
        """TTMediaBot: SoundDeviceManager — kirish qurilmasi .env dagi raqam bo'yicha."""
        value = self.cfg.sound_devices.input_device
        devices = input_devices(self)
        dev = pick(devices, value)
        if dev is None:
            log.error("SOUND_INPUT_DEVICE=%s noto'g'ri: bunday kirish qurilmasi yo'q. "
                      "Mavjudlari:", value)
            for d in devices:
                log.error("  %s", d)
            log.error("Bot ovoz uzatmaydi; .env dagi SOUND_INPUT_DEVICE ni to'g'rilang "
                      "(python run.py devices).")
            return
        if self.initSoundInputDevice(dev.id):
            log.info("kirish qurilmasi: %s (id %s)", dev, dev.id)
        else:
            log.error("kirish qurilmasini ochib bo'lmadi: %s", dev)


    def _on_player_ready(self) -> None:
        self._player_ready = True
        self._actions.put(self._maybe_run_start_commands)

    def _on_status_change(self, track: Track) -> None:
        """Pleyer ipidan chaqiriladi (TTMediaBot: TTPlayerConnector)."""
        def apply() -> None:
            self._track = track
            invalidate = getattr(self.ai, "invalidate_context", None)
            if invalidate is not None:
                invalidate()
            self._set_transmission(track.state == "playing" or self._manual_tx)
            self.apply_status()
            self.events.dispatch("track_changed", self, track)

        self._actions.put(apply)

    def _status_text(self) -> str:
        t = self._track
        if t.state == "playing":
            return tr("Playing: {track_name}").format(track_name=t.title)
        if t.state == "paused":
            return tr("Paused: {track_name}").format(track_name=t.title)
        if self._manual_tx:
            return tr("Voice transmission enabled")
        return self.settings.status

    def apply_status(self) -> None:
        """Bot statusi: trek nomi yoki /cs matni, /cg jinsi bilan."""
        def run() -> None:
            if not self._logged_in:
                return
            mode = GENDER_BITS.get(self.settings.gender, 4096)
            try:
                self.doChangeStatus(mode, ttstr(self._status_text()[:250]))
            except Exception:
                log.exception("statusni o'zgartirib bo'lmadi")

        self.on_main(run)

    def _set_transmission(self, enable: bool) -> None:
        if enable == self._transmitting:
            return
        if enable and not self._in_channel:
            return
        if self.enableVoiceTransmission(enable):
            self._transmitting = enable
            log.info("kanalga uzatish: %s", "YONDI" if enable else "O'CHDI")
        else:
            log.warning("uzatishni %s qilib bo'lmadi", "yoqib" if enable else "o'chirib")

    def toggle_voice_transmission(self) -> bool:
        """/va: ovoz uzatishni qo'lda yoqish/o'chirish."""
        def run() -> bool:
            self._manual_tx = not self._manual_tx
            self._set_transmission(self._manual_tx or self._track.state == "playing")
            self.apply_status()
            return self._manual_tx

        return self.on_main(run)


    def _connect(self) -> None:
        c = self.cfg.tt
        log.info("ulanilmoqda: %s:%s (udp %s)", c.host, c.tcp_port, c.udp_port)
        self._logged_in = self._in_channel = False
        if not self.connect(
            ttstr(c.host), c.tcp_port, c.udp_port, 0, 0, c.encrypted
        ):
            log.error("connect() muvaffaqiyatsiz")
            self._schedule_reconnect()

    def _schedule_reconnect(self) -> None:
        self._reconnect_at = time.monotonic() + RECONNECT_DELAY
        log.info("%.0f sekunddan keyin qayta ulanaman", RECONNECT_DELAY)

    def _maybe_reconnect(self) -> None:
        if self._reconnect_at and time.monotonic() >= self._reconnect_at:
            self._reconnect_at = 0.0
            try:
                self.disconnect()
            except Exception:
                pass
            self._connect()

    @property
    def nickname(self) -> str:
        return self.settings.nickname or self.cfg.tt.nickname


    def onConnectSuccess(self) -> None:
        c = self.cfg.tt
        log.info("ulandi, kirilmoqda (%s)", self.nickname)
        self.doLogin(
            ttstr(self.nickname), ttstr(c.username), ttstr(c.password),
            ttstr(c.client_name),
        )

    def onConnectFailed(self) -> None:
        log.error("ulanish muvaffaqiyatsiz")
        self._schedule_reconnect()

    def onConnectionLost(self) -> None:
        log.warning("ulanish uzildi")
        self._transmitting = False
        self._logged_in = self._in_channel = False
        self.events.dispatch("connection_lost", self)
        self._schedule_reconnect()

    def onConnectCryptError(self, clienterrormsg) -> None:
        log.error("shifrlash xatosi: %s", ttstr(clienterrormsg.szErrorMsg))
        self._schedule_reconnect()

    def onCmdMyselfLoggedIn(self, userid, useraccount) -> None:
        self._my_user_id = userid
        self._logged_in = True
        self._user_rights = int(useraccount.uUserRights)
        self._user_type = int(useraccount.uUserType)
        self._connected_at = time.time()
        self._login_times.clear()
        log.info("kirdim (userid=%s)", userid)
        self._join_channel(*self._join_target)
        self._set_transmission(self._track.state == "playing" or self._manual_tx)
        self.apply_status()
        self._query_stats()
        self.events.dispatch("connected", self)
        self._maybe_run_start_commands()

    def onCmdMyselfLoggedOut(self) -> None:
        log.info("chiqdim")
        self._logged_in = self._in_channel = False

    def onCmdSuccess(self, cmdid) -> None:
        fut = self._cmd_waiters.get(cmdid)
        if fut is not None and not fut.done():
            fut.set_result(None)

    def onCmdProcessing(self, cmdid, complete) -> None:
        if complete:
            self.onCmdSuccess(cmdid)

    def onCmdError(self, cmdid, errmsg) -> None:
        text = ttstr(errmsg.szErrorMsg)
        fut = self._cmd_waiters.get(cmdid)
        if fut is not None and not fut.done():
            fut.set_result(text or "error")
            return
        if cmdid and cmdid == self._stats_cmd:
            log.debug("server statistikasi berilmadi: %s", text)
            return
        log.error("buyruq xatosi: %s", text)

    def onCmdMyselfKickedFromChannel(self, channelid, user) -> None:
        log.warning("kanaldan chiqarildim")
        self._in_channel = False
        self._transmitting = False

    def onCmdUserLoggedIn(self, user) -> None:
        if time.time() - self._connected_at > 5:
            self._login_times[user.nUserID] = time.time()
            self.events.dispatch("user_logged_in", self, user)

    def onCmdUserLoggedOut(self, user) -> None:
        self._login_times.pop(user.nUserID, None)
        self.events.dispatch("user_logged_out", self, user)

    def onCmdUserJoinedChannel(self, user) -> None:
        if time.time() - self._connected_at > 5:
            self.events.dispatch("user_joined_channel", self, user)

    def onCmdUserLeftChannel(self, channelid, user) -> None:
        self.events.dispatch("user_left_channel", self, user)

    def onServerStatistics(self, stats) -> None:
        self._uptime_ms = int(stats.nUptimeMSec)
        self._uptime_at = time.monotonic()

    def onCmdFileNew(self, remotefile) -> None:
        name = ttstr(remotefile.szFileName)
        fut = self._uploads.get(name)
        if fut is not None and not fut.done() and \
                ttstr(remotefile.szUsername) == self.cfg.tt.username:
            fut.set_result((remotefile.nChannelID, remotefile.nFileID))

    def onInternalError(self, clienterrormsg) -> None:
        log.error("ichki xato: %s", ttstr(clienterrormsg.szErrorMsg))

    def onCmdUserTextMessage(self, textmessage) -> None:
        self._handle_text_message(textmessage)


    def _join_channel(self, channel: str, password: str) -> int:
        chan_id = int(channel) if str(channel).isdigit() else \
            self.getChannelIDFromPath(ttstr(channel or "/"))
        if chan_id <= 0:
            chan_id = self.getRootChannelID()
            log.warning("'%s' kanali topilmadi, root kanalga kiraman", channel)
        cmd = self.doJoinChannelByID(chan_id, ttstr(password))
        if cmd > 0:
            self._in_channel = True
            log.info("kanalga kirilmoqda: %s (id=%s)", channel, chan_id)
        else:
            log.error("kanalga kirib bo'lmadi: %s", channel)
        return cmd

    def join_channel(self, channel: str, password: str) -> str:
        """/jc: kanal nomi/yo'li yoki ID si, parol "|" dan keyin."""
        if not channel:
            channel, password = self.cfg.tt.channel or "/", self.cfg.tt.channel_password

        def resolve() -> int:
            if channel.isdigit():
                return int(channel) if ttstr(self.getChannel(int(channel)).szName) or \
                    int(channel) == self.getRootChannelID() else 0
            path = channel if channel.startswith("/") else f"/{channel}"
            if not path.endswith("/"):
                path += "/"
            return self.getChannelIDFromPath(ttstr(path)) or \
                self.getChannelIDFromPath(ttstr(channel))

        chan_id = self.on_main(resolve)
        if chan_id <= 0:
            return tr("This channel does not exist")
        cmd, fut = self._send_cmd(lambda: self.doJoinChannelByID(chan_id, ttstr(password)))
        error = self._wait_cmd(cmd, fut)
        if error:
            return tr("Error joining channel: {error}").format(error=error)
        self._join_target = (str(chan_id), password)
        self._in_channel = True
        if self._track.state == "playing":
            self.on_main(lambda: self._set_transmission(True))
        return tr("Joined the channel")

    def current_channel_id(self) -> int:
        try:
            return self.on_main(self.getMyChannelID)
        except Exception:
            return 0

    def my_user_id(self) -> int:
        return self._my_user_id

    def change_nickname(self, nick: str) -> None:
        self.on_main(lambda: self.doChangeNickname(ttstr(nick)))


    def create_account(self, username: str, password: str, admin: bool = False) -> str:
        """/ac: serverda akkaunt yaratish (bot akkaunti server admini bo'lishi kerak)."""
        acc = tt.UserAccount()
        acc.szUsername = ttstr(username)
        acc.szPassword = ttstr(password)
        acc.uUserType = USERTYPE_ADMIN if admin else USERTYPE_DEFAULT
        acc.uUserRights = USERRIGHTS_ALL if admin else USERRIGHTS_DEFAULT
        acc.szNote = ttstr("created by bot")
        acc.szInitChannel = ttstr("")
        cmd, fut = self._send_cmd(lambda: self.doNewUserAccount(acc))
        error = self._wait_cmd(cmd, fut)
        if error:
            return tr("Error: {}").format(error)
        log.info("akkaunt yaratildi: %s%s", username, " (admin)" if admin else "")
        return tr("Account {} created").format(username)

    def delete_account(self, username: str) -> str:
        cmd, fut = self._send_cmd(lambda: self.doDeleteUserAccount(ttstr(username)))
        error = self._wait_cmd(cmd, fut)
        if error:
            return tr("Error: {}").format(error)
        log.info("akkaunt o'chirildi: %s", username)
        return tr("Account {} deleted").format(username)

    def list_accounts(self) -> str:
        self._accounts = []
        cmd, fut = self._send_cmd(lambda: self.doListUserAccounts(0, 1000))
        error = self._wait_cmd(cmd, fut)
        if error:
            return tr("Error: {}").format(error)
        accounts = sorted(self._accounts, key=str.lower)
        if not accounts:
            return tr("The list is empty")
        return tr("Accounts ({}): {}").format(len(accounts), ", ".join(accounts))

    def onUserAccount(self, useraccount) -> None:
        name = ttstr(useraccount.szUsername) or "<Anonymous>"
        if int(useraccount.uUserType) & USERTYPE_ADMIN:
            name += " (admin)"
        self._accounts.append(name)

    def _find_user(self, query: str):
        """Taxallus, login yoki #ID bo'yicha onlayn foydalanuvchi (asosiy ipda)."""
        q = query.strip().lstrip("@")
        users = [u for u in self.getServerUsers() if u.nUserID != self._my_user_id]
        if q.startswith("#") and q[1:].isdigit():
            uid = int(q[1:])
            return next((u for u in users if u.nUserID == uid), None), []
        low = q.lower()
        exact = [u for u in users if ttstr(u.szNickname).strip().lower() == low or
                 ttstr(u.szUsername).lower() == low]
        if len(exact) == 1:
            return exact[0], []
        part = exact or [u for u in users if low in ttstr(u.szNickname).lower()]
        if len(part) == 1:
            return part[0], []
        return None, part

    def _moderate(self, query: str, ban: bool, by: str) -> str:
        def run() -> tuple[str, int, int]:
            user, many = self._find_user(query)
            if user is None:
                if many:
                    names = ", ".join(f"{ttstr(u.szNickname)} (#{u.nUserID})" for u in many[:8])
                    return "many:" + names, 0, 0
                return "none", 0, 0
            if int(user.uUserType) & USERTYPE_ADMIN:
                return "admin:" + ttstr(user.szNickname), 0, 0
            name = ttstr(user.szNickname) or ttstr(user.szUsername)
            ban_cmd = 0
            if ban:
                ban_cmd = self.doBanUserEx(user.nUserID, BANTYPE_IPADDR | BANTYPE_USERNAME)
                if ban_cmd > 0:
                    self._cmd_waiters[ban_cmd] = Future()
            kick_cmd = self.doKickUser(user.nUserID, 0)
            if kick_cmd > 0:
                self._cmd_waiters[kick_cmd] = Future()
            return "ok:" + name, ban_cmd, kick_cmd

        status, ban_cmd, kick_cmd = self.on_main(run)
        kind, _, detail = status.partition(":")
        if kind == "none":
            return tr("User not found: {}").format(query)
        if kind == "many":
            return tr("Several users match, be more precise: {}").format(detail)
        if kind == "admin":
            return tr("Server administrators cannot be kicked or banned: {}").format(detail)
        for cmd in (ban_cmd, kick_cmd):
            if cmd > 0:
                error = self._wait_cmd(cmd, self._cmd_waiters.get(cmd) or Future(), 10)
                if error:
                    return tr("Error: {}").format(error)
        log.info("%s: %s (%s)", "ban" if ban else "kick", detail, by)
        if ban:
            return tr("{} is banned and kicked from the server").format(detail)
        return tr("{} is kicked from the server").format(detail)

    def kick_user(self, query: str, by: str = "") -> str:
        """/kick: serverdan chiqarish (bot akkaunti server admini bo'lishi kerak)."""
        return self._moderate(query, ban=False, by=by)

    def ban_user(self, query: str, by: str = "") -> str:
        """/ban: IP va login bo'yicha ban + serverdan chiqarish."""
        return self._moderate(query, ban=True, by=by)

    def _fetch_bans(self) -> list[dict] | str:
        self._bans = []
        cmd, fut = self._send_cmd(lambda: self.doListBans(0, 0, 1000))
        error = self._wait_cmd(cmd, fut)
        return tr("Error: {}").format(error) if error else list(self._bans)

    def onBannedUser(self, banneduser) -> None:
        self._bans.append({
            "ip": ttstr(banneduser.szIPAddress), "nick": ttstr(banneduser.szNickname),
            "username": ttstr(banneduser.szUsername), "types": int(banneduser.uBanTypes),
            "channel": ttstr(banneduser.szChannelPath), "time": ttstr(banneduser.szBanTime),
            "owner": ttstr(banneduser.szOwner),
        })

    def list_bans(self) -> str:
        bans = self._fetch_bans()
        if isinstance(bans, str):
            return bans
        if not bans:
            return tr("The list is empty")
        lines = [tr("Bans ({}):").format(len(bans))]
        for b in bans[:30]:
            who = b["nick"] or b["username"] or "?"
            lines.append(f"{who} | {b['username'] or '-'} | {b['ip'] or '-'} | {b['time']}")
        return "\n".join(lines)

    def unban(self, query: str) -> str:
        bans = self._fetch_bans()
        if isinstance(bans, str):
            return bans
        q = query.strip().lower()
        found = [b for b in bans if q in (b["ip"].lower(), b["username"].lower(),
                                          b["nick"].lower())]
        if not found:
            return tr("No ban found for {}").format(query)
        for b in found:
            def run(b=b) -> tuple[int, Future]:
                bu = tt.BannedUser()
                bu.szIPAddress = ttstr(b["ip"])
                bu.szUsername = ttstr(b["username"])
                bu.szNickname = ttstr(b["nick"])
                bu.szChannelPath = ttstr(b["channel"])
                bu.uBanTypes = b["types"]
                return self.doUnbanUserEx(bu)
            cmd, fut = self._send_cmd(run)
            error = self._wait_cmd(cmd, fut)
            if error:
                return tr("Error: {}").format(error)
        log.info("unban: %s (%d ta)", query, len(found))
        return tr("Ban removed: {}").format(query)

    def broadcast(self, text: str) -> str:
        """/bm: serverdagi hammaga xabar (USERRIGHT_TEXTMESSAGE_BROADCAST)."""
        def run() -> None:
            for part in buildTextMessage(text, TextMsgType.MSGTYPE_BROADCAST):
                self.doTextMessage(part)
        self.on_main(run)
        return tr("Broadcast message sent")


    def _handle_text_message(self, textmessage) -> None:
        msgtype = textmessage.nMsgType
        if msgtype not in (TextMsgType.MSGTYPE_USER, TextMsgType.MSGTYPE_CHANNEL):
            return

        from_id = textmessage.nFromUserID
        if from_id == self._my_user_id:
            return

        key = (msgtype, from_id, textmessage.nChannelID)
        chunks = self._partial.setdefault(key, [])
        chunks.append(ttstr(textmessage.szMessage))
        if textmessage.bMore:
            return
        self._partial.pop(key, None)

        text = "".join(chunks).strip()
        if not text:
            return
        self.events.dispatch("user_text_message", self, textmessage)

        username = ttstr(textmessage.szFromUsername)
        nickname = username or f"user{from_id}"
        user_type = 0
        user_channel = 0
        try:
            user = self.getUser(from_id)
            nickname = ttstr(user.szNickname) or nickname
            username = ttstr(user.szUsername) or username
            user_type = int(user.uUserType)
            user_channel = int(user.nChannelID)
        except Exception:
            pass

        is_private = msgtype == TextMsgType.MSGTYPE_USER
        target = (TextMsgType.MSGTYPE_USER, from_id, 0) if is_private else \
            (TextMsgType.MSGTYPE_CHANNEL, 0, textmessage.nChannelID)
        is_admin = bool(user_type & USERTYPE_ADMIN) or (bool(username) and
                                                        username in self.settings.admins)
        ctx = Ctx(
            bot=self, user_id=from_id, nickname=nickname, username=username,
            is_admin=is_admin, is_banned=username in self.settings.banned,
            user_channel=user_channel, is_private=is_private,
            channel_id=0 if is_private else textmessage.nChannelID,
            reply=lambda t, _target=target: self.send_text(*_target, t),
        )
        log.info("[%s] %s: %s", "shaxsiy" if is_private else "kanal", nickname, text)

        chat_mode = self.settings.chat_mode
        parsed = self.processor.parse(text, chat_mode=chat_mode)
        if parsed is not None:
            self.processor.submit(ctx, *parsed)
            return
        if not chat_mode:
            if is_private:
                ctx.reply(tr('Unknown command. Send "{prefix}h" for help.').format(
                    prefix=self.cfg.command_prefix))
            return

        if not is_private and self.cfg.channel_mode != "all":
            nick = self.nickname.lower()
            if nick and nick.split()[0] not in text.lower():
                return
        if not is_admin:
            if ctx.is_banned:
                if is_private:
                    ctx.reply(tr("You are banned"))
                return
            if self.processor.locked:
                if is_private:
                    ctx.reply(tr("Bot is locked"))
                return
        self._chat.submit(self.chat_key(ctx), ctx, text)

    def send_text(self, msgtype: int, to_user: int, channel_id: int, text: str) -> None:
        text = (text or "").strip()
        if text:
            self._outbox.put((msgtype, to_user, channel_id, text))

    def send_to_user(self, user_id: int, text: str) -> None:
        self.send_text(TextMsgType.MSGTYPE_USER, user_id, 0, text)

    def send_channel(self, text: str) -> None:
        """Bot turgan kanalga xabar."""
        chan = self.current_channel_id()
        if chan > 0:
            self.send_text(TextMsgType.MSGTYPE_CHANNEL, 0, chan, text)

    def announce(self, text: str) -> None:
        """Shaxsiy buyruqni kanalga e'lon qilish (/cm bilan boshqariladi)."""
        if self.settings.channel_messages:
            self.send_channel(text)

    @staticmethod
    def tt_text(value) -> str:
        return ttstr(value)

    def run_command(self, text: str, reply: Callable[[str], None] | None = None) -> None:
        """Admin nomidan buyruq bajarish (ishga tushish buyruqlari, hodisa ishlovchilari)."""
        parsed = self.processor.parse(text)
        if parsed is None:
            log.warning("buyruq emas: %s", text)
            return
        ctx = Ctx(bot=self, user_id=0, nickname="Startup", username="", is_admin=True,
                  is_banned=False, user_channel=0, is_private=False, channel_id=0,
                  reply=reply or (lambda t: log.info("[%s] %s", text, t)))
        self.processor.submit(ctx, *parsed)

    def _maybe_run_start_commands(self) -> None:
        if self._start_commands_done or not (self._logged_in and self._player_ready):
            return
        self._start_commands_done = True
        cmds = self.cfg.bot.start_commands
        if cmds:
            log.info("ishga tushish buyruqlari: %d ta", len(cmds))
        for c in cmds:
            self.run_command(c if c.startswith(self.cfg.command_prefix)
                             else self.cfg.command_prefix + c)

    def _flush_outbox(self) -> None:
        while True:
            try:
                msgtype, to_user, channel_id, text = self._outbox.get_nowait()
            except queue.Empty:
                return
            try:
                for part in buildTextMessage(
                    text, msgtype, nToUserID=to_user, nChannelID=channel_id
                ):
                    self.doTextMessage(part)
            except Exception:
                log.exception("xabar yuborilmadi")

    @staticmethod
    def _drain(q: queue.Queue) -> None:
        while True:
            try:
                fn = q.get_nowait()
            except queue.Empty:
                return
            try:
                fn()
            except Exception:
                log.exception("kechiktirilgan ish xatosi")


    def chat_key(self, ctx: Ctx) -> str:
        return f"user:{ctx.user_id}" if ctx.is_private else f"chan:{ctx.channel_id}"

    def _handle_chat(self, key: str, items: list[tuple[Ctx, str]]) -> None:
        """Navbatdan: bir odamning ketma-ket xabarlari bitta so'rovga birlashadi
        (huquqlar har odamniki bilan qoladi)."""
        groups: list[tuple[Ctx, list[str]]] = []
        for ctx, text in items:
            if groups and groups[-1][0].user_id == ctx.user_id:
                groups[-1] = (ctx, groups[-1][1] + [text])
            else:
                groups.append((ctx, [text]))
        if len(items) > 1:
            log.info("AI: %s — %d xabar %d so'rovga birlashtirildi", key, len(items),
                     len(groups))
        for ctx, texts in groups:
            self._run_chat(ctx, "\n".join(texts))

    def _run_chat(self, ctx: Ctx, text: str) -> None:
        speaker = ctx.nickname + (" (admin)" if ctx.is_admin else "")
        try:
            reply = self.ai.ask(self.chat_key(ctx), text, speaker=speaker,
                                tool_runner=lambda name, args: self._ai_tool(ctx, name, args))
        except Exception as exc:
            log.exception("AI xatosi")
            reply = tr("Error: {}").format(exc)
        ctx.reply(reply)

    def _is_admin_now(self, user_id: int, username: str) -> bool:
        """Admin huquqini shu zahoti qayta tekshiradi (server admini yoki bot admini)."""
        def check() -> bool:
            try:
                user = self.getUser(user_id)
                if int(user.uUserType) & USERTYPE_ADMIN:
                    return True
                name = ttstr(user.szUsername) or username
            except Exception:
                name = username
            return bool(name) and name in self.settings.admins
        try:
            return bool(self.on_main(check))
        except Exception:
            return False

    def _ai_tool(self, ctx: Ctx, name: str, args: dict) -> str:
        """Gemini chaqirgan amalni yozgan odamning huquqlari bilan bajaradi."""
        out: list[str] = []
        sub = Ctx(bot=self, user_id=ctx.user_id, nickname=ctx.nickname,
                  username=ctx.username, is_admin=ctx.is_admin, is_banned=ctx.is_banned,
                  user_channel=ctx.user_channel, is_private=ctx.is_private,
                  channel_id=ctx.channel_id, reply=out.append)

        def run(cmd: str, arg: str = "") -> str:
            command = self.processor.find(cmd)
            if command is None:
                return f"noma'lum buyruq: {cmd}"
            if command.admin:
                sub.is_admin = self._is_admin_now(ctx.user_id, ctx.username)
                if not sub.is_admin:
                    log.warning("AI: admin buyrug'i rad etildi (%s): %s", ctx.nickname, cmd)
                    return ("RAD ETILDI: bu admin buyrug'i, " + ctx.nickname +
                            " bot admini emas. Bajarilmadi.")
                log.info("AI admin buyrug'i (%s): %s %s", ctx.nickname, cmd,
                         "***" if cmd == "ac" else arg)
            res = self.processor.execute(sub, cmd, arg)
            texts = [t for t in out if t and t != tr("Searching...")] + ([res] if res else [])
            out.clear()
            return "\n".join(texts) or "bajarildi"

        log.info("AI amali (%s): %s %s", ctx.nickname, name, args)
        if name == "play_music":
            query = str(args.get("query") or "").strip()
            service = str(args.get("service") or "").strip().lower()
            if not query:
                return "query bo'sh"
            parts = []
            if service and service != self.settings.default_service:
                parts.append(run("sv", service))
            parts.append(run("p", query))
            return "\n".join(parts)
        if name == "queue_add":
            query = str(args.get("query") or "").strip()
            service = str(args.get("service") or "").strip().lower()
            if not query:
                return "query bo'sh"
            parts = []
            if service and service != self.settings.default_service:
                parts.append(run("sv", service))
            parts.append(run("qa", query))
            return "\n".join(parts)
        if name == "play_url":
            return run("u", str(args.get("url") or ""))
        if name == "run_command":
            parsed = self.processor.parse(str(args.get("command") or ""))
            if parsed is None:
                return "buyruq tanilmadi"
            return run(*parsed)
        return f"noma'lum amal: {name}"

    def _player_state(self) -> str:
        """AI ga kontekst sifatida beriladigan pleyer holati (+ radio ro'yxati)."""
        state = self.describe(language="uz")
        try:
            radios = self.player.call("radio_list")
        except Exception:
            radios = []
        if radios:
            state += "\nRadio kutubxonasi (" + str(len(radios)) + " ta): " + "; ".join(radios)
        return state

    def _commands_reference(self) -> str:
        return self.processor.reference("uz", self.cfg.command_prefix)


    def describe(self, language: str | None = None) -> str:
        """/np: hozir nima ijroda (berilgan tilda)."""
        t = (lambda m: i18n.tr_in(language, m)) if language else tr
        try:
            s = self.player.call("snapshot")
        except Exception as exc:
            return t(N_("Error: {}")).format(exc)
        from .commands.user import MODE_HELP

        tail = [t(N_("Volume: {}")).format(s["volume"]),
                t(N_("Mode: {}")).format(t(MODE_HELP.get(s["mode"], s["mode"]))),
                t(N_("Service: {}")).format(s["service"])]
        if s["speed"] and abs(s["speed"] - 1.0) > 0.01:
            tail.append(t(N_("Speed: {}")).format(s["speed"]))
        if s.get("pitch"):
            tail.append(t(N_("Key: {}")).format(f"{s['pitch']:+g}"))
        if s["state"] == "stopped" or not s["title"]:
            return " | ".join([t(N_("Nothing is playing"))] + tail)
        state = t(N_("Playing")) if s["state"] == "playing" else t(N_("Paused"))
        parts = [f"{s['title']} — {state}"]
        if s["duration"]:
            parts.append(f"{_fmt_time(s['position'])}/{_fmt_time(s['duration'])}")
        elif s["kind"] in (KIND_DIRECT, KIND_LIVE):
            parts.append(t(N_("live stream")))
        parts += tail
        if s["requested_by"]:
            parts.append(t(N_("Requested by: {}")).format(s["requested_by"]))
        if s.get("queue"):
            parts.append(t(N_("In queue: {}")).format("; ".join(s["queue"][:5])))
        if s["total"] > 1:
            parts.append(f"{s['index']}/{s['total']}")
        if s["url"]:
            parts.append(s["url"])
        return " | ".join(parts)

    def status_report(self) -> str:
        yes, no = tr("yes"), tr("no")
        return " | ".join([
            tr("Connected: {}").format(yes if self._logged_in else no),
            tr("In channel: {}").format(yes if self._in_channel else no),
            tr("Transmitting: {}").format(yes if self._transmitting else no),
            tr("Language: {}").format(i18n.get_language()),
            tr("AI model: {}").format(self.cfg.ai.model),
            self.describe(),
        ])

    def list_sound_devices(self) -> str:
        """devices: TTMediaBot dagidek raqamlangan chiqish va kirish qurilmalari."""
        try:
            outputs = self.player.call("output_devices")
        except Exception as exc:
            outputs = [tr("Error: {}").format(exc)]
        current = pick(self.on_main(lambda: input_devices(self)),
                       self.cfg.sound_devices.input_device)
        inputs = [str(d) + (" *" if current is not None and d.id == current.id else "")
                  for d in self.on_main(lambda: input_devices(self))]
        return "\n".join([tr("Output devices:"), *outputs[:25], "",
                          tr("Input devices:"), *inputs[:25]])

    def shorten(self, url: str) -> str:
        """/gl havolasini clck.ru bilan qisqartirish (BOT_SHORTEN_LINKS)."""
        if not self.cfg.bot.shorten_links:
            return url
        try:
            api = "https://clck.ru/--?url=" + urllib.parse.quote(url, safe="")
            with urllib.request.urlopen(api, timeout=5) as resp:
                short = resp.read().decode().strip()
            return short if short.startswith("http") else url
        except Exception:
            return url


    def start_download(self, ctx: Ctx, video: bool = False) -> str:
        if not (self._user_rights & USERRIGHT_UPLOAD_FILES or
                self._user_type & USERTYPE_ADMIN):
            return tr("Cannot upload file to channel")
        entry = self.player.call("current_entry")
        if entry is None:
            return tr("Nothing is playing")
        if entry.get("service") == "radio":
            return tr("This is not allowed for radio")
        if entry.get("kind") in (KIND_DIRECT, KIND_LIVE):
            return tr("Live streams cannot be downloaded")
        if video and entry.get("service") != "yt":
            return tr("Video can be downloaded only from YouTube")
        threading.Thread(target=self._download_and_upload, args=(ctx, entry, video),
                         name="download", daemon=True).start()
        return tr("Downloading video...") if video else tr("Downloading...")

    def _download_and_upload(self, ctx: Ctx, entry: dict, video: bool = False) -> None:
        tmp = tempfile.mkdtemp(prefix="ttbot-dl-")
        name = ""
        try:
            if entry.get("kind") == KIND_LOCAL:
                path = entry["url"]
            else:
                proc = subprocess.run(
                    [sys.executable, "-m", "src.player.download", tmp,
                     *(["mp4"] if video else [])],
                    input=json.dumps(entry), capture_output=True, text=True,
                    encoding="utf-8", cwd=str(self.cfg.root), timeout=900,
                )
                lines = [x for x in proc.stdout.strip().splitlines() if x.strip()]
                if proc.returncode != 0 or not lines:
                    err = (proc.stderr.strip().splitlines() or ["?"])[-1]
                    log.warning("yuklab olinmadi: %s", err)
                    ctx.reply(tr("Error: {}").format(err[:200]))
                    return
                path = lines[-1]
            name = os.path.basename(path)
            done: Future = Future()
            self._uploads[name] = done
            chan = self.current_channel_id()
            cmd, err_fut = self._send_cmd(lambda: self.doSendFile(chan, ttstr(path)))
            if cmd <= 0:
                ctx.reply(tr("Cannot upload file to channel"))
                return
            size_mb = os.path.getsize(path) / 1e6
            deadline = time.monotonic() + 60 + size_mb * 20
            while not done.done():
                if err_fut.done() and err_fut.result():
                    ctx.reply(tr("Error: {}").format(err_fut.result()))
                    return
                if time.monotonic() > deadline:
                    ctx.reply(tr("Error: {}").format("upload timeout"))
                    return
                time.sleep(0.2)
            self._cmd_waiters.pop(cmd, None)
            chan_id, file_id = done.result()
            log.info("/dl: %s kanalga yuklandi (file id %s)", name, file_id)
            ctx.reply(tr("Uploaded: {}").format(name))
            delay = self.cfg.bot.delete_uploaded_after
            if delay > 0:
                timer = threading.Timer(delay, lambda: self._actions.put(
                    lambda: self.doDeleteFile(chan_id, file_id)))
                timer.daemon = True
                timer.start()
        except Exception as exc:
            log.exception("/dl xatosi")
            ctx.reply(tr("Error: {}").format(exc))
        finally:
            if name:
                self._uploads.pop(name, None)
            shutil.rmtree(tmp, ignore_errors=True)


    def reload_event_handlers(self) -> None:
        if self.settings.event_handling:
            self.events.load()
        else:
            self.events.unload()


    def _query_stats(self) -> None:
        """Server ishlash vaqtini so'raydi (faqat admin huquqi bilan keladi)."""
        self._stats_asked = time.monotonic()
        try:
            self._stats_cmd = self.doQueryServerStats()
        except Exception:
            self._stats_cmd = 0

    def _server_state(self) -> str:
        try:
            return self.on_main(self._collect_server_state, timeout=5)
        except Exception as exc:
            log.warning("server holatini olib bo'lmadi: %s", exc)
            return "noma'lum"

    def _collect_server_state(self) -> str:
        if not self._logged_in:
            return "bot serverga ulanmagan"
        now = time.time()
        if time.monotonic() - self._stats_asked > 60:
            self._query_stats()

        props = self.getServerProperties()
        users = [u for u in self.getServerUsers() if u.nUserID != self._my_user_id]
        channels = {c.nChannelID: c for c in self.getServerChannels()}

        lines = []
        name = ttstr(props.szServerName)
        version = ttstr(props.szServerVersion)
        lines.append(f"Server: {name or self.cfg.tt.host}"
                     + (f", TeamTalk server {version}" if version else ""))
        motd = ttstr(props.szMOTD).strip()
        if motd:
            lines.append(f"MOTD: {motd[:200]}")
        lines.append(f"Hozirgi vaqt: {datetime.now().strftime('%Y-%m-%d %H:%M')}")
        if self._uptime_at:
            up = self._uptime_ms / 1000 + (time.monotonic() - self._uptime_at)
            lines.append(f"Server ishlash vaqti: {_human_duration(up)}")
        else:
            lines.append("Server ishlash vaqti: noma'lum (botda admin huquqi yo'q)")
        if self._connected_at:
            lines.append(f"Bot ulanganiga: {_human_duration(now - self._connected_at)}")
        lines.append(f"Bot tili: {i18n.get_language()}; bot qulflangan: "
                     f"{'ha' if self.processor.locked else 'yoq'}; bot adminlari: "
                     f"{', '.join(self.settings.admins) or 'faqat server adminlari'}")

        lines.append(f"Onlayn foydalanuvchilar (botdan tashqari): {len(users)}"
                     + (f", maksimum {props.nMaxUsers}" if props.nMaxUsers else ""))
        lines.append(f"Kanallar soni: {len(channels)}")

        by_chan: dict[int, list[str]] = {}
        nowhere: list[str] = []
        for u in users:
            nick = ttstr(u.szNickname) or ttstr(u.szUsername) or f"user{u.nUserID}"
            extra = []
            if u.uUserType & USERTYPE_ADMIN:
                extra.append("admin")
            status = ttstr(u.szStatusMsg).strip()
            if status:
                extra.append(f"status: {status[:60]}")
            since = self._login_times.get(u.nUserID)
            if since:
                extra.append(f"{_human_duration(now - since)} oldin kirgan")
            label = nick + (f" ({', '.join(extra)})" if extra else "")
            if u.nChannelID > 0:
                by_chan.setdefault(u.nChannelID, []).append(label)
            else:
                nowhere.append(label)

        def path(cid: int) -> str:
            try:
                return ttstr(self.getChannelPath(cid)) or "/"
            except Exception:
                return str(cid)

        my_chan = self.getMyChannelID()
        lines.append("Kanallar va ulardagi odamlar:")
        for cid in sorted(channels, key=path):
            members = by_chan.get(cid, [])
            topic = ttstr(channels[cid].szTopic).strip()
            row = f"  {path(cid)}" + (f" [mavzu: {topic[:60]}]" if topic else "")
            row += f" — {len(members)} kishi" + (": " + "; ".join(members) if members else "")
            if cid == my_chan:
                row += " (bot shu kanalda)"
            lines.append(row)
        if nowhere:
            lines.append("Kanalga kirmaganlar: " + "; ".join(nowhere))
        return "\n".join(lines)[:6000]


def _human_duration(seconds: float) -> str:
    seconds = int(max(0, seconds))
    d, rem = divmod(seconds, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    parts = []
    if d:
        parts.append(f"{d} kun")
    if h:
        parts.append(f"{h} soat")
    if m or not parts:
        parts.append(f"{m} daqiqa")
    return " ".join(parts)

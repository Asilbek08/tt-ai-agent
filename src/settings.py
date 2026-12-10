"""Ish vaqtida o'zgaradigan sozlamalar — yagona manba `.env` (TTMediaBot: config.json).

Bot ishga tushganda qiymatlar `.env` dan o'qiladi. Admin buyruqlari
(/cl, /cn, /cs, /cg, /ua, /ub, /bc, /cm, /eh, /sv, /chat) o'zgartirgan qiymat
darhol `.env` dagi tegishli qatorga yoziladi: izohlar va boshqa qatorlar
o'zgarmaydi. Shuning uchun `.env` ni qo'lda tahrirlash ham, buyruq bilan
o'zgartirish ham bitta joyga tushadi.

Eski `data/settings.json` (.env ustidan yozilib, qo'lda kiritilgan
qiymatlarni bekor qilib qo'yardi) endi o'qilmaydi va `.old` ga o'tkaziladi.
"""
from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path

from .config import Config
from .logger import get_logger

log = get_logger("settings")

GENDERS = ("n", "m", "f")


@dataclass
class Settings:
    language: str = "uz"
    nickname: str = ""
    status: str = ""
    gender: str = "n"
    admins: list[str] = field(default_factory=list)
    banned: list[str] = field(default_factory=list)
    blocked_commands: list[str] = field(default_factory=list)
    channel_messages: bool = True
    event_handling: bool = False
    default_service: str = "yt"
    chat_mode: bool = True


ENV_KEYS = {
    "language": "BOT_LANGUAGE",
    "nickname": "TT_NICKNAME",
    "status": "BOT_STATUS",
    "gender": "BOT_GENDER",
    "admins": "BOT_ADMINS",
    "banned": "BOT_BANNED",
    "blocked_commands": "BOT_BLOCKED_COMMANDS",
    "channel_messages": "BOT_CHANNEL_MESSAGES",
    "event_handling": "BOT_EVENT_HANDLERS",
    "default_service": "PLAYER_DEFAULT_SERVICE",
    "chat_mode": "BOT_CHAT_MODE",
}


def _env_value(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        return ",".join(str(v) for v in value)
    text = str(value)
    if text != text.strip() or "#" in text or '"' in text or "'" in text or "\\" in text:
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return text


def write_env(path: Path, updates: dict[str, str]) -> None:
    """`.env` dagi kalitlarni yangilaydi (yo'q bo'lsa oxiriga qo'shadi)."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        lines = []
    done: set[str] = set()
    out: list[str] = []
    for line in lines:
        m = re.match(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=", line)
        key = m.group(1) if m else None
        if key in updates:
            if key in done:
                continue
            out.append(f"{key}={updates[key]}")
            done.add(key)
        else:
            out.append(line)
    missing = [k for k in updates if k not in done]
    if missing:
        if out and out[-1].strip():
            out.append("")
        out += [f"{k}={updates[k]}" for k in missing]
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text("\n".join(out) + "\n", encoding="utf-8")
    try:
        os.chmod(tmp, os.stat(path).st_mode & 0o777)
    except OSError:
        pass
    os.replace(tmp, path)


class SettingsStore:
    def __init__(self, cfg: Config):
        self.env_path: Path = cfg.root / ".env"
        self._lock = threading.Lock()
        b = cfg.bot
        self.data = Settings(
            language=b.language,
            nickname=cfg.tt.nickname,
            status=cfg.player.idle_status,
            gender=b.gender if b.gender in GENDERS else "n",
            admins=list(b.admins),
            banned=list(b.banned),
            blocked_commands=list(b.blocked_commands),
            channel_messages=b.channel_messages,
            event_handling=b.event_handling,
            default_service=cfg.player.default_service,
            chat_mode=b.chat_mode,
        )
        self._retire_json(cfg.root / "data" / "settings.json")

    @staticmethod
    def _retire_json(path: Path) -> None:
        if path.exists():
            try:
                os.replace(path, path.with_name(path.name + ".old"))
                log.info("eski %s endi ishlatilmaydi (.old ga o'tkazildi); "
                         "sozlamalar .env dan o'qiladi", path.name)
            except OSError as exc:
                log.warning("%s ni o'tkazib bo'lmadi: %s", path, exc)

    def save(self) -> None:
        """/sc: barcha sozlamalarni .env ga yozadi."""
        with self._lock:
            write_env(self.env_path, {ENV_KEYS[k]: _env_value(getattr(self.data, k))
                                      for k in ENV_KEYS})

    def __getattr__(self, name: str):
        return getattr(self.__dict__["data"], name)

    def set(self, name: str, value) -> None:
        setattr(self.data, name, value)
        key = ENV_KEYS.get(name)
        if key is None:
            return
        with self._lock:
            try:
                write_env(self.env_path, {key: _env_value(value)})
                log.info(".env yangilandi: %s", key)
            except Exception as exc:
                log.warning(".env ga yozib bo'lmadi (%s): %s", key, exc)

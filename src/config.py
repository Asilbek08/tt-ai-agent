"""Konfiguratsiya: .env fayldan o'qiladi."""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
IS_WINDOWS = sys.platform == "win32"


def _s(key: str, default: str = "") -> str:
    v = os.getenv(key)
    return default if v is None else v.strip()


def _b(key: str, default: bool = False) -> bool:
    v = os.getenv(key)
    if v is None or not v.strip():
        return default
    return v.strip().lower() in ("1", "true", "yes", "on", "ha")


def _i(key: str, default: int) -> int:
    try:
        return int(_s(key))
    except ValueError:
        return default


def _list(key: str, sep: str = ",") -> list[str]:
    return [x.strip() for x in _s(key).split(sep) if x.strip()]


def _f(key: str) -> float | None:
    try:
        return float(_s(key))
    except ValueError:
        return None


@dataclass
class TTConfig:
    host: str = ""
    tcp_port: int = 10333
    udp_port: int = 10333
    encrypted: bool = False
    nickname: str = "AI Bot"
    username: str = ""
    password: str = ""
    channel: str = "/"
    channel_password: str = ""
    client_name: str = "TT-AI-Agent"


@dataclass
class AIConfig:
    api_key: str = ""
    model: str = "gemini-3.5-flash-lite"
    fallback_models: list[str] = field(
        default_factory=lambda: ["gemini-3.1-flash-lite"]
    )
    thinking: str = ""
    google_search: bool = False
    temperature: float | None = None
    max_tokens: int = 1000
    history_turns: int = 12
    workers: int = 6
    system_prompt: str = ""


@dataclass
class SoundDevicesConfig:
    """TTMediaBot: sound_devices. Raqamlar `python run.py devices` ro'yxatidan;
    raqam o'rniga qurilma nomi yozilsa ham bo'ladi."""
    output_device: str = "0"
    input_device: str = "0"


PLAYER_MODES = ("st", "rt", "tl", "rtl", "rnd")


@dataclass
class PlayerConfig:
    volume: int = 50
    max_volume: int = 100
    volume_fading: bool = True
    volume_fading_interval: float = 0.025
    mode: str = "tl"
    seek_step: int = 5
    idle_status: str = ""
    default_service: str = "yt"


@dataclass
class ServicesConfig:
    """Musiqa provayderlari (TTMediaBot: services). YouTube sozlamalari StreamConfig da."""
    yt_enabled: bool = True
    vk_enabled: bool = True
    vk_token: str = ""
    yam_enabled: bool = True
    yam_token: str = ""
    radio_enabled: bool = True
    radio_dir: str = "data/radio"


@dataclass
class BotConfig:
    """Botning umumiy sozlamalari (TTMediaBot: general + teamtalk.users).

    Ular `data/settings.json` dagi ish vaqtidagi o'zgarishlar bilan
    ustma-ust yoziladi (admin buyruqlari: cl, ua, ub, bc, cm, eh, cn, cs, cg).
    """
    language: str = "uz"
    admins: list[str] = field(default_factory=list)
    banned: list[str] = field(default_factory=list)
    blocked_commands: list[str] = field(default_factory=list)
    channel_messages: bool = True
    gender: str = "n"
    start_commands: list[str] = field(default_factory=list)
    event_handling: bool = False
    event_handlers_file: str = "event_handlers.py"
    delete_uploaded_after: int = 300
    shorten_links: bool = False
    chat_mode: bool = True


@dataclass
class StreamConfig:
    """libmpv + yt-dlp pleyeri (Windows va Linux uchun bir xil).

    Server IP sida YouTube sahifasi bot deb rad etadi, yt-dlp esa yaroqli
    cookie va PO token bilan ishlaydi. Oqim havolasi mpv ga beriladi.
    """
    node_path: str = ""
    cookies_file: str = ""
    pot_base_url: str = ""
    player_client: str = "web_embedded"
    fallback_client: str = "web_safari"
    format: str = "bestaudio/18/best"
    search_limit: int = 12
    prefetch: bool = True


@dataclass
class Config:
    tt: TTConfig = field(default_factory=TTConfig)
    ai: AIConfig = field(default_factory=AIConfig)
    sound_devices: SoundDevicesConfig = field(default_factory=SoundDevicesConfig)
    player: PlayerConfig = field(default_factory=PlayerConfig)
    stream: StreamConfig = field(default_factory=StreamConfig)
    services: ServicesConfig = field(default_factory=ServicesConfig)
    bot: BotConfig = field(default_factory=BotConfig)
    command_prefix: str = "/"
    channel_mode: str = "all"
    log_level: str = "INFO"

    @property
    def root(self) -> Path:
        return ROOT


def _mode(value: str) -> str:
    value = value.strip().lower()
    return value if value in PLAYER_MODES else "tl"


def _read_system_prompt() -> str:
    path = ROOT / "config" / "system_prompt.txt"
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    return "Sen TeamTalk serverida ishlaydigan yordamchi botsan. Qisqa javob ber."


def load_config() -> Config:
    load_dotenv(ROOT / ".env", override=True)

    cfg = Config(
        tt=TTConfig(
            host=_s("TT_HOST"),
            tcp_port=_i("TT_TCP_PORT", 10333),
            udp_port=_i("TT_UDP_PORT", 10333),
            encrypted=_b("TT_ENCRYPTED", False),
            nickname=_s("TT_NICKNAME", "AI Bot"),
            username=_s("TT_USERNAME"),
            password=_s("TT_PASSWORD"),
            channel=_s("TT_CHANNEL", "/"),
            channel_password=_s("TT_CHANNEL_PASSWORD"),
            client_name=_s("TT_CLIENT_NAME", "TT-AI-Agent"),
        ),
        ai=AIConfig(
            api_key=_s("GEMINI_API_KEY") or _s("GOOGLE_API_KEY"),
            model=_s("AI_MODEL", "gemini-3.5-flash-lite"),
            fallback_models=[
                m.strip()
                for m in _s("AI_FALLBACK_MODELS", "gemini-3.1-flash-lite").split(",")
                if m.strip()
            ],
            thinking=_s("AI_THINKING").lower(),
            google_search=_b("AI_GOOGLE_SEARCH", False),
            temperature=_f("AI_TEMPERATURE"),
            max_tokens=_i("AI_MAX_TOKENS", 1000),
            history_turns=_i("AI_HISTORY_TURNS", 12),
            workers=max(1, min(16, _i("AI_WORKERS", 6))),
            system_prompt=_read_system_prompt(),
        ),
        sound_devices=SoundDevicesConfig(
            output_device=_s("SOUND_OUTPUT_DEVICE", "0") or "0",
            input_device=_s("SOUND_INPUT_DEVICE", "0") or "0",
        ),
        player=PlayerConfig(
            volume=max(0, _i("PLAYER_VOLUME", 50)),
            max_volume=max(1, min(200, _i("PLAYER_MAX_VOLUME", 100))),
            volume_fading=_b("PLAYER_VOLUME_FADING", True),
            volume_fading_interval=max(0.0, min(0.5, _f("PLAYER_VOLUME_FADING_INTERVAL")
                                                if _f("PLAYER_VOLUME_FADING_INTERVAL")
                                                is not None else 0.025)),
            mode=_mode(_s("PLAYER_MODE", "tl")),
            seek_step=max(1, _i("PLAYER_SEEK_STEP", 5)),
            idle_status=_s("BOT_STATUS"),
            default_service=_s("PLAYER_DEFAULT_SERVICE", "yt").lower() or "yt",
        ),
        services=ServicesConfig(
            yt_enabled=_b("YOUTUBE_ENABLED", True),
            vk_enabled=_b("VK_ENABLED", True),
            vk_token=_s("VK_TOKEN"),
            yam_enabled=_b("YANDEX_MUSIC_ENABLED", True),
            yam_token=_s("YANDEX_MUSIC_TOKEN"),
            radio_enabled=_b("RADIO_ENABLED", True),
            radio_dir=_s("RADIO_DIR", "data/radio") or "data/radio",
        ),
        bot=BotConfig(
            language=_s("BOT_LANGUAGE", "uz").lower() or "uz",
            admins=_list("BOT_ADMINS"),
            banned=_list("BOT_BANNED"),
            blocked_commands=[c.lower() for c in _list("BOT_BLOCKED_COMMANDS")],
            channel_messages=_b("BOT_CHANNEL_MESSAGES", True),
            gender=(_s("BOT_GENDER", "n").lower() or "n")[:1],
            start_commands=_list("BOT_START_COMMANDS", ";"),
            event_handling=_b("BOT_EVENT_HANDLERS", False),
            event_handlers_file=_s("BOT_EVENT_HANDLERS_FILE", "event_handlers.py"),
            delete_uploaded_after=max(0, _i("BOT_DELETE_UPLOADED_AFTER", 300)),
            shorten_links=_b("BOT_SHORTEN_LINKS", False),
            chat_mode=_b("BOT_CHAT_MODE", True),
        ),
        stream=StreamConfig(
            node_path=_s("STREAM_NODE_PATH"),
            cookies_file=_s("STREAM_COOKIES_FILE"),
            pot_base_url=_s("STREAM_POT_BASE_URL"),
            player_client=_s("STREAM_PLAYER_CLIENT", "web_embedded"),
            fallback_client=_s("STREAM_FALLBACK_CLIENT", "web_safari"),
            format=_s("STREAM_FORMAT", "bestaudio/18/best"),
            search_limit=max(1, min(25, _i("STREAM_SEARCH_LIMIT", 12))),
            prefetch=_b("STREAM_PREFETCH", True),
        ),
        command_prefix=_s("BOT_COMMAND_PREFIX", "/") or "/",
        channel_mode=_s("BOT_CHANNEL_MODE", "all").lower(),
        log_level=_s("LOG_LEVEL", "INFO").upper(),
    )

    return cfg


def validate(cfg: Config) -> list[str]:
    """Ishga tushirishdan oldin to'ldirilishi shart bo'lgan maydonlar."""
    problems: list[str] = []
    if not cfg.tt.host:
        problems.append("TT_HOST bo'sh (.env)")
    if not cfg.tt.nickname:
        problems.append("TT_NICKNAME bo'sh (.env)")
    return problems

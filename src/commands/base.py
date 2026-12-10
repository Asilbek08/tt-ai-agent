"""Buyruqlar uchun umumiy turlar (TTMediaBot: bot/commands/command.py)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Callable

from ..i18n import N_, tr

if TYPE_CHECKING:
    from ..bot import TTBot


class InvalidArgument(Exception):
    """Noto'g'ri argument — buyruq yordami ko'rsatiladi."""


class AccessDenied(Exception):
    def __init__(self, msg: str = ""):
        super().__init__(msg)
        self.msg = msg


@dataclass
class Ctx:
    """Buyruq kim tomonidan va qayerdan yuborilgani."""
    bot: "TTBot"
    user_id: int
    nickname: str
    username: str
    is_admin: bool
    is_banned: bool
    user_channel: int
    is_private: bool
    channel_id: int
    reply: Callable[[str], None] = field(repr=False, default=lambda _t: None)

    @property
    def player(self):
        return self.bot.player

    @property
    def prefix(self) -> str:
        return self.bot.cfg.command_prefix


class Command:
    names: tuple[str, ...] = ()
    admin = False
    help = ""
    help_kw: dict = {}
    hidden = False

    @property
    def name(self) -> str:
        return self.names[0]

    def help_text(self, ctx: Ctx | None = None) -> str:
        kw = self.help_values(ctx) if ctx is not None else {}
        try:
            return tr(self.help).format(**kw)
        except (KeyError, IndexError, ValueError):
            return tr(self.help)

    def help_values(self, ctx: Ctx) -> dict:
        return {}

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        raise NotImplementedError


def on_off(flag: bool, on: str, off: str) -> str:
    return tr(on) if flag else tr(off)


__all__ = ["Command", "Ctx", "InvalidArgument", "AccessDenied", "N_", "tr", "on_off"]

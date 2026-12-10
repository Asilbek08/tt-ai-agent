"""Buyruqlar protsessori (TTMediaBot: bot/commands/__init__.py).

Buyruq TTMediaBot dagidek oddiy (`p ummon`) yoki `/` bilan (`/p ummon`)
yoziladi. Prefikssiz xabar faqat birinchi so'zi aniq buyruq nomi bo'lsa
buyruq; qolgani chat rejimida AI ga ketadi. Har bir buyruq alohida ipda
bajariladi: Gemini javobi kutilayotganda ham pleyer buyruqlari darhol ishlaydi.
"""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING

from ..i18n import N_, tr
from ..logger import get_logger
from ..player.errors import PlayerError
from .admin import ADMIN_COMMANDS
from .base import AccessDenied, Command, Ctx, InvalidArgument
from .user import COMMANDS

if TYPE_CHECKING:
    from ..bot import TTBot

log = get_logger("commands")

_NAME_RE = re.compile(r"^[^\s+\-]+")
AMBIGUOUS = {"a", "u"}
_URL_RE = re.compile(r"^([a-z]+://|/)", re.I)


class CommandProcessor:
    def __init__(self, bot: "TTBot"):
        self.bot = bot
        self.locked = False
        self.user_commands: list[Command] = [c() for c in COMMANDS]
        self.admin_commands: list[Command] = [c() for c in ADMIN_COMMANDS]
        self._by_name: dict[str, Command] = {}
        for cmd in self.user_commands + self.admin_commands:
            for n in cmd.names:
                self._by_name.setdefault(n.lower(), cmd)
        self._pool = ThreadPoolExecutor(max_workers=6, thread_name_prefix="cmd")


    def parse(self, text: str, chat_mode: bool = False) -> tuple[str, str] | None:
        """`/p ummon` yoki `p ummon` -> ("p", "ummon"); buyruq bo'lmasa None.

        `/` bilan yozilgani doim buyruq (noma'lum bo'lsa — "noma'lum buyruq").
        Prefikssiz matn faqat birinchi so'zi mavjud buyruq nomi bo'lsa buyruq.
        """
        prefix = self.bot.cfg.command_prefix
        text = text.strip()
        explicit = text.startswith(prefix)
        body = text[len(prefix):].strip() if explicit else text
        m = _NAME_RE.match(body)
        if not m:
            return None
        name, arg = m.group(0).lower(), body[m.end():].strip()
        if explicit:
            return name, arg
        if self.find(name) is None:
            return None
        if chat_mode and name in AMBIGUOUS and arg and not _URL_RE.match(arg):
            return None
        return name, arg

    def find(self, name: str) -> Command | None:
        return self._by_name.get(name.lower())


    def submit(self, ctx: Ctx, name: str, arg: str) -> None:
        self._pool.submit(self._run, ctx, name, arg)

    def _run(self, ctx: Ctx, name: str, arg: str) -> None:
        reply = self.execute(ctx, name, arg)
        if reply:
            ctx.reply(reply)

    def execute(self, ctx: Ctx, name: str, arg: str) -> str | None:
        cmd = self.find(name)
        try:
            if cmd is None or (cmd.admin and not ctx.is_admin):
                return tr('Unknown command. Send "{prefix}h" for help.').format(
                    prefix=ctx.prefix)
            self.check_access(ctx, cmd)
            return cmd(ctx, arg)
        except InvalidArgument:
            return f"{cmd.name} {cmd.help_text(ctx)}"
        except AccessDenied as exc:
            return tr(exc.msg) if exc.msg else None
        except PlayerError as exc:
            return exc.render(tr)
        except Exception as exc:
            log.exception("'%s' buyrug'i xatosi", name)
            return tr("Error: {}").format(exc)

    def check_access(self, ctx: Ctx, cmd: Command) -> None:
        if ctx.is_admin:
            return
        if ctx.is_banned:
            raise AccessDenied(N_("You are banned"))
        if ctx.is_private and ctx.user_channel != self.bot.current_channel_id():
            raise AccessDenied(N_("You are not in bot's channel"))
        if self.locked:
            raise AccessDenied(N_("Bot is locked"))
        if cmd.name in self.bot.settings.blocked_commands:
            raise AccessDenied(N_("This command is blocked"))


    def help(self, ctx: Ctx, arg: str = "") -> str:
        p = ctx.prefix
        if arg:
            cmd = self.find(arg)
            if cmd is None or (cmd.admin and not ctx.is_admin):
                return tr("Unknown command")
            return self._line(ctx, cmd)
        lines = [self._line(ctx, c) for c in self.user_commands]
        if ctx.is_admin:
            lines.append(tr("Admin commands:"))
            lines += [self._line(ctx, c) for c in self.admin_commands]
        lines.append(tr("Commands can be written with or without {prefix}.").format(prefix=p))
        if self.bot.settings.chat_mode:
            lines.append(tr("Other messages are answered by the AI."))
        return "\n".join(lines)

    def _line(self, ctx: Ctx, cmd: Command) -> str:
        return f"{cmd.name} {cmd.help_text(ctx)}"

    def reference(self, language: str, prefix: str) -> str:
        """AI uchun buyruqlar ma'lumotnomasi (berilgan tilda)."""
        from .. import i18n

        def t(msg: str, **kw) -> str:
            text = i18n.tr_in(language, msg)
            try:
                return text.format(**kw)
            except (KeyError, IndexError, ValueError):
                return text

        kw = {"max_volume": self.bot.cfg.player.max_volume,
              "seek_step": self.bot.cfg.player.seek_step}
        user = "\n".join(f"{prefix}{c.name} — {t(c.help, **kw)}" for c in self.user_commands)
        admin = "\n".join(f"{prefix}{c.name} — {t(c.help, **kw)}" for c in self.admin_commands)
        return f"{user}\n\nADMIN:\n{admin}"

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)

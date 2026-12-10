"""Admin buyruqlari (TTMediaBot: bot/commands/admin_commands.py).

Admin — TeamTalk server admini yoki `ua` ro'yxatidagi akkaunt.
"""
from __future__ import annotations

from .. import i18n
from ..i18n import N_, tr
from .base import Command, Ctx, InvalidArgument, on_off
from .user import DevicesCommand


class BlockCommandCommand(Command):
    names = ("bc",)
    admin = True
    help = N_("+/-COMMAND Blocks or unblocks commands. +COMMAND adds command to the "
              "blocklist. -COMMAND removes from it. Without a command shows the blocklist")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        arg = arg.strip().lower()
        blocked: list[str] = list(ctx.bot.settings.blocked_commands)
        if not arg:
            return ", ".join(blocked) if blocked else tr("The list is empty")
        if arg[0] not in "+-":
            raise InvalidArgument()
        cmd = ctx.bot.processor.find(arg[1:].lstrip(ctx.prefix))
        if cmd is None or cmd.admin:
            raise InvalidArgument()
        name = cmd.name
        if arg[0] == "+":
            if name in blocked:
                return tr("This command is already added")
            blocked.append(name)
            ctx.bot.settings.set("blocked_commands", blocked)
            return tr("Added")
        if name not in blocked:
            return tr("This command is not blocked")
        blocked.remove(name)
        ctx.bot.settings.set("blocked_commands", blocked)
        return tr("Deleted")


class ChangeGenderCommand(Command):
    names = ("cg",)
    admin = True
    help = N_("GENDER Changes bot's gender. n neutral, m male, f female")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        gender = arg.strip().lower()[:1]
        if gender not in ("n", "m", "f"):
            raise InvalidArgument()
        ctx.bot.settings.set("gender", gender)
        ctx.bot.apply_status()
        return tr("Gender changed")


class ChangeLanguageCommand(Command):
    names = ("cl",)
    admin = True
    help = N_("LANGUAGE Changes bot's language")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        lang = arg.strip()
        if not lang:
            return tr("Current language: {current_language}. Available languages: "
                      "{available_languages}").format(
                current_language=i18n.get_language(),
                available_languages=", ".join(i18n.available()))
        try:
            i18n.set_language(lang)
        except LookupError:
            return tr("Incorrect language")
        ctx.bot.settings.set("language", lang)
        ctx.bot.apply_status()
        return tr("The language has been changed")


class ChangeNicknameCommand(Command):
    names = ("cn",)
    admin = True
    help = N_("NICKNAME Changes bot's nickname")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        nick = arg.strip()
        if not nick:
            raise InvalidArgument()
        ctx.bot.change_nickname(nick)
        ctx.bot.settings.set("nickname", nick)
        return tr("Nickname changed")


class ChangeStatusCommand(Command):
    names = ("cs",)
    admin = True
    help = N_("STATUS Changes bot's status")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        ctx.bot.settings.set("status", arg.strip())
        ctx.bot.apply_status()
        return tr("Status changed")


class ClearCacheCommand(Command):
    names = ("cc",)
    admin = True
    help = N_("r/f Clears bot's cache. r clears recents, f clears favorites, without an "
              "option clears the entire cache")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        what = arg.strip().lower()
        if what not in ("", "r", "f"):
            raise InvalidArgument()
        ctx.player.call("clear_cache", what)
        return {"": tr("Cache cleared"), "r": tr("Recents cleared"),
                "f": tr("Favorites cleared")}[what]


class ChannelMessagesCommand(Command):
    names = ("cm",)
    admin = True
    help = N_("Enables or disables sending of channel messages")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        value = not ctx.bot.settings.channel_messages
        ctx.bot.settings.set("channel_messages", value)
        return on_off(value, N_("Channel messages enabled"), N_("Channel messages disabled"))


class JoinChannelCommand(Command):
    names = ("jc",)
    admin = True
    help = N_('Join channel. first argument is channel name or id, second argument is '
              'password, split argument " | ", if password is undefined, don\'t type '
              'second argument')

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        parts = [p.strip() for p in arg.split("|", 1)] if arg.strip() else []
        channel = parts[0] if parts else ""
        password = parts[1] if len(parts) > 1 else ""
        return ctx.bot.join_channel(channel, password)


class LockCommand(Command):
    names = ("l",)
    admin = True
    help = N_("Locks or unlocks the bot")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        p = ctx.bot.processor
        p.locked = not p.locked
        return on_off(p.locked, N_("Locked"), N_("Unlocked"))


class _UsersListCommand(Command):
    key = ""
    missing = ""

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        arg = arg.strip()
        users: list[str] = list(getattr(ctx.bot.settings, self.key))
        if not arg:
            shown = [u or "<Anonymous>" for u in users]
            return ", ".join(shown) if shown else tr("The list is empty")
        if arg[0] not in "+-":
            raise InvalidArgument()
        name = arg[1:].strip()
        if arg[0] == "+":
            if name not in users:
                users.append(name)
                ctx.bot.settings.set(self.key, users)
            return tr("Added")
        if name not in users:
            return tr(self.missing)
        users.remove(name)
        ctx.bot.settings.set(self.key, users)
        return tr("Deleted")


class AdminUsersCommand(_UsersListCommand):
    names = ("ua",)
    admin = True
    key = "admins"
    missing = N_("This user is not in the admin list")
    help = N_("+/-USERNAME Manages a list of administrators. +USERNAME adds a user. "
              "-USERNAME removes it. Without an option shows the list")


class BannedUsersCommand(_UsersListCommand):
    names = ("ub",)
    admin = True
    key = "banned"
    missing = N_("This user is not banned")
    help = N_("+/-USERNAME Manages a list of banned users. +USERNAME adds a user. "
              "-USERNAME removes it. Without an option shows the list")


class EventHandlingCommand(Command):
    names = ("eh",)
    admin = True
    help = N_("Enables or disables event handling")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        value = not ctx.bot.settings.event_handling
        ctx.bot.settings.set("event_handling", value)
        ctx.bot.reload_event_handlers()
        return on_off(value, N_("Event handling is enabled"), N_("Event handling is disabled"))


class SaveConfigCommand(Command):
    names = ("sc",)
    admin = True
    help = N_("Saves bot's configuration")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        ctx.bot.settings.save()
        return tr("Configuration saved")


class VoiceTransmissionCommand(Command):
    names = ("va",)
    admin = True
    help = N_("Enables or disables voice transmission")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        enabled = ctx.bot.toggle_voice_transmission()
        return on_off(enabled, N_("Voice transmission enabled"),
                      N_("Voice transmission disabled"))


class RestartCommand(Command):
    names = ("rs",)
    admin = True
    help = N_("Restarts the bot")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        ctx.bot.request_exit(restart=True)
        return tr("Restarting...")


class QuitCommand(Command):
    names = ("q",)
    admin = True
    help = N_("Quits the bot")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        ctx.bot.request_exit(restart=False)
        return tr("Bye")


class GetChannelIDCommand(Command):
    names = ("gcid",)
    admin = True
    help = N_("Returns current channel's ID")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        return str(ctx.bot.current_channel_id())


class ChatModeCommand(Command):
    names = ("chat",)
    admin = True
    help = N_("Enables or disables chat mode. When it is on, messages that are not "
              "commands are answered by the AI; when it is off, the bot accepts only "
              "commands")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        arg = arg.strip().lower()
        if arg in ("on", "1", "+", "yoq"):
            value = True
        elif arg in ("off", "0", "-", "ochir"):
            value = False
        elif not arg:
            value = not ctx.bot.settings.chat_mode
        else:
            raise InvalidArgument()
        ctx.bot.settings.set("chat_mode", value)
        return on_off(value, N_("Chat mode enabled"), N_("Chat mode disabled"))


class AccountCreateCommand(Command):
    names = ("ac",)
    admin = True
    help = N_("USERNAME PASSWORD [admin] Creates a user account on the TeamTalk server. "
              "Add admin to create an administrator")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        parts = arg.split()
        if len(parts) < 2 or len(parts) > 3 or (len(parts) == 3 and
                                                 parts[2].lower() != "admin"):
            raise InvalidArgument()
        return ctx.bot.create_account(parts[0], parts[1], admin=len(parts) == 3)


class AccountDeleteCommand(Command):
    names = ("ad",)
    admin = True
    help = N_("USERNAME Deletes a user account from the TeamTalk server")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        name = arg.strip()
        if not name or " " in name:
            raise InvalidArgument()
        return ctx.bot.delete_account(name)


class AccountListCommand(Command):
    names = ("al",)
    admin = True
    help = N_("Shows user accounts of the TeamTalk server")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        return ctx.bot.list_accounts()


class BroadcastCommand(Command):
    names = ("bm",)
    admin = True
    help = N_("TEXT Sends a broadcast message to all users of the server")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        text = arg.strip()
        if not text:
            raise InvalidArgument()
        return ctx.bot.broadcast(text)


class KickCommand(Command):
    names = ("kick",)
    admin = True
    help = N_("USER Kicks a user from the server. USER is a nickname, username or #ID")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        if not arg.strip():
            raise InvalidArgument()
        return ctx.bot.kick_user(arg.strip(), by=ctx.nickname)


class BanCommand(Command):
    names = ("ban",)
    admin = True
    help = N_("USER Bans a user by IP address and username and kicks them from the "
              "server. USER is a nickname, username or #ID")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        if not arg.strip():
            raise InvalidArgument()
        return ctx.bot.ban_user(arg.strip(), by=ctx.nickname)


class UnbanCommand(Command):
    names = ("unban",)
    admin = True
    help = N_("IP/USERNAME Removes a server ban. Without an argument shows the ban list")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        if not arg.strip():
            return ctx.bot.list_bans()
        return ctx.bot.unban(arg.strip())


class RadioAddCommand(Command):
    names = ("ra",)
    admin = True
    help = N_("NAME URL Adds a radio to the radio library")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        parts = arg.split()
        if len(parts) < 2 or "://" not in parts[-1]:
            raise InvalidArgument()
        name = ctx.player.call("radio_add", " ".join(parts[:-1]), parts[-1])
        return tr("Radio added: {}").format(name)


class RadioRemoveCommand(Command):
    names = ("rd",)
    admin = True
    help = N_("NAME|NUMBER Removes a radio from the radio library")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        if not arg.strip():
            raise InvalidArgument()
        return tr("Radio removed: {}").format(ctx.player.call("radio_remove", arg.strip()))


ADMIN_COMMANDS: list[type[Command]] = [
    ChangeGenderCommand, ChangeLanguageCommand, ChangeNicknameCommand,
    ChangeStatusCommand, ClearCacheCommand, ChannelMessagesCommand, JoinChannelCommand,
    BlockCommandCommand, LockCommand, AdminUsersCommand, BannedUsersCommand,
    EventHandlingCommand, SaveConfigCommand, VoiceTransmissionCommand, RestartCommand,
    QuitCommand, GetChannelIDCommand, ChatModeCommand, AccountCreateCommand,
    AccountDeleteCommand, AccountListCommand, BroadcastCommand, KickCommand, BanCommand,
    UnbanCommand, RadioAddCommand, RadioRemoveCommand, DevicesCommand,
]

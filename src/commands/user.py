"""Foydalanuvchi buyruqlari (TTMediaBot: bot/commands/user_commands.py)."""
from __future__ import annotations

from ..i18n import N_, tr
from ..player.track import KIND_DIRECT, KIND_LIVE, _fmt_time
from .base import Command, Ctx, InvalidArgument

MODE_HELP = {
    "st": N_("Single Track"),
    "rt": N_("Repeat Track"),
    "tl": N_("Track list"),
    "rtl": N_("Repeat track list"),
    "rnd": N_("Random"),
}


def _num(arg: str) -> int:
    try:
        return int(arg.strip())
    except ValueError:
        raise InvalidArgument() from None


def _announce(ctx: Ctx, text: str) -> None:
    """Shaxsiy buyruqni kanalga e'lon qilish (TTMediaBot: send_channel_messages)."""
    if ctx.is_private:
        ctx.bot.announce(text)


class HelpCommand(Command):
    names = ("h",)
    help = N_("Shows command help")

    def __call__(self, ctx: Ctx, arg: str) -> str:
        return ctx.bot.processor.help(ctx, arg.strip().lstrip(ctx.prefix))


class AboutCommand(Command):
    names = ("a",)
    help = N_("Shows information about the bot")

    def __call__(self, ctx: Ctx, arg: str) -> str:
        return tr("TeamTalk AI Agent: a media bot with Gemini chat.\n"
                  "Author: Asilbek Keldibekov")


class PlayPauseCommand(Command):
    names = ("p",)
    help = N_("QUERY Plays tracks found for the query. If no query is given, plays or "
              "pauses current track")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        arg = arg.strip()
        if not arg:
            track = ctx.player.call("toggle")
            return (tr("Paused: {track_name}") if track.state == "paused"
                    else tr("Playing: {track_name}")).format(track_name=track.title)
        ctx.reply(tr("Searching..."))
        track = ctx.player.call("play", arg, requested_by=ctx.nickname)
        _announce(ctx, tr("{nickname} requested {request}").format(
            nickname=ctx.nickname, request=arg))
        return tr("Playing {}").format(track.title) + _pos(track)


class PlayUrlCommand(Command):
    names = ("u",)
    help = N_("URL Plays a stream from a given URL")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        arg = arg.strip()
        if not arg:
            raise InvalidArgument()
        ctx.reply(tr("Searching..."))
        track = ctx.player.call("play_url", arg, is_admin=ctx.is_admin,
                                requested_by=ctx.nickname)
        _announce(ctx, tr("{nickname} requested playing from a URL").format(
            nickname=ctx.nickname))
        return tr("Playing {}").format(track.title) + _pos(track)


class StopCommand(Command):
    names = ("s",)
    help = N_("Stops playback")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        ctx.player.call("stop")
        _announce(ctx, tr("{nickname} stopped playback").format(nickname=ctx.nickname))
        return tr("Playback stopped")


class PauseCommand(Command):
    names = ("pause",)
    help = N_("Pauses playback")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        track = ctx.player.call("pause")
        if track.state == "stopped":
            return tr("Nothing is playing")
        return tr("Paused: {track_name}").format(track_name=track.title)


class ResumeCommand(Command):
    names = ("resume",)
    help = N_("Resumes playback")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        track = ctx.player.call("resume")
        if track.state == "stopped":
            return tr("Nothing is playing")
        return tr("Playing: {track_name}").format(track_name=track.title)


class VolumeCommand(Command):
    names = ("v",)
    help = N_("VOLUME Sets the volume to a value between 0 and {max_volume}. If no volume "
              "is specified, the current volume level is displayed")

    def help_values(self, ctx: Ctx) -> dict:
        return {"max_volume": ctx.bot.cfg.player.max_volume}

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        arg = arg.strip()
        if not arg:
            return tr("Volume: {}").format(ctx.player.call("get_volume"))
        value = _num(arg)
        if not 0 <= value <= ctx.bot.cfg.player.max_volume:
            raise InvalidArgument()
        return tr("Volume: {}").format(ctx.player.call("set_volume", value))


class _SeekCommand(Command):
    direction = 1

    def help_values(self, ctx: Ctx) -> dict:
        return {"seek_step": ctx.bot.cfg.player.seek_step}

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        step = float(ctx.bot.cfg.player.seek_step)
        if arg.strip():
            try:
                step = float(arg.strip().replace(",", "."))
            except ValueError:
                raise InvalidArgument() from None
            if step <= 0:
                raise InvalidArgument()
        ctx.player.call("seek", step * self.direction)
        return None


class SeekBackCommand(_SeekCommand):
    names = ("sb",)
    direction = -1
    help = N_("STEP Seeks current track backward. the default step is {seek_step} seconds")


class SeekForwardCommand(_SeekCommand):
    names = ("sf",)
    help = N_("STEP Seeks current track forward. the default step is {seek_step} seconds")


class NextTrackCommand(Command):
    names = ("n",)
    help = N_("Plays next track")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        track = ctx.player.call("jump", 1, requested_by=ctx.nickname)
        return tr("Playing {} {}").format(track.extra.get("index", ""), track.title)


class PreviousTrackCommand(Command):
    names = ("b",)
    help = N_("Plays previous track")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        track = ctx.player.call("jump", -1, requested_by=ctx.nickname)
        return tr("Playing {} {}").format(track.extra.get("index", ""), track.title)


class SelectTrackCommand(Command):
    names = ("c",)
    help = N_("NUMBER Selects track by number from the list of current results. Without a "
              "number shows the list")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        if not arg.strip():
            return format_results(ctx.player.call("results"))
        track = ctx.player.call("select", _num(arg), requested_by=ctx.nickname)
        return tr("Playing {} {}").format(track.extra.get("index", ""), track.title)


class ModeCommand(Command):
    names = ("m",)
    help = N_("MODE Sets the playback mode. If no mode is specified, the current mode and a "
              "list of modes are displayed")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        arg = arg.strip().lower()
        if not arg:
            return mode_help(ctx.player.call("get_mode"))
        if arg not in MODE_HELP:
            return tr("Incorrect mode") + "\n" + mode_help(ctx.player.call("get_mode"))
        mode = ctx.player.call("set_mode", arg)
        return tr("Current mode: {mode}").format(mode=tr(MODE_HELP[mode]))


class ServiceCommand(Command):
    names = ("sv",)
    help = N_("SERVICE Selects the service to play from, sv SERVICE h returns additional "
              "help. If no service is specified, the current service and a list of "
              "available services are displayed")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        args = arg.split()
        services = ctx.player.call("services_info")
        if not args:
            return service_help(services, ctx.prefix)
        name = args[0].lower()
        info = next((s for s in services if s["name"] == name), None)
        if info is None:
            return tr("Unknown service.\n{}").format(service_help(services, ctx.prefix))
        if len(args) > 1:
            return tr(info["help"]) if info["help"] else tr("This service has no additional help")
        if not info["enabled"]:
            if info["error"] is not None:
                return tr("Error: {error}\n{service} is disabled").format(
                    error=info["error"].render(tr), service=name)
            return tr("{service} is disabled").format(service=name)
        res = ctx.player.call("set_service", name)
        ctx.bot.settings.set("default_service", name)
        if res.get("warning"):
            return tr("Current service: {}\nWarning: {}").format(name, tr(res["warning"]))
        return tr("Current service: {}").format(name)


class SpeedCommand(Command):
    names = ("sp",)
    help = N_("SPEED Sets playback speed from 0.25 to 4. If no speed is given, shows "
              "current speed")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        arg = arg.strip()
        if not arg:
            return tr("Current rate: {}").format(ctx.player.call("set_speed"))
        try:
            value = float(arg.replace(",", "."))
        except ValueError:
            raise InvalidArgument() from None
        return tr("Current rate: {}").format(ctx.player.call("set_speed", value))


class PitchCommand(Command):
    names = ("pt",)
    help = N_("TONES Changes the key of the track in tones: pt 1 raises it by one tone, "
              "pt 0.5 by a half tone, pt -1 lowers it by one tone, pt 0 restores the "
              "original. From -6 to 6 in steps of 0.5. +/- before the number changes the "
              "current key. Without a value shows the current key")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        arg = arg.strip().replace(",", ".").replace(" ", "")
        if not arg:
            return _key_text(ctx.player.call("get_pitch"))
        relative = arg[0] in "+-" and arg not in ("+", "-")
        try:
            value = float(arg)
        except ValueError:
            raise InvalidArgument() from None
        if value * 2 != int(value * 2):
            raise InvalidArgument()
        if relative:
            value += ctx.player.call("get_pitch")
        return _key_text(ctx.player.call("set_pitch", value))


def _key_text(tones: float) -> str:
    if not tones:
        return tr("Key: original")
    return tr("Key: {} (in half tones: {})").format(f"{tones:+g}", f"{tones * 2:+g}")


class FavoritesCommand(Command):
    names = ("f",)
    help = N_("+/-NUMBER Manages favorite tracks. + adds the current track to favorites. - "
              "removes a track requested from favorites. If a number is specified after "
              "+/-, adds/removes a track with that number")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        if not ctx.username:
            return tr("This command is not available for guest users")
        user = ctx.username
        arg = arg.strip()
        if arg.startswith("+"):
            num = _num(arg[1:]) if arg[1:].strip() else 0
            added, _title = ctx.player.call("fav_add", user, num)
            return tr("Added") if added else tr("This track is already in favorites")
        if arg.startswith("-"):
            num = _num(arg[1:]) if arg[1:].strip() else 0
            ctx.player.call("fav_remove", user, num)
            return tr("Deleted")
        if arg:
            track = ctx.player.call("fav_play", user, _num(arg), requested_by=ctx.nickname)
            return tr("Playing {}").format(track.title)
        items = ctx.player.call("fav_list", user)
        if not items:
            return tr("The list is empty")
        return "\n".join(f"{i + 1}: {t}" for i, t in enumerate(items))


class GetLinkCommand(Command):
    names = ("gl",)
    help = N_("Gets a direct link to the current track")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        return ctx.bot.shorten(ctx.player.call("link"))


class RadioListCommand(Command):
    names = ("rl",)
    help = N_("Shows the radio library. Select the radio service with sv radio and play "
              "a radio with p NAME")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        items = ctx.player.call("radio_list")
        if not items:
            return tr("The radio list is empty")
        return tr("Radios ({}):").format(len(items)) + "\n" + "\n".join(
            f"{i + 1}. {t}" for i, t in enumerate(items))


class DownloadCommand(Command):
    names = ("dl",)
    help = N_("[mp4] Downloads the current track as mp3 and uploads it to the channel. "
              "dl mp4 downloads the video (YouTube only)")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        arg = arg.strip().lower()
        if arg not in ("", "mp3", "mp4"):
            raise InvalidArgument()
        return ctx.bot.start_download(ctx, video=arg == "mp4")


class RecentsCommand(Command):
    names = ("r",)
    help = N_("NUMBER Plays a track with  the given number from a list of recent tracks. "
              "Without a number shows recent tracks")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        if arg.strip():
            track = ctx.player.call("play_recent", _num(arg), requested_by=ctx.nickname)
            return tr("Playing {}").format(track.title)
        items = ctx.player.call("recents")
        if not items:
            return tr("The list is empty")
        return "\n".join(f"{i + 1}: {t}" for i, t in enumerate(items))


class QueueAddCommand(Command):
    names = ("qa",)
    help = N_("QUERY Adds a track to the queue. Queued tracks are played after the "
              "current one, before the rest of the list. If nothing is playing, plays it "
              "at once")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        if not arg.strip():
            raise InvalidArgument()
        res = ctx.player.call("queue_add", arg.strip(), is_admin=ctx.is_admin,
                              requested_by=ctx.nickname)
        if res["position"] == 0:
            return tr("Playing {}").format(res["title"])
        _announce(ctx, tr("{nickname} added to the queue: {title}").format(
            nickname=ctx.nickname, title=res["title"]))
        return tr("Added to the queue ({position}): {title}").format(**res)


class QueueListCommand(Command):
    names = ("ql",)
    help = N_("Shows the queue")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        items = ctx.player.call("queue_list")
        if not items:
            return tr("The queue is empty")
        return tr("Queue:") + "\n" + "\n".join(f"{i + 1}. {t}" for i, t in enumerate(items))


class QueueClearCommand(Command):
    names = ("qc",)
    help = N_("NUMBER Removes a track from the queue. Without a number clears the queue")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        if arg.strip():
            title = ctx.player.call("queue_remove", _num(arg))
            return tr("Removed from the queue: {}").format(title)
        ctx.player.call("queue_clear")
        return tr("The queue is cleared")


class NowPlayingCommand(Command):
    names = ("np",)
    help = N_("Shows what is playing now")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        return ctx.bot.describe()


class ResetChatCommand(Command):
    names = ("reset",)
    help = N_("Clears the AI chat history")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        ctx.bot.ai.reset(ctx.bot.chat_key(ctx))
        return tr("Chat history cleared")


class StatusCommand(Command):
    names = ("status",)
    help = N_("Shows connection and player status")

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        return ctx.bot.status_report()


class DevicesCommand(Command):
    names = ("devices",)
    help = N_("Shows numbered sound output and input devices for SOUND_OUTPUT_DEVICE "
              "and SOUND_INPUT_DEVICE in .env")
    admin = True

    def __call__(self, ctx: Ctx, arg: str) -> str | None:
        return ctx.bot.list_sound_devices()


COMMANDS: list[type[Command]] = [
    HelpCommand, AboutCommand, PlayPauseCommand, PlayUrlCommand, ServiceCommand,
    StopCommand, PreviousTrackCommand, NextTrackCommand, SelectTrackCommand,
    SeekBackCommand, SeekForwardCommand, VolumeCommand, SpeedCommand, PitchCommand,
    FavoritesCommand, ModeCommand, GetLinkCommand, DownloadCommand, RecentsCommand,
    QueueAddCommand, QueueListCommand, QueueClearCommand, RadioListCommand,
    PauseCommand, ResumeCommand, NowPlayingCommand, ResetChatCommand, StatusCommand,
]


def _pos(track) -> str:
    total = (track.extra or {}).get("total", 0)
    return f" (1/{total})" if total and total > 1 else ""


def mode_help(current: str) -> str:
    modes = "\n".join(f"{k} {tr(v)}" for k, v in MODE_HELP.items())
    return tr("Current mode: {current_mode}\n{modes}").format(
        current_mode=tr(MODE_HELP.get(current, current)), modes=modes)


def service_help(services: list[dict], prefix: str = "") -> str:
    lines = []
    current = ""
    for s in services:
        if s["current"]:
            current = s["name"]
        if not s["enabled"]:
            err = s["error"].render(tr) if s["error"] is not None else ""
            lines.append(f"{s['name']} ({tr('Error: {}').format(err)})" if err
                         else f"{s['name']} (Error)")
        elif s["warning"]:
            lines.append(tr("{} (Warning: {})").format(s["name"], tr(s["warning"])))
        else:
            lines.append(s["name"])
    return tr("Current service: {current_service}\nAvailable:\n{available_services}\nsend "
              "sv SERVICE h for additional help").format(
        current_service=current, available_services="\n".join(lines))


def format_results(res: dict) -> str:
    items = res.get("items") or []
    if not items:
        return tr("The list is empty")
    label = {"recents": tr("Recent tracks"), "favorites": tr("Favorites")}.get(
        res.get("label", ""), res.get("label", ""))
    lines = [f"{label} ({len(items)}):"]
    for i, (title, duration) in enumerate(items):
        mark = " <" if res.get("active") and i == res.get("index") else ""
        dur = f" ({_fmt_time(duration)})" if duration else ""
        lines.append(f"{i + 1}. {title}{dur}{mark}")
    return "\n".join(lines)


__all__ = ["COMMANDS", "mode_help", "service_help", "format_results", "KIND_DIRECT",
           "KIND_LIVE"]

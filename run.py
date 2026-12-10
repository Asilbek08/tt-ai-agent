#!/usr/bin/env python3
"""TeamTalk AI bot — ishga tushirish nuqtasi.

  python run.py              botni ishga tushiradi
  python run.py devices      ovoz qurilmalari raqamlari (SOUND_*_DEVICE uchun)
  python run.py play "..."   pleyerni TeamTalk'siz sinab ko'rish
  python run.py ask "..."    Gemini javobini TeamTalk'siz sinab ko'rish
  python run.py locales      tarjimalarni kompilyatsiya qilish (.po -> .mo)
"""
from __future__ import annotations

import argparse
import sys

from src.config import load_config, validate
from src.logger import get_logger, setup_logging


def _bootstrap():
    cfg = load_config()
    setup_logging(cfg.log_level, cfg.root / "logs")
    return cfg, get_logger("run")


def cmd_run() -> int:
    cfg, log = _bootstrap()
    problems = validate(cfg)
    if problems:
        log.error("Konfiguratsiya to'liq emas:")
        for p in problems:
            log.error("  - %s", p)
        log.error(".env faylini to'ldiring (.env.example dan ko'chiring).")
        return 2

    from src.bot import TTBot

    bot = TTBot(cfg)
    try:
        code = bot.run_forever()
    finally:
        bot.closeTeamTalk()
    if bot.restart_requested:
        TTBot.restart_process()
    return code


def cmd_devices() -> int:
    """TTMediaBot: --devices. Raqamlar .env dagi SOUND_OUTPUT_DEVICE va
    SOUND_INPUT_DEVICE uchun."""
    cfg, log = _bootstrap()
    from src.player.mpv_player import output_devices
    from src.sound_devices import pick

    outputs = output_devices()
    out_sel = pick(outputs, cfg.sound_devices.output_device)
    import subprocess

    code = ("from src.tt.sdk import tt\n"
            "from src.tt.sound import input_devices\n"
            "c = tt.TeamTalk()\n"
            "for d in input_devices(c): print(d.index, d.id, d.name, sep='\\t')\n"
            "c.closeTeamTalk()\n")
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                          cwd=str(cfg.root))
    inputs = []
    for line in proc.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) == 3 and parts[0].isdigit():
            from src.sound_devices import SoundDevice

            inputs.append(SoundDevice(int(parts[0]), int(parts[1]), parts[2]))
    in_sel = pick(inputs, cfg.sound_devices.input_device)

    print("Output devices:")
    for d in outputs:
        print(f"\t{d.index}: {d.name}" + ("   <- SOUND_OUTPUT_DEVICE" if d is out_sel else ""))
    print()
    print("Input devices:")
    for d in inputs:
        print(f"\t{d.index}: {d.name}" + ("   <- SOUND_INPUT_DEVICE" if d is in_sel else ""))
    if not inputs:
        print("\t(TeamTalk SDK qurilmalarni bermadi)", proc.stderr.strip()[-300:])
    print()
    print(f".env: SOUND_OUTPUT_DEVICE={cfg.sound_devices.output_device}"
          f"{'' if out_sel else '  (TOPILMADI)'}, "
          f"SOUND_INPUT_DEVICE={cfg.sound_devices.input_device}"
          f"{'' if in_sel else '  (TOPILMADI)'}")
    return 0


def cmd_play(query: str) -> int:
    cfg, log = _bootstrap()
    from src.player.manager import make_player

    player = make_player(cfg)
    try:
        player.start()
        track = player.play(query)
        print("Ijro:", track.title)
        print("Havola:", track.url)
        print("\nOvozni bot tinglaydigan qurilmada tekshiring. To'xtatish: Ctrl+C")
        import time

        while True:
            time.sleep(5)
            print(" ", player.describe())
    except KeyboardInterrupt:
        pass
    finally:
        player.close()
    return 0


def cmd_ask(text: str) -> int:
    cfg, log = _bootstrap()
    from src.ai import make_chat

    def commands() -> str:
        from types import SimpleNamespace

        from src.commands import CommandProcessor

        fake = SimpleNamespace(cfg=cfg)
        proc = CommandProcessor(fake)
        try:
            return proc.reference("uz", cfg.command_prefix)
        finally:
            proc.shutdown()

    chat = make_chat(cfg.ai, lambda: "sinov rejimi, pleyer ishlamayapti",
                     cfg.command_prefix, commands_provider=commands)
    print(chat.ask("test", text, speaker="test"))
    return 0


def cmd_locales() -> int:
    from tools.locales import main as locales_main

    return locales_main(["compile"])


def main() -> int:
    parser = argparse.ArgumentParser(prog="run.py", description=__doc__)
    sub = parser.add_subparsers(dest="cmd")
    sub.add_parser("run", help="botni ishga tushirish (standart)")
    sub.add_parser("devices", help="ovoz qurilmalari raqamlari")
    p_play = sub.add_parser("play", help="pleyerni sinash")
    p_play.add_argument("query", help="qidiruv so'rovi yoki YouTube havolasi")
    p_ask = sub.add_parser("ask", help="Gemini javobini sinash")
    p_ask.add_argument("text", help="savol matni")
    sub.add_parser("locales", help="tarjimalarni kompilyatsiya qilish")

    args = parser.parse_args()
    cmd = args.cmd or "run"

    if cmd == "run":
        return cmd_run()
    if cmd == "devices":
        return cmd_devices()
    if cmd == "play":
        return cmd_play(args.query)
    if cmd == "ask":
        return cmd_ask(args.text)
    if cmd == "locales":
        return cmd_locales()
    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())

"""/dl: joriy trekni faylga yuklab olish (alohida qisqa jarayon).

Ishlatish (bot o'zi chaqiradi):
    python -m src.player.download <papka> [mp4]   < trek.json
Oxirgi qatorda fayl yo'li chiqadi; xato bo'lsa chiqish kodi 1 va xabar.

Alohida jarayon: yuklash uzoq davom etsa ham pleyer va bot sekinlashmaydi.
"""
from __future__ import annotations

import json
import sys


def main() -> int:
    from ..config import load_config
    from ..logger import setup_logging
    from .services import ServiceManager
    from .track import Entry

    if len(sys.argv) < 2:
        print("papka berilmadi", file=sys.stderr)
        return 2
    directory = sys.argv[1]
    entry = Entry.from_dict(json.loads(sys.stdin.read() or "{}"))
    if entry is None:
        print("trek ma'lumoti yo'q", file=sys.stderr)
        return 2

    cfg = load_config()
    setup_logging("WARNING", None)
    sm = ServiceManager(cfg)
    video = len(sys.argv) > 2 and sys.argv[2] == "mp4"
    service = sm.for_entry(entry)
    if video and service.name != "yt":
        print("video faqat YouTube dan yuklanadi", file=sys.stderr)
        return 2
    if service.name in ("vk", "yam"):
        service.initialize()
    try:
        path = (service.download(entry, directory, video=True) if video
                else service.download(entry, directory))
    finally:
        sm.close()
    print(path)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}"[:300], file=sys.stderr)
        sys.exit(1)

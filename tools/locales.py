#!/usr/bin/env python3
"""Tarjimalar bilan ishlash (TTMediaBot: tools/compile_locales.py va boshqalar).

  python tools/locales.py extract        kod -> locale/bot.pot shablon
  python tools/locales.py update         shablondan barcha .po fayllarni yangilash
  python tools/locales.py init LANG      yangi til qo'shish (masalan: init de)
  python tools/locales.py compile        .po -> .mo (bot faqat .mo ni o'qiydi)
  python tools/locales.py all            extract + update + compile
  python tools/locales.py stats          har bir tilda nechta matn tarjima qilingan

Kod ichida tarjima qilinadigan matnlar: tr("..."), N_("...") va tr_in(lang, "...").
Matnlar inglizcha; tarjimalar locale/<til>/LC_MESSAGES/bot.po da.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCALE_DIR = ROOT / "locale"
DOMAIN = "bot"
TEMPLATE = LOCALE_DIR / f"{DOMAIN}.pot"
SOURCES = [ROOT / "src", ROOT / "run.py"]
KEYWORDS = {"tr": None, "N_": None, "tr_in": (2,)}


def _po_files() -> list[Path]:
    return sorted(LOCALE_DIR.glob(f"*/LC_MESSAGES/{DOMAIN}.po"))


def extract() -> None:
    from babel.messages.catalog import Catalog
    from babel.messages.extract import extract_from_file
    from babel.messages.pofile import write_po

    catalog = Catalog(project="TT AI Agent", charset="utf-8")
    files: list[Path] = []
    for src in SOURCES:
        files += [src] if src.is_file() else sorted(src.rglob("*.py"))
    for path in files:
        rel = path.relative_to(ROOT).as_posix()
        for lineno, message, comments, context in extract_from_file(
            "python", str(path), keywords=KEYWORDS, comment_tags=("TRANSLATORS:",),
            options={"encoding": "utf-8"},
        ):
            catalog.add(message, None, [(rel, lineno)], auto_comments=comments,
                        context=context)
    LOCALE_DIR.mkdir(exist_ok=True)
    with TEMPLATE.open("wb") as f:
        write_po(f, catalog, width=0, sort_output=False)
    print(f"{TEMPLATE.relative_to(ROOT)}: {len(catalog)} ta matn")


def update() -> None:
    from babel.messages.pofile import read_po, write_po

    with TEMPLATE.open("rb") as f:
        template = read_po(f)
    for po in _po_files():
        with po.open("rb") as f:
            catalog = read_po(f, locale=po.parent.parent.name)
        catalog.update(template, no_fuzzy_matching=True)
        with po.open("wb") as f:
            write_po(f, catalog, width=0, omit_header=False, ignore_obsolete=True)
        print(f"{po.relative_to(ROOT)}: yangilandi")


def init(lang: str) -> None:
    from babel.messages.pofile import read_po, write_po

    po = LOCALE_DIR / lang / "LC_MESSAGES" / f"{DOMAIN}.po"
    if po.exists():
        print(f"{po.relative_to(ROOT)} allaqachon bor")
        return
    with TEMPLATE.open("rb") as f:
        catalog = read_po(f, locale=lang)
    catalog.locale = lang
    po.parent.mkdir(parents=True, exist_ok=True)
    with po.open("wb") as f:
        write_po(f, catalog, width=0)
    print(f"{po.relative_to(ROOT)}: yaratildi")


def compile_all() -> int:
    from babel.messages.mofile import write_mo
    from babel.messages.pofile import read_po

    errors = 0
    for po in _po_files():
        with po.open("rb") as f:
            catalog = read_po(f, locale=po.parent.parent.name)
        for message, problems in catalog.check():
            for problem in problems:
                errors += 1
                print(f"{po.relative_to(ROOT)}: {message.id!r}: {problem}")
        mo = po.with_suffix(".mo")
        with mo.open("wb") as f:
            write_mo(f, catalog, use_fuzzy=False)
        print(f"{mo.relative_to(ROOT)}: kompilyatsiya qilindi")
    return 1 if errors else 0


def stats() -> None:
    from babel.messages.pofile import read_po

    for po in _po_files():
        with po.open("rb") as f:
            catalog = read_po(f)
        msgs = [m for m in catalog if m.id]
        done = [m for m in msgs if m.string and not m.fuzzy]
        print(f"{po.parent.parent.name:6} {len(done):4}/{len(msgs)}")


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    cmd = argv[0] if argv else "compile"
    if cmd == "extract":
        extract()
    elif cmd == "update":
        update()
    elif cmd == "init" and len(argv) > 1:
        init(argv[1])
    elif cmd == "compile":
        return compile_all()
    elif cmd == "all":
        extract()
        update()
        return compile_all()
    elif cmd == "stats":
        stats()
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

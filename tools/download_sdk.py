#!/usr/bin/env python3
"""TeamTalk 5 SDK ni yuklab olib, sdk/Library ichiga joylaydi.

  python tools/download_sdk.py                # joriy platformaga
  python tools/download_sdk.py --platform ubuntu22_x86_64
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION = "5.19a"
BASE = "https://bearware.dk/teamtalksdk"

PLATFORMS = {
    "win32": "win64",
    "linux": "ubuntu22_x86_64",
    "darwin": "darwin",
}

SEVEN_ZIP = [
    "7z",
    r"C:\Program Files\7-Zip\7z.exe",
    r"C:\Program Files (x86)\7-Zip\7z.exe",
    "/usr/bin/7z",
    "/usr/bin/7za",
    "/usr/bin/p7zip",
]


def find_7z() -> str | None:
    """7-Zip binarini qaytaradi; topilmasa None (py7zr ishlatiladi)."""
    for candidate in SEVEN_ZIP:
        if shutil.which(candidate) or Path(candidate).exists():
            return candidate
    return None


def extract(archive: Path, dest: Path) -> None:
    """Arxivni ochadi: 7z binari bo'lmasa py7zr (pip) bilan.

    Serverda root bo'lmasa p7zip-full o'rnatib bo'lmaydi, shuning uchun
    sof python kutubxonasiga qaytamiz.
    """
    seven = find_7z()
    if seven:
        subprocess.run(
            [seven, "x", "-y", f"-o{dest}", str(archive)],
            check=True, stdout=subprocess.DEVNULL,
        )
        return

    try:
        import py7zr
    except ImportError:
        sys.exit(
            "Arxivni ochish uchun 7-Zip yoki py7zr kerak: "
            "pip install py7zr  (yoki: sudo apt install p7zip-full)"
        )
    print("  (py7zr bilan ochilmoqda)")
    with py7zr.SevenZipFile(archive, mode="r") as z:
        z.extractall(path=dest)


def download(url: str, dest: Path) -> None:
    print(f"yuklanmoqda: {url}")
    with urllib.request.urlopen(url, timeout=120) as resp, dest.open("wb") as out:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        while chunk := resp.read(256 * 1024):
            out.write(chunk)
            done += len(chunk)
            if total:
                print(f"\r  {done * 100 // total}%", end="", flush=True)
    print()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", default=VERSION)
    ap.add_argument("--platform", default=PLATFORMS.get(sys.platform))
    args = ap.parse_args()

    if not args.platform:
        sys.exit(f"'{sys.platform}' uchun platforma nomini --platform bilan bering")

    name = f"tt5sdk_v{args.version}_{args.platform}.7z"
    url = f"{BASE}/v{args.version}/{name}"

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        archive = tmp / name
        download(url, archive)

        print("ochilmoqda...")
        extract(archive, tmp / "x")

        src_py = next(tmp.rglob("Library/TeamTalkPy"), None)
        src_dll = next(tmp.rglob("Library/TeamTalk_DLL"), None)
        if src_py is None or src_dll is None:
            sys.exit("arxiv tarkibi kutilganidan farq qiladi")

        dst = ROOT / "sdk" / "Library"
        for folder, source in (("TeamTalkPy", src_py), ("TeamTalk_DLL", src_dll)):
            target = dst / folder
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(source, target)
            print(f"  -> {target.relative_to(ROOT)}")

        shutil.rmtree(dst / "TeamTalkPy" / "test", ignore_errors=True)

    (ROOT / "sdk" / "VERSION").write_text(args.version + "\n", encoding="utf-8")
    print(f"\nTayyor: TeamTalk SDK {args.version} ({args.platform})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

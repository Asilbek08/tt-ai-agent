"""`.env` ni Linux serverga moslaydi (sirlarni o'zgartirmaydi).

Windowsdagi qiymatlar (Line 1 / WASAPI) Linuxda ishlamaydi — ularni
PulseAudio null-sink ga o'tkazadi. Boshqa qatorlarga tegmaydi.
"""
from __future__ import annotations

import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
ENV = ROOT / ".env"

SINK = os.environ.get("PULSE_SINK", "tt_sink")

LINUX_VALUES = {
    "SOUND_OUTPUT_DEVICE": f"pulse/{SINK}",
    "SOUND_INPUT_DEVICE": f"Monitor of {SINK}",
    "STREAM_NODE_PATH": str(pathlib.Path.home() / ".local/bin/node"),
    "STREAM_POT_BASE_URL": "http://127.0.0.1:4418",
}

if not ENV.exists():
    example = ROOT / ".env.example"
    if not example.exists():
        sys.exit(".env va .env.example topilmadi")
    ENV.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
    ENV.chmod(0o600)
    print(".env yaratildi (.env.example dan) — TT_HOST, login va kalitlarni to'ldiring")

lines = ENV.read_text(encoding="utf-8").splitlines()
seen = set()
out = []
changed = []

for line in lines:
    stripped = line.strip()
    if not stripped or stripped.startswith("#") or "=" not in stripped:
        out.append(line)
        continue
    key = stripped.split("=", 1)[0].strip()
    if key in LINUX_VALUES:
        seen.add(key)
        new = f"{key}={LINUX_VALUES[key]}"
        if new != stripped:
            changed.append(f"  {key}: {stripped.split('=', 1)[1]!r} -> {LINUX_VALUES[key]!r}")
        out.append(new)
    else:
        out.append(line)

for key, value in LINUX_VALUES.items():
    if key not in seen:
        out.append(f"{key}={value}")
        changed.append(f"  {key} qo'shildi -> {value!r}")

ENV.write_text("\n".join(out) + "\n", encoding="utf-8")
print(".env Linuxga moslandi" if changed else ".env allaqachon mos")
for c in changed:
    print(c)

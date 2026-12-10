"""Ovoz qurilmalari (TTMediaBot: bot/sound_devices.py) — SDK siz umumiy qism.

.env da qurilmalar raqam bilan beriladi (TTMediaBot: sound_devices):
  SOUND_OUTPUT_DEVICE — pleyer (mpv) ovozni chiqaradigan qurilma
  SOUND_INPUT_DEVICE  — TeamTalk shu qurilmani bot mikrofoni qilib uzatadi
Raqamlar ro'yxati: `python run.py devices` (yoki botda admin: devices).
Raqam o'rniga qurilma nomi (yoki nom bo'lagi) yozilsa ham topiladi.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class SoundDevice:
    index: int
    id: int | str
    name: str

    def __str__(self) -> str:
        return f"{self.index}: {self.name}"


def pick(devices: list, value: str):
    """Raqam (TTMediaBot) yoki nom/nom bo'lagi bo'yicha qurilma; topilmasa None."""
    value = (value or "").strip()
    if value.lstrip("-").isdigit():
        i = int(value)
        return devices[i] if 0 <= i < len(devices) else None
    low = value.lower()
    if not low:
        return None

    def names(d) -> list[str]:
        return [str(d.name).lower(), str(d.id).lower()]

    for d in devices:
        if low in names(d):
            return d
    for d in devices:
        if any(low in n for n in names(d)):
            return d
    return None

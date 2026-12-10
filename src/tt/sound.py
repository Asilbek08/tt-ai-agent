"""Ovoz qurilmalari — TTMediaBot dagi kabi (bot/sound_devices.py).

.env da qurilmalar raqam bilan beriladi (TTMediaBot: sound_devices):
  SOUND_OUTPUT_DEVICE — pleyer (mpv) ovozni chiqaradigan qurilma
  SOUND_INPUT_DEVICE  — TeamTalk shu qurilmani bot mikrofoni qilib uzatadi
Raqamlar ro'yxati: `python run.py devices` (yoki botda admin: devices).

Kirish ro'yxati TTMediaBot dagidek tuziladi: Windowsda faqat WASAPI kirish
qurilmalari, boshqa tizimlarda TeamTalk ko'rsatgan barcha qurilmalar.
Raqam o'rniga qurilma nomi (yoki nom bo'lagi) yozilsa ham topiladi.
"""
from __future__ import annotations

import sys

from ..logger import get_logger
from ..sound_devices import SoundDevice
from .sdk import SoundSystem, tt, ttstr

log = get_logger("tt.sound")


def input_devices(client: "tt.TeamTalk") -> list[SoundDevice]:
    """TTMediaBot: TeamTalk.get_input_devices()."""
    out: list[SoundDevice] = []
    for d in client.getSoundDevices():
        if sys.platform == "win32" and not (
                d.nSoundSystem == SoundSystem.SOUNDSYSTEM_WASAPI
                and d.nMaxOutputChannels == 0):
            continue
        out.append(SoundDevice(index=len(out), id=int(d.nDeviceID),
                               name=ttstr(d.szDeviceName)))
    return out

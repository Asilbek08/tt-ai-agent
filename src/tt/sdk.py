"""TeamTalkPy ni sdk/Library dan yuklash.

TeamTalk5.py o'zi DLL ni `<TeamTalkPy>/../TeamTalk_DLL` dan izlaydi, shuning uchun
sdk/Library/{TeamTalkPy,TeamTalk_DLL} tuzilmasi saqlangan bo'lishi kerak.
"""
from __future__ import annotations

import ctypes
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
SDK_LIB = ROOT / "sdk" / "Library"


def _bootstrap():
    if not (SDK_LIB / "TeamTalkPy" / "TeamTalk5.py").exists():
        raise RuntimeError(
            f"TeamTalk SDK topilmadi: {SDK_LIB}\n"
            "SDK ni yuklash uchun: python tools/download_sdk.py"
        )
    p = str(SDK_LIB)
    if p not in sys.path:
        sys.path.insert(0, p)

    if sys.platform != "win32":
        name = "libTeamTalk5.dylib" if sys.platform == "darwin" else "libTeamTalk5.so"
        lib = SDK_LIB / "TeamTalk_DLL" / name
        if lib.exists():
            ctypes.CDLL(str(lib), mode=ctypes.RTLD_GLOBAL)

    import TeamTalkPy
    from TeamTalkPy import TeamTalk5

    return TeamTalkPy, TeamTalk5


tt, tt5 = _bootstrap()

TextMsgType = tt.TextMsgType
ClientEvent = tt.ClientEvent
SoundSystem = tt.SoundSystem
Subscription = tt.Subscription
UserRight = tt.UserRight
ttstr = tt.ttstr
buildTextMessage = tt.buildTextMessage


def sdk_version() -> str:
    return ttstr(tt.getVersion())

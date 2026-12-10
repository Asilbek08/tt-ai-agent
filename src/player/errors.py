"""Pleyer xatolari: foydalanuvchiga ko'rinadigan matn tarjima qilinadigan bo'ladi.

Xato pleyer jarayonida yuzaga keladi, lekin matn bot jarayonida joriy
tilga tarjima qilinadi: `tr(err.msg).format(*err.args_, **err.kw)`.
"""
from __future__ import annotations


def N_(message: str) -> str:
    return message


class PlayerError(Exception):
    def __init__(self, msg: str, *args, **kw):
        super().__init__(msg)
        self.msg = msg
        self.args_ = args
        self.kw = kw

    def __reduce__(self):
        return (_rebuild, (self.msg, self.args_, self.kw))

    def render(self, translate) -> str:
        try:
            return translate(self.msg).format(*self.args_, **self.kw)
        except (IndexError, KeyError, ValueError):
            return translate(self.msg)


def _rebuild(msg, args, kw):
    return PlayerError(msg, *args, **kw)


class ServiceError(PlayerError):
    """Provayder ishlamayapti yoki o'chirilgan."""

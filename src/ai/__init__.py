"""AI suhbat: Gemini (Google AI Studio, bepul tarif)."""
from __future__ import annotations

from typing import Callable

from ..config import AIConfig


def make_chat(cfg: AIConfig, state_provider: Callable[[], str] | None = None,
              prefix: str = "/", server_provider: Callable[[], str] | None = None,
              commands_provider: Callable[[], str] | None = None, max_volume: int = 100):
    from .gemini import GeminiChat

    return GeminiChat(cfg, state_provider, prefix, server_provider, commands_provider,
                      max_volume=max_volume)

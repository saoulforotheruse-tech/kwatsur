"""Langues proposées à l'utilisateur. Le français reste la langue par défaut."""

from typing import Literal

Language = Literal["fr", "en"]
DEFAULT_LANGUAGE: Language = "fr"

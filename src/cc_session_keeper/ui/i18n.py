from __future__ import annotations

_language = "zh"


def set_language(language: str) -> None:
    global _language
    _language = "en" if str(language).lower().startswith("en") else "zh"


def tr(chinese: str, english: str) -> str:
    return english if _language == "en" else chinese

from __future__ import annotations

from datetime import datetime


def format_size(size: float) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(value) < 1024.0 or unit == "TB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{value:.1f} TB"


def format_datetime(value: datetime | None) -> str:
    if value is None:
        return "—"
    try:
        return value.astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except (OSError, OverflowError, ValueError):
        return "—"


def format_offset(seconds: float | None) -> str:
    if seconds is None:
        return "使用最新会话时间兜底"
    sign = "+" if seconds >= 0 else ""
    return f"{sign}{seconds:.1f} 秒"

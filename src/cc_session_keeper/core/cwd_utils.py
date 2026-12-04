from __future__ import annotations

from pathlib import PurePosixPath, PureWindowsPath


def is_windows_cwd(cwd: str) -> bool:
    value = str(cwd or "").strip()
    if not value:
        return False
    path = PureWindowsPath(value)
    return bool(path.drive) or value.startswith(("\\\\", "//"))


def cwd_display_name(cwd: str, fallback: str = "") -> str:
    value = str(cwd or "").strip()
    if not value:
        return fallback
    path_type = PureWindowsPath if is_windows_cwd(value) else PurePosixPath
    name = path_type(value).name
    return name if name and name not in {".", ".."} else fallback


def resume_command(cwd: str, session_id: str) -> str:
    path = str(cwd or "")
    identifier = str(session_id)
    if is_windows_cwd(path):
        escaped = path.replace("'", "''")
        return f"Set-Location -LiteralPath '{escaped}'; claude --resume {identifier}"
    escaped = path.replace("'", "'\"'\"'")
    return f"cd '{escaped}' && claude --resume {identifier}"

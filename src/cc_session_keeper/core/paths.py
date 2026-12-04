from __future__ import annotations

import hashlib
import logging
import os
from pathlib import Path
from typing import Union

logger = logging.getLogger(__name__)

PathLike = Union[str, os.PathLike[str]]


def clean_path_input(raw: PathLike) -> str:
    value = os.fspath(raw).strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        value = value[1:-1].strip()
    return os.path.expanduser(os.path.expandvars(value))


def normalize_root(path: PathLike) -> Path:
    cleaned = clean_path_input(path)
    if not cleaned:
        raise ValueError("路径不能为空")
    return Path(os.path.normpath(os.path.abspath(cleaned)))


def smart_correct_root(path: PathLike) -> tuple[Path, str | None]:
    root = normalize_root(path)
    if root.name.casefold() == "projects" and root.parent.name.casefold() == ".claude":
        return root.parent, "已自动调整为 Claude 数据根目录（.claude）。"

    candidate = root / ".claude"
    try:
        if candidate.is_dir():
            return candidate, "检测到所选目录下的 .claude，已自动调整数据根目录。"
    except OSError:
        logger.warning("检查所选目录下的 .claude 失败", exc_info=True)
    return root, None


def identify_path_type(path: PathLike) -> str:
    value = clean_path_input(path)
    normalized = value.replace("/", "\\")
    if normalized.startswith("\\\\"):
        server = normalized.lstrip("\\").split("\\", 1)[0].casefold()
        if server in {"wsl$", "wsl.localhost"}:
            return "wsl"
        return "unc"

    if os.name == "nt" and len(normalized) >= 2 and normalized[1] == ":":
        try:
            import ctypes

            drive_root = normalized[:2] + "\\"
            drive_type = ctypes.windll.kernel32.GetDriveTypeW(drive_root)
            if drive_type == 4:
                return "mapped"
        except (AttributeError, OSError, TypeError, ValueError):
            logger.warning("识别映射盘失败", exc_info=True)
    return "local"


def to_long_path(path: PathLike) -> Path:
    value = os.fspath(path)
    if os.name != "nt" or len(value) <= 260:
        return Path(value)

    absolute = os.path.abspath(value)
    if absolute.startswith("\\\\?\\"):
        return Path(absolute)
    if absolute.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + absolute.lstrip("\\"))
    return Path("\\\\?\\" + absolute)


def logical_path(path: PathLike) -> Path:
    value = os.fspath(path)
    if os.name == "nt" and value.startswith("\\\\?\\UNC\\"):
        return Path("\\\\" + value[8:])
    if os.name == "nt" and value.startswith("\\\\?\\"):
        return Path(value[4:])
    return Path(value)


def normalized_compare_key(path: PathLike) -> str:
    value = str(normalize_root(path))
    if os.name == "nt":
        return os.path.normcase(value).casefold()
    return value


def cache_name(path: PathLike) -> str:
    digest = hashlib.sha1(normalized_compare_key(path).encode("utf-8")).hexdigest()
    return f"{digest}.json"


def ensure_within(root: PathLike, candidate: PathLike) -> Path:
    root_path = logical_path(to_long_path(normalize_root(root)).resolve(strict=False))
    candidate_path = Path(candidate)
    if not candidate_path.is_absolute():
        candidate_path = root_path / candidate_path
    resolved = logical_path(to_long_path(candidate_path).resolve(strict=False))
    if resolved != root_path and root_path not in resolved.parents:
        raise ValueError(f"路径超出根目录：{candidate}")
    return resolved


def safe_join(root: PathLike, relative: PathLike) -> Path:
    relative_path = Path(relative)
    if relative_path.is_absolute():
        raise ValueError("相对路径不能为绝对路径")
    return ensure_within(root, relative_path)


def directory_size(path: PathLike) -> int:
    total = 0
    pending = [Path(path)]
    while pending:
        current = pending.pop()
        try:
            with os.scandir(to_long_path(current)) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            pending.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            total += (
                                to_long_path(Path(entry.path))
                                .stat(follow_symlinks=False)
                                .st_size
                            )
                    except OSError:
                        logger.warning(
                            "统计目录项大小失败：%s", entry.path, exc_info=True
                        )
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError:
            logger.warning("统计目录大小失败：%s", current, exc_info=True)
    return total

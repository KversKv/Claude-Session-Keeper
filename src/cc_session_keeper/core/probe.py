from __future__ import annotations

import concurrent.futures
import logging
import os
import tempfile
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Union

from .models import ProbeCheck, ProbeResult
from .paths import (
    identify_path_type,
    normalize_root,
    normalized_compare_key,
    to_long_path,
)

logger = logging.getLogger(__name__)

PathLike = Union[str, os.PathLike[str]]


def _add_check(result: ProbeResult, status: str, label: str, detail: str = "") -> None:
    result.checks.append(ProbeCheck(status=status, label=label, detail=detail))


def _contains_jsonl(projects: Path) -> bool:
    with os.scandir(to_long_path(projects)) as projects_entries:
        for project_entry in projects_entries:
            if not project_entry.is_dir(follow_symlinks=False):
                continue
            with os.scandir(to_long_path(Path(project_entry.path))) as session_entries:
                for session_entry in session_entries:
                    if session_entry.name.lower().endswith(
                        ".jsonl"
                    ) and session_entry.is_file(follow_symlinks=False):
                        return True
    return False


def _check_vscode_cache(result: ProbeResult, root: Path) -> None:
    cache = (
        root.parent
        / ".vscode-server"
        / "data"
        / "User"
        / "globalStorage"
        / "anthropic.claude-code"
    )
    try:
        result.vscode_cache = to_long_path(cache).is_dir()
    except OSError:
        logger.warning("检测 VS Code Remote 缓存失败", exc_info=True)
        result.vscode_cache = False
    if result.vscode_cache:
        _add_check(
            result,
            "info",
            "VS Code Remote 缓存",
            "检测到上级目录存在 Claude Code 缓存，仅作提示。",
        )


def probe_root(path: PathLike) -> ProbeResult:
    try:
        root = normalize_root(path)
    except Exception:
        logger.warning("规范化探测路径失败", exc_info=True)
        return ProbeResult(
            root=os.fspath(path),
            exists=False,
            readable=False,
            has_projects=False,
            has_jsonl=False,
            writable=False,
            read_only=True,
            path_type="local",
            clock_offset=None,
            clock_source="fallback",
            checks=[ProbeCheck(status="error", label="路径", detail="路径格式无效。")],
        )

    try:
        path_type = identify_path_type(root)
    except Exception:
        logger.warning("识别根目录类型失败", exc_info=True)
        path_type = "local"
    result = ProbeResult(
        root=str(root),
        exists=False,
        readable=False,
        has_projects=False,
        has_jsonl=False,
        writable=False,
        read_only=True,
        path_type=path_type,
        clock_offset=None,
        clock_source="fallback",
    )
    _add_check(result, "ok", "路径类型", path_type)

    try:
        result.exists = to_long_path(root).is_dir()
        if result.exists:
            _add_check(result, "ok", "根目录", "目录存在。")
        else:
            _add_check(result, "error", "根目录", "目录不存在或不是目录。")
            _check_vscode_cache(result, root)
            return result
    except Exception:
        logger.warning("检查根目录是否存在失败：%s", root, exc_info=True)
        _add_check(result, "error", "根目录", "无法检查目录，请确认路径和访问权限。")
        return result

    try:
        with os.scandir(to_long_path(root)) as entries:
            next(entries, None)
        result.readable = True
        _add_check(result, "ok", "读取权限", "目录可读取。")
    except Exception:
        logger.warning("检查根目录读取权限失败：%s", root, exc_info=True)
        _add_check(result, "error", "读取权限", "目录不可读取，请检查权限或网络连接。")

    projects = root / "projects"
    try:
        result.has_projects = to_long_path(projects).is_dir()
        if result.has_projects:
            _add_check(result, "ok", "projects 目录", "已找到 projects 目录。")
        else:
            _add_check(
                result, "warning", "projects 目录", "未找到 projects 目录，仍可继续。"
            )
    except Exception:
        logger.warning("检查 projects 目录失败：%s", projects, exc_info=True)
        _add_check(
            result, "warning", "projects 目录", "无法检查 projects 目录，仍可继续。"
        )

    if result.has_projects:
        try:
            result.has_jsonl = _contains_jsonl(projects)
            if result.has_jsonl:
                _add_check(result, "ok", "会话文件", "已找到 JSONL 会话文件。")
            else:
                _add_check(
                    result, "warning", "会话文件", "未找到 JSONL 会话文件，仍可继续。"
                )
        except Exception:
            logger.warning("检查 JSONL 会话文件失败：%s", projects, exc_info=True)
            _add_check(
                result, "warning", "会话文件", "无法检查 JSONL 会话文件，仍可继续。"
            )
    else:
        _add_check(
            result, "warning", "会话文件", "没有 projects 目录，未检查会话文件。"
        )

    probe_path: Path | None = None
    try:
        trash = root / ".cc-keeper-trash"
        to_long_path(trash).mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=to_long_path(trash), prefix=".write-probe-", delete=False
        ) as handle:
            probe_path = Path(handle.name)
            handle.write(b"cc-session-keeper probe")
            handle.flush()
        remote_mtime = probe_path.stat().st_mtime
        result.clock_offset = remote_mtime - time.time()
        result.clock_source = "probe"
        probe_path.unlink()
        probe_path = None
        result.writable = True
        result.read_only = False
        _add_check(result, "ok", "写入权限", "回收站目录可写，时钟偏差检测成功。")
    except Exception:
        logger.warning("根目录写入或时钟探测失败：%s", root, exc_info=True)
        result.writable = False
        result.read_only = True
        result.clock_offset = None
        result.clock_source = "fallback"
        _add_check(
            result,
            "warning",
            "写入权限",
            "无法在 .cc-keeper-trash 创建并删除探测文件，将按只读模式处理。",
        )
    finally:
        if probe_path is not None:
            try:
                probe_path.unlink(missing_ok=True)
            except OSError:
                logger.warning("清理写入探测文件失败：%s", probe_path, exc_info=True)

    _check_vscode_cache(result, root)
    return result


def _existing_directory(path: PathLike) -> list[str]:
    try:
        candidate = normalize_root(path)
        return [str(candidate)] if to_long_path(candidate).is_dir() else []
    except Exception:
        logger.warning("探测候选目录失败：%s", path, exc_info=True)
        return []


def _windows_drives() -> list[str]:
    try:
        import ctypes

        bitmask = ctypes.windll.kernel32.GetLogicalDrives()
        return [
            f"{chr(ord('A') + index)}:\\"
            for index in range(26)
            if bitmask & (1 << index)
        ]
    except (AttributeError, OSError, TypeError, ValueError):
        logger.warning("枚举 Windows 驱动器失败", exc_info=True)
        return []


def _windows_drive_candidates(drive: str) -> list[str]:
    if identify_path_type(drive) != "mapped":
        return []
    candidates = _existing_directory(Path(drive) / ".claude")
    home = Path(drive) / "home"
    try:
        with os.scandir(home) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    candidates.extend(_existing_directory(Path(entry.path) / ".claude"))
    except FileNotFoundError:
        pass
    except Exception:
        logger.warning("探测映射盘 home 目录失败：%s", home, exc_info=True)
    return candidates


def _wsl_candidates() -> list[str]:
    candidates: list[str] = []
    wsl_root = Path("\\\\wsl$\\")
    try:
        with os.scandir(wsl_root) as distributions:
            for distribution in distributions:
                if not distribution.is_dir(follow_symlinks=False):
                    continue
                home = Path(distribution.path) / "home"
                try:
                    with os.scandir(home) as users:
                        for user in users:
                            if user.is_dir(follow_symlinks=False):
                                candidates.extend(
                                    _existing_directory(Path(user.path) / ".claude")
                                )
                except FileNotFoundError:
                    continue
                except Exception:
                    logger.warning("探测 WSL home 目录失败：%s", home, exc_info=True)
    except FileNotFoundError:
        return []
    except Exception:
        logger.warning("枚举 WSL 发行版失败", exc_info=True)
    return candidates


def discover_candidates(
    recent: Iterable[str] | None = None, timeout: float = 3.0
) -> list[str]:
    tasks: list[concurrent.futures.Future[list[str]]] = []
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=32)
    try:
        tasks.append(executor.submit(_existing_directory, Path.home() / ".claude"))
        for item in recent or []:
            if isinstance(item, str) and item.strip():
                tasks.append(executor.submit(_existing_directory, item))
        if os.name == "nt":
            for drive in _windows_drives():
                tasks.append(executor.submit(_windows_drive_candidates, drive))
            tasks.append(executor.submit(_wsl_candidates))

        if not tasks:
            return []
        done, pending = concurrent.futures.wait(tasks, timeout=max(0.0, float(timeout)))
        for future in pending:
            future.cancel()

        candidates: list[str] = []
        seen: set[str] = set()
        for future in tasks:
            if future not in done:
                continue
            try:
                values = future.result()
            except Exception:
                logger.warning("候选目录探测任务失败", exc_info=True)
                continue
            for value in values:
                try:
                    key = normalized_compare_key(value)
                except (OSError, RuntimeError, ValueError):
                    logger.warning("规范化候选目录失败：%s", value, exc_info=True)
                    continue
                if key not in seen:
                    seen.add(key)
                    candidates.append(value)
        return candidates
    finally:
        executor.shutdown(wait=False, cancel_futures=True)

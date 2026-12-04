from __future__ import annotations

import codecs
import json
import logging
import os
import stat
import tempfile
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path

from .models import HistoryResult
from .paths import logical_path, to_long_path

logger = logging.getLogger(__name__)


def filter_history(
    root: str | os.PathLike[str],
    cwds: Iterable[str],
) -> HistoryResult:
    root_path = logical_path(to_long_path(Path(root).expanduser()).resolve())
    history_path = root_path / "history.jsonl"
    targets = set(cwds)
    if not to_long_path(history_path).exists():
        return HistoryResult(removed=0, retained=0, backup_path="")

    try:
        original = to_long_path(history_path).read_bytes()
        content = original.removeprefix(codecs.BOM_UTF8)
        lines = content.splitlines(keepends=True)
        retained_lines: list[bytes] = []
        removed = 0
        for line in lines:
            if targets and _matches_target(line, targets):
                removed += 1
            else:
                retained_lines.append(line)
        if removed == 0:
            return HistoryResult(
                removed=0, retained=len(retained_lines), backup_path=""
            )

        backup_path = _write_backup(history_path, original)
        source_stat = to_long_path(history_path).stat()
        descriptor = -1
        temporary_path: Path | None = None
        try:
            descriptor, temporary_name = tempfile.mkstemp(
                prefix=".history.jsonl.",
                suffix=".tmp",
                dir=to_long_path(root_path),
            )
            temporary_path = Path(temporary_name)
            with os.fdopen(descriptor, "wb") as handle:
                descriptor = -1
                handle.writelines(retained_lines)
                handle.flush()
                os.fsync(handle.fileno())
            try:
                os.chmod(
                    to_long_path(temporary_path), stat.S_IMODE(source_stat.st_mode)
                )
            except OSError:
                logger.warning(
                    "无法保留 history.jsonl 的文件权限：%s", history_path, exc_info=True
                )
            os.replace(to_long_path(temporary_path), to_long_path(history_path))
            temporary_path = None
        except Exception:
            if descriptor >= 0:
                os.close(descriptor)
            if temporary_path is not None and os.path.lexists(
                to_long_path(temporary_path)
            ):
                try:
                    os.unlink(to_long_path(temporary_path))
                except OSError:
                    logger.warning(
                        "清理历史记录临时文件失败：%s", temporary_path, exc_info=True
                    )
            logger.error(
                "更新 history.jsonl 失败，备份保留在：%s", backup_path, exc_info=True
            )
            raise

        return HistoryResult(
            removed=removed,
            retained=len(retained_lines),
            backup_path=str(backup_path),
        )
    except Exception:
        logger.error("过滤历史记录失败：%s", history_path, exc_info=True)
        raise


def _matches_target(line: bytes, targets: set[str]) -> bool:
    try:
        record = json.loads(line.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return False
    if not isinstance(record, dict):
        return False
    project = record.get("project")
    cwd = record.get("cwd")
    return (isinstance(project, str) and project in targets) or (
        isinstance(cwd, str) and cwd in targets
    )


def _write_backup(history_path: Path, original: bytes) -> Path:
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    index = 0
    while True:
        suffix = f"-{index}" if index else ""
        backup_path = history_path.with_name(
            f"{history_path.name}.bak-{timestamp}{suffix}"
        )
        try:
            with to_long_path(backup_path).open("xb") as handle:
                handle.write(original)
                handle.flush()
                os.fsync(handle.fileno())
            try:
                source_mode = stat.S_IMODE(to_long_path(history_path).stat().st_mode)
                os.chmod(to_long_path(backup_path), source_mode)
            except OSError:
                logger.warning(
                    "无法保留历史记录备份权限：%s", backup_path, exc_info=True
                )
            return backup_path
        except FileExistsError:
            index += 1

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import stat
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Union

from .cwd_utils import cwd_display_name
from .models import Project, ScanResult, Session
from .parser import parse_session, search_text
from .paths import (
    cache_name,
    directory_size,
    logical_path,
    normalize_root,
    normalized_compare_key,
    safe_join,
    to_long_path,
)

logger = logging.getLogger(__name__)

PathLike = Union[str, os.PathLike[str]]
ProgressCallback = Callable[[int, int], None]
CancelCallback = Callable[[], bool]


class ScanCancelled(Exception):
    """扫描已被调用方取消。"""


@dataclass(slots=True)
class _SessionFile:
    path: Path
    project_dir: Path
    relative_path: str
    mtime: float
    file_size: int


def default_cache_dir() -> Path:
    if os.name == "nt":
        local_app_data = os.environ.get("LOCALAPPDATA")
        base = (
            Path(local_app_data)
            if local_app_data
            else Path.home() / "AppData" / "Local"
        )
        return base / "cc-session-keeper" / "cache"
    return Path.home() / ".cache" / "cc-session-keeper" / "cache"


def _check_cancel(cancel: CancelCallback | None) -> None:
    if cancel is not None and cancel():
        raise ScanCancelled("扫描已取消")


def _report_progress(
    progress: ProgressCallback | None, scanned: int, total: int
) -> None:
    if progress is None:
        return
    try:
        progress(scanned, total)
    except Exception:
        logger.warning("扫描进度回调失败", exc_info=True)


def _mtime_datetime(value: float) -> datetime | None:
    try:
        return datetime.fromtimestamp(value, tz=timezone.utc)
    except (OSError, OverflowError, ValueError):
        logger.warning("文件修改时间无法转换为日期时间：%s", value, exc_info=True)
        return None


class SessionScanner:
    def __init__(
        self,
        root: PathLike,
        cache_dir: PathLike | None = None,
        clock_offset: float | None = None,
        active_minutes: int = 5,
        deep: bool = False,
    ) -> None:
        self.root = normalize_root(root)
        self.cache_dir = (
            normalize_root(cache_dir) if cache_dir is not None else default_cache_dir()
        )
        self.clock_offset = clock_offset
        self.active_minutes = max(0, int(active_minutes))
        self.deep = bool(deep)
        self.cache_path = self.cache_dir / cache_name(self.root)

    def _load_cache(self) -> dict[str, Session]:
        try:
            with to_long_path(self.cache_path).open("r", encoding="utf-8") as handle:
                payload = json.load(handle)
            if not isinstance(payload, dict):
                return {}
            if payload.get("root") != normalized_compare_key(self.root):
                return {}
            raw_sessions = payload.get("sessions", {})
            if not isinstance(raw_sessions, dict):
                return {}
        except (FileNotFoundError, NotADirectoryError):
            return {}
        except Exception:
            logger.warning("读取扫描缓存失败：%s", self.cache_path, exc_info=True)
            return {}

        sessions: dict[str, Session] = {}
        for relative_path, raw_session in raw_sessions.items():
            if not isinstance(relative_path, str) or not isinstance(raw_session, dict):
                continue
            try:
                sessions[relative_path] = Session.from_dict(raw_session)
            except Exception:
                logger.warning("恢复缓存会话失败：%s", relative_path, exc_info=True)
        return sessions

    def _save_cache(self, sessions: dict[str, Session], errors: list[str]) -> None:
        temporary_path: Path | None = None
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            payload = {
                "version": 1,
                "root": normalized_compare_key(self.root),
                "sessions": {
                    relative_path: session.to_dict()
                    for relative_path, session in sessions.items()
                    if not session.read_failed
                },
            }
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=to_long_path(self.cache_dir),
                prefix=f"{self.cache_path.stem}-",
                suffix=".tmp",
                delete=False,
            ) as handle:
                temporary_path = Path(handle.name)
                json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(to_long_path(temporary_path), to_long_path(self.cache_path))
            temporary_path = None
        except Exception as exc:
            logger.warning("保存扫描缓存失败：%s", self.cache_path, exc_info=True)
            errors.append(f"保存扫描缓存失败：{exc}")
        finally:
            if temporary_path is not None:
                try:
                    temporary_path.unlink(missing_ok=True)
                except OSError:
                    logger.warning(
                        "清理缓存临时文件失败：%s", temporary_path, exc_info=True
                    )

    def _discover_files(
        self, errors: list[str], cancel: CancelCallback | None
    ) -> list[_SessionFile]:
        discovered: list[_SessionFile] = []
        projects = self.root / "projects"
        try:
            projects_entries = os.scandir(to_long_path(projects))
        except (FileNotFoundError, NotADirectoryError):
            return []
        except OSError as exc:
            logger.warning("打开 projects 目录失败：%s", projects, exc_info=True)
            errors.append(f"无法读取 projects 目录：{exc}")
            return []

        with projects_entries:
            for project_entry in projects_entries:
                _check_cancel(cancel)
                try:
                    project_stat = to_long_path(Path(project_entry.path)).stat(
                        follow_symlinks=False
                    )
                    if not stat.S_ISDIR(project_stat.st_mode):
                        continue
                except OSError as exc:
                    logger.warning(
                        "读取项目目录状态失败：%s", project_entry.path, exc_info=True
                    )
                    errors.append(f"无法读取项目目录：{exc}")
                    continue

                project_dir = logical_path(Path(project_entry.path))
                try:
                    session_entries = os.scandir(to_long_path(project_dir))
                except OSError as exc:
                    logger.warning("打开项目目录失败：%s", project_dir, exc_info=True)
                    errors.append(f"无法读取项目目录 {project_dir.name}：{exc}")
                    continue
                with session_entries:
                    for session_entry in session_entries:
                        _check_cancel(cancel)
                        if not session_entry.name.lower().endswith(".jsonl"):
                            continue
                        try:
                            session_stat = to_long_path(Path(session_entry.path)).stat(
                                follow_symlinks=False
                            )
                            if not stat.S_ISREG(session_stat.st_mode):
                                continue
                        except OSError as exc:
                            logger.warning(
                                "读取会话文件状态失败：%s",
                                session_entry.path,
                                exc_info=True,
                            )
                            errors.append(f"无法读取会话文件状态：{exc}")
                            continue
                        session_path = logical_path(Path(session_entry.path))
                        discovered.append(
                            _SessionFile(
                                path=session_path,
                                project_dir=project_dir,
                                relative_path=str(session_path.relative_to(self.root)),
                                mtime=session_stat.st_mtime,
                                file_size=session_stat.st_size,
                            )
                        )
        discovered.sort(key=lambda item: item.relative_path.casefold())
        return discovered

    def _todo_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        todos = self.root / "todos"
        try:
            entries = os.scandir(to_long_path(todos))
        except (FileNotFoundError, NotADirectoryError):
            return counts
        except OSError:
            logger.warning("读取 todos 目录失败：%s", todos, exc_info=True)
            return counts

        with entries:
            for entry in entries:
                if not entry.name.lower().endswith(".json"):
                    continue
                try:
                    if not entry.is_file(follow_symlinks=False):
                        continue
                    match = re.match(
                        r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})",
                        entry.name,
                    )
                    key = match.group(1) if match else Path(entry.name).stem
                    counts[key] = counts.get(key, 0) + 1
                except OSError:
                    logger.warning(
                        "读取待办文件状态失败：%s", entry.path, exc_info=True
                    )
        return counts

    def _auxiliary_size(self, session_file: _SessionFile) -> int:
        total = directory_size(session_file.path.with_suffix(""))
        try:
            history_dir = safe_join(self.root / "file-history", session_file.path.stem)
        except ValueError:
            logger.warning(
                "忽略无效的 file-history 会话目录名：%s",
                session_file.path.name,
                exc_info=True,
            )
            return total
        return total + directory_size(history_dir)

    def _parse_file(
        self,
        session_file: _SessionFile,
        todo_count: int,
    ) -> Session:
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                session = parse_session(
                    session_file.path,
                    session_id=session_file.path.stem,
                    project_dir=session_file.project_dir.name,
                    deep=self.deep,
                    file_size=session_file.file_size,
                    todo_count=todo_count,
                )
                session.mtime = session_file.mtime
                session.size = session_file.file_size + self._auxiliary_size(
                    session_file
                )
                if session.last_active is None:
                    session.last_active = _mtime_datetime(session_file.mtime)
                return session
            except Exception as exc:
                last_error = exc
                logger.warning(
                    "解析会话文件失败（第 %d 次）：%s",
                    attempt + 1,
                    session_file.path,
                    exc_info=True,
                )

        error_text = str(last_error) if last_error is not None else "未知读取错误"
        return Session(
            session_id=session_file.path.stem,
            file_path=str(session_file.path),
            project_dir=session_file.project_dir.name,
            title="(读取失败)",
            size=session_file.file_size,
            file_size=session_file.file_size,
            todo_count=todo_count,
            read_failed=True,
            read_error=error_text,
            mtime=session_file.mtime,
            deep_scanned=self.deep,
            last_active=_mtime_datetime(session_file.mtime),
        )

    def _apply_activity(self, sessions: list[Session]) -> None:
        if not sessions:
            return
        if self.clock_offset is not None:
            reference = time.time() + self.clock_offset
            window = self.active_minutes * 60
        else:
            reference = max(session.mtime for session in sessions)
            window = (self.active_minutes + 2) * 60
        for session in sessions:
            session.active = reference - session.mtime <= window

    def poll_fingerprint(self) -> str:
        projects = self.root / "projects"
        fingerprints: list[str] = []
        try:
            with os.scandir(to_long_path(projects)) as entries:
                for entry in entries:
                    try:
                        entry_stat = entry.stat(follow_symlinks=False)
                        if stat.S_ISDIR(entry_stat.st_mode):
                            mtime_ns = getattr(
                                entry_stat,
                                "st_mtime_ns",
                                int(entry_stat.st_mtime * 1_000_000_000),
                            )
                            fingerprints.append(f"{entry.name}\0{mtime_ns}")
                    except OSError:
                        logger.warning(
                            "读取项目目录轮询状态失败：%s", entry.path, exc_info=True
                        )
        except (FileNotFoundError, NotADirectoryError):
            return ""
        except OSError:
            logger.warning("轮询 projects 目录失败：%s", projects, exc_info=True)
            return ""
        digest = hashlib.sha256()
        for fingerprint in sorted(fingerprints):
            digest.update(fingerprint.encode("utf-8", errors="surrogatepass"))
            digest.update(b"\0")
        return digest.hexdigest()

    def scan(
        self,
        progress: ProgressCallback | None = None,
        cancel: CancelCallback | None = None,
    ) -> ScanResult:
        _check_cancel(cancel)
        errors: list[str] = []
        cached = self._load_cache()
        files = self._discover_files(errors, cancel)
        todo_counts = self._todo_counts()
        total = len(files)
        sessions: list[Session] = []
        cache_sessions: dict[str, Session] = {}
        _report_progress(progress, 0, total)

        for scanned, session_file in enumerate(files, 1):
            _check_cancel(cancel)
            cached_session = cached.get(session_file.relative_path)
            can_reuse = (
                cached_session is not None
                and not cached_session.read_failed
                and cached_session.mtime == session_file.mtime
                and cached_session.file_size == session_file.file_size
                and (not self.deep or cached_session.deep_scanned)
            )
            if can_reuse and cached_session is not None:
                session = cached_session
                session.file_path = str(session_file.path)
                session.project_dir = session_file.project_dir.name
                session.todo_count = todo_counts.get(session_file.path.stem, 0)
                if session.last_active is None:
                    session.last_active = _mtime_datetime(session_file.mtime)
            else:
                session = self._parse_file(
                    session_file,
                    todo_counts.get(session_file.path.stem, 0),
                )
                if session.read_failed:
                    errors.append(f"{session_file.relative_path}：{session.read_error}")
            sessions.append(session)
            if not session.read_failed:
                cache_sessions[session_file.relative_path] = session
            _report_progress(progress, scanned, total)

        _check_cancel(cancel)
        self._apply_activity(sessions)
        sessions.sort(
            key=lambda item: (item.mtime, item.session_id.casefold()), reverse=True
        )

        projects_by_cwd: dict[str, Project] = {}
        for session in sessions:
            project_key = session.cwd or session.project_dir
            project = projects_by_cwd.get(project_key)
            if project is None:
                project = Project(
                    cwd=project_key,
                    display_name=cwd_display_name(
                        session.cwd, fallback=session.project_dir or "(未知目录)"
                    ),
                )
                projects_by_cwd[project_key] = project
            project.session_count += 1
            project.total_size += session.size
        projects = sorted(
            projects_by_cwd.values(),
            key=lambda item: (item.display_name.casefold(), item.cwd.casefold()),
        )

        trash_size = directory_size(self.root / ".cc-keeper-trash")
        _check_cancel(cancel)
        self._save_cache(cache_sessions, errors)
        return ScanResult(
            sessions=sessions,
            projects=projects,
            errors=errors,
            trash_size=trash_size,
        )


def find_fulltext_matches(
    sessions: list[Session],
    query: str,
    progress: ProgressCallback | None = None,
    cancel: CancelCallback | None = None,
) -> set[str]:
    total = len(sessions)
    matches: set[str] = set()
    _report_progress(progress, 0, total)
    if not query:
        return matches

    for scanned, session in enumerate(sessions, 1):
        _check_cancel(cancel)
        if not session.read_failed:
            try:
                if search_text(session.file_path, query):
                    matches.add(session.session_id)
            except Exception:
                logger.warning("全文搜索会话失败：%s", session.file_path, exc_info=True)
        _report_progress(progress, scanned, total)
    _check_cancel(cancel)
    return matches

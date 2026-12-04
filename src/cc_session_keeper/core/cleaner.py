from __future__ import annotations

import logging
import os
import re
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta
from pathlib import Path

from .models import CleanupItem, CleanupPlan, Session, TrashEntry
from .paths import directory_size, ensure_within, logical_path, safe_join, to_long_path
from .trash import TrashError, TrashManager

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[int, int], None]
CancelCallback = Callable[[], bool]


class CleanupCancelled(Exception):
    def __init__(self, entries: list[TrashEntry] | None = None) -> None:
        super().__init__("清理已取消")
        self.entries = list(entries or [])


def _lexists(path: Path) -> bool:
    return os.path.lexists(to_long_path(path))


def _lstat(path: Path) -> os.stat_result:
    return os.lstat(to_long_path(path))


def _scandir(path: Path) -> os.ScandirIterator[str]:
    return os.scandir(to_long_path(path))


class CleanupPlanner:
    def __init__(self, root: str | os.PathLike[str]) -> None:
        self.root = logical_path(to_long_path(Path(root).expanduser()).resolve())
        self.trash = TrashManager(self.root)

    def build(
        self,
        sessions: Iterable[Session],
        older_days: int | None = None,
        keep_recent: int | None = None,
        delete_empty: bool = False,
        min_kb: float = 0,
        project_cwds: Iterable[str] | None = None,
        include_orphans: bool = False,
        now: datetime | None = None,
    ) -> CleanupPlan:
        if older_days is not None and older_days < 0:
            raise ValueError("older_days 不能为负数")
        if keep_recent is not None and keep_recent < 0:
            raise ValueError("keep_recent 不能为负数")
        if min_kb < 0:
            raise ValueError("min_kb 不能为负数")

        unique_sessions: dict[str, Session] = {}
        for session in sessions:
            unique_sessions.setdefault(session.session_id, session)
        session_list = list(unique_sessions.values())
        selected: dict[str, tuple[Session, list[str]]] = {}

        def select(session: Session, reason: str) -> None:
            if session.active or session.read_failed:
                return
            if session.session_id not in selected:
                selected[session.session_id] = (session, [])
            reasons = selected[session.session_id][1]
            if reason not in reasons:
                reasons.append(reason)

        if older_days is not None:
            current = now or datetime.now().astimezone()
            cutoff = (current - timedelta(days=older_days)).timestamp()
            for session in session_list:
                if (
                    session.last_active is not None
                    and session.last_active.timestamp() < cutoff
                ):
                    select(session, f"最后活动早于 {older_days} 天前")

        if keep_recent is not None:
            grouped: dict[str, list[Session]] = {}
            for session in session_list:
                grouped.setdefault(session.cwd or session.project_dir, []).append(
                    session
                )
            for group in grouped.values():
                group.sort(key=self._recency, reverse=True)
                for session in group[keep_recent:]:
                    select(session, f"每个项目仅保留最近 {keep_recent} 个会话")

        if delete_empty:
            for session in session_list:
                if session.user_messages == 0:
                    select(session, "无用户消息")

        if min_kb > 0:
            threshold = min_kb * 1024
            for session in session_list:
                if self._session_size(session) < threshold:
                    select(session, f"小于 {min_kb:g} KB")

        selected_cwds = set(project_cwds or [])
        if selected_cwds:
            for session in session_list:
                if (session.cwd or session.project_dir) in selected_cwds:
                    select(session, "所属项目已选择清空")

        items: list[CleanupItem] = []
        item_by_id: dict[str, CleanupItem] = {}
        for session_id, (session, reasons) in selected.items():
            paths = self.trash.collect_session_paths(session)
            item = CleanupItem(
                key=session_id,
                session_id=session_id,
                title=session.title,
                cwd=session.cwd,
                reason="；".join(reasons),
                size=self._paths_size(paths),
                paths=paths,
            )
            items.append(item)
            item_by_id[session_id] = item

        if include_orphans:
            for orphan_id in sorted(self._orphan_session_ids(session_list)):
                synthetic = Session(
                    session_id=orphan_id,
                    file_path="",
                    project_dir="",
                    title="无对应会话的残留",
                )
                paths = [
                    path
                    for path in self.trash.collect_session_paths(synthetic)
                    if path.startswith("todos/") or path.startswith("file-history/")
                ]
                if not paths:
                    continue
                existing = item_by_id.get(orphan_id)
                if existing is not None:
                    existing.paths.extend(
                        path for path in paths if path not in existing.paths
                    )
                    reasons = [part for part in existing.reason.split("；") if part]
                    if "无对应会话的残留" not in reasons:
                        reasons.append("无对应会话的残留")
                    existing.reason = "；".join(reasons)
                    existing.size = self._paths_size(existing.paths)
                    continue
                item = CleanupItem(
                    key=orphan_id,
                    session_id=orphan_id,
                    title="无对应会话的残留",
                    cwd="",
                    reason="无对应会话的残留",
                    size=self._paths_size(paths),
                    paths=paths,
                )
                items.append(item)
                item_by_id[orphan_id] = item

        return CleanupPlan(items=items)

    def _recency(self, session: Session) -> float:
        if session.last_active is not None:
            return session.last_active.timestamp()
        if session.created_at is not None:
            return session.created_at.timestamp()
        return session.mtime

    def _session_size(self, session: Session) -> int:
        try:
            paths = self.trash.collect_session_paths(session)
            if paths:
                return self._paths_size(paths)
            return session.size or session.file_size
        except (OSError, TrashError):
            logger.warning(
                "读取会话大小失败，回退到扫描大小：%s",
                session.session_id,
                exc_info=True,
            )
            return session.size or session.file_size

    def _paths_size(self, paths: Iterable[str]) -> int:
        total = 0
        for relative in paths:
            path = safe_join(self.root, relative)
            ensure_within(self.root, path)
            if not _lexists(path):
                continue
            path_stat = _lstat(path)
            if to_long_path(path).is_dir() and not to_long_path(path).is_symlink():
                total += directory_size(path)
            else:
                total += path_stat.st_size
        return total

    def _project_session_ids(self) -> set[str]:
        projects = safe_join(self.root, "projects")
        ensure_within(self.root, projects)
        known: set[str] = set()
        if (
            not _lexists(projects)
            or to_long_path(projects).is_symlink()
            or not to_long_path(projects).is_dir()
        ):
            return known

        with _scandir(projects) as children:
            project_entries = list(children)
        for project in project_entries:
            if project.is_symlink() or not project.is_dir(follow_symlinks=False):
                continue
            with _scandir(project.path) as children:
                session_entries = list(children)
            for child in session_entries:
                if (
                    not child.is_symlink()
                    and child.is_file(follow_symlinks=False)
                    and child.name.endswith(".jsonl")
                ):
                    known.add(child.name[: -len(".jsonl")])
        return known

    def _orphan_session_ids(self, sessions: list[Session]) -> set[str]:
        known = self._project_session_ids()
        orphans: set[str] = set()
        todos = safe_join(self.root, "todos")
        ensure_within(self.root, todos)
        if (
            _lexists(todos)
            and not to_long_path(todos).is_symlink()
            and to_long_path(todos).is_dir()
        ):
            with _scandir(todos) as children:
                entries = list(children)
            for child in entries:
                if child.is_symlink() or not child.is_file(follow_symlinks=False):
                    continue
                if not child.name.endswith(".json"):
                    continue
                stem = child.name[: -len(".json")]
                if any(
                    stem == session_id or stem.startswith(f"{session_id}-")
                    for session_id in known
                ):
                    continue
                orphans.add(self._orphan_id_from_todo(stem))

        history = safe_join(self.root, "file-history")
        ensure_within(self.root, history)
        if (
            _lexists(history)
            and not to_long_path(history).is_symlink()
            and to_long_path(history).is_dir()
        ):
            with _scandir(history) as children:
                entries = list(children)
            for child in entries:
                if child.is_symlink():
                    continue
                if child.name not in known:
                    orphans.add(child.name)

        return orphans

    @staticmethod
    def _orphan_id_from_todo(stem: str) -> str:
        uuid_match = re.match(
            r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
            r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}",
            stem,
        )
        if uuid_match:
            return uuid_match.group(0)
        return stem.split("-agent-", 1)[0]


def execute_plan(
    plan: CleanupPlan,
    trash: TrashManager,
    progress: ProgressCallback | None = None,
    cancel: CancelCallback | None = None,
) -> list[TrashEntry]:
    completed: list[TrashEntry] = []
    failures: list[str] = []
    total = len(plan.items)
    for index, item in enumerate(plan.items, start=1):
        if cancel is not None and cancel():
            raise CleanupCancelled(completed)
        try:
            entry = trash.move_paths(item.paths, item.session_id, item.title, item.cwd)
            completed.append(entry)
        except (OSError, TrashError) as exc:
            failures.append(f"{item.session_id}: {exc}")
            logger.error(
                "清理项目失败，继续处理其余项目：%s (%s)",
                item.session_id,
                exc,
                exc_info=True,
            )
        if progress is not None:
            progress(index, total)
    if failures:
        raise TrashError(
            f"{len(failures)} 项清理失败，{len(completed)} 项已移入回收站："
            + "；".join(failures)
        )
    return completed

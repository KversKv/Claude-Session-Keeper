from __future__ import annotations

import json
import logging
import os
import re
import shutil
import stat
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta
from pathlib import Path

from .models import Session, TrashEntry, datetime_from_text
from .paths import directory_size, ensure_within, logical_path, safe_join, to_long_path

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[int, int], None]
CancelCallback = Callable[[], bool]


class TrashError(Exception):
    """回收站操作失败，且无法保证按正常流程完成。"""


def _lexists(path: Path) -> bool:
    return os.path.lexists(to_long_path(path))


def _lstat(path: Path) -> os.stat_result:
    return os.lstat(to_long_path(path))


def _scandir(path: Path) -> os.ScandirIterator[str]:
    return os.scandir(to_long_path(path))


class TrashManager:
    TRASH_DIRECTORY = ".cc-keeper-trash"

    def __init__(self, root: str | os.PathLike[str]) -> None:
        self.root = logical_path(to_long_path(Path(root).expanduser()).resolve())
        self.trash_root = self.root / self.TRASH_DIRECTORY

    def collect_session_paths(self, session: Session) -> list[str]:
        candidates = [
            Path("projects") / session.project_dir / f"{session.session_id}.jsonl",
            Path("projects") / session.project_dir / session.session_id,
        ]
        paths: list[str] = []
        seen: set[str] = set()
        for relative in candidates:
            source = self._source_path(relative.as_posix())
            if _lexists(source):
                normalized = source.relative_to(self.root).as_posix()
                if normalized not in seen:
                    paths.append(normalized)
                    seen.add(normalized)

        todo_directory = self._source_path("todos")
        if _lexists(todo_directory):
            if (
                not to_long_path(todo_directory).is_dir()
                or to_long_path(todo_directory).is_symlink()
            ):
                raise TrashError(f"todos 不是可安全读取的目录：{todo_directory}")
            import glob

            pattern = f"{glob.escape(session.session_id)}*.json"
            for source in sorted(
                to_long_path(todo_directory).glob(pattern), key=lambda item: item.name
            ):
                source = logical_path(source)
                self._validate_source(source)
                if _lexists(source):
                    normalized = source.relative_to(self.root).as_posix()
                    if normalized not in seen:
                        paths.append(normalized)
                        seen.add(normalized)

        history_path = self._source_path(f"file-history/{session.session_id}")
        if _lexists(history_path):
            normalized = history_path.relative_to(self.root).as_posix()
            if normalized not in seen:
                paths.append(normalized)
        return paths

    def move_to_trash(self, session: Session) -> TrashEntry:
        return self.move_paths(
            self.collect_session_paths(session),
            session.session_id,
            session.title,
            session.cwd,
        )

    def delete_sessions(
        self,
        sessions: Iterable[Session],
        progress: ProgressCallback | None = None,
        cancel: CancelCallback | None = None,
    ) -> list[TrashEntry]:
        session_list = list(sessions)
        entries: list[TrashEntry] = []
        total = len(session_list)
        for index, session in enumerate(session_list, start=1):
            if cancel is not None and cancel():
                break
            entries.append(self.move_to_trash(session))
            if progress is not None:
                progress(index, total)
        return entries

    def move_paths(
        self,
        relative_paths: Iterable[str],
        session_id: str,
        title: str,
        cwd: str,
    ) -> TrashEntry:
        sources: list[tuple[Path, str]] = []
        seen: set[str] = set()
        for relative in relative_paths:
            source = self._source_path(relative)
            original = source.relative_to(self.root).as_posix()
            if original in seen:
                continue
            if not _lexists(source):
                raise TrashError(f"待移动路径不存在：{source}")
            seen.add(original)
            sources.append((source, original))

        for index, (source, _) in enumerate(sources):
            for other, _ in sources[index + 1 :]:
                if source in other.parents or other in source.parents:
                    raise TrashError("同一条目的待移动路径不能互相包含")

        self._ensure_trash()
        deleted_at = datetime.now().astimezone()
        entry_path = self._new_entry_path(session_id)
        operations: list[tuple[Path, Path]] = []
        files: list[dict[str, str]] = []
        manifest_path = entry_path / "manifest.json"
        try:
            for source, original in sources:
                stored = self._join_checked(entry_path, original)
                self._validate_within(entry_path, stored)
                to_long_path(stored.parent).mkdir(parents=True, exist_ok=True)
                operations.append((source, stored))
                self._transfer(source, stored)
                files.append({"original": original, "stored": original})

            manifest = {
                "session_id": session_id,
                "title": title,
                "cwd": cwd,
                "deleted_at": deleted_at.isoformat(),
                "files": files,
            }
            with to_long_path(manifest_path).open(
                "x", encoding="utf-8", newline="\n"
            ) as handle:
                json.dump(manifest, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
        except Exception as exc:
            rollback_errors = self._rollback_operations(operations)
            if not rollback_errors:
                try:
                    self._remove_path(entry_path)
                except OSError as cleanup_error:
                    rollback_errors.append(str(cleanup_error))
                    logger.error(
                        "清理失败的回收站条目时出错：%s", entry_path, exc_info=True
                    )
            logger.error("移动会话到回收站失败：%s", session_id, exc_info=True)
            detail = (
                f"；回滚异常：{'; '.join(rollback_errors)}" if rollback_errors else ""
            )
            raise TrashError(f"移动会话到回收站失败：{session_id}{detail}") from exc

        return TrashEntry(
            path=str(entry_path),
            session_id=session_id,
            title=title,
            cwd=cwd,
            deleted_at=deleted_at,
            size=directory_size(entry_path),
            manifest_path=str(manifest_path),
        )

    def list_entries(self) -> list[TrashEntry]:
        if not _lexists(self.trash_root):
            return []
        self._ensure_trash()
        entries: list[TrashEntry] = []
        with _scandir(self.trash_root) as children:
            for child in children:
                path = logical_path(Path(child.path))
                if child.is_symlink() or not child.is_dir(follow_symlinks=False):
                    continue
                manifest_path = path / "manifest.json"
                try:
                    with to_long_path(manifest_path).open(
                        "r", encoding="utf-8"
                    ) as handle:
                        data = json.load(handle)
                    deleted_at = datetime_from_text(data.get("deleted_at"))
                    entries.append(
                        TrashEntry(
                            path=str(path),
                            session_id=str(data.get("session_id", "")),
                            title=str(data.get("title", "")),
                            cwd=str(data.get("cwd", "")),
                            deleted_at=deleted_at,
                            size=directory_size(path),
                            manifest_path=str(manifest_path),
                        )
                    )
                except (OSError, ValueError, TypeError, json.JSONDecodeError):
                    logger.warning("跳过无法读取的回收站条目：%s", path, exc_info=True)
        entries.sort(
            key=lambda item: item.deleted_at.timestamp() if item.deleted_at else 0.0,
            reverse=True,
        )
        return entries

    def restore(
        self,
        entry_or_path: TrashEntry | str | os.PathLike[str],
        overwrite: bool = False,
    ) -> None:
        entry_path = self._entry_path(entry_or_path)
        manifest_path = entry_path / "manifest.json"
        try:
            with to_long_path(manifest_path).open("r", encoding="utf-8") as handle:
                manifest = json.load(handle)
            raw_files = manifest.get("files")
            if not isinstance(raw_files, list):
                raise TrashError("回收站清单缺少 files 列表")
        except TrashError:
            raise
        except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
            logger.error("读取回收站清单失败：%s", manifest_path, exc_info=True)
            raise TrashError(f"读取回收站清单失败：{manifest_path}") from exc

        restored_files: list[tuple[Path, Path]] = []
        seen_destinations: set[str] = set()
        try:
            for item in raw_files:
                if not isinstance(item, dict):
                    raise TrashError("回收站清单包含无效文件记录")
                original = item.get("original")
                stored_name = item.get("stored")
                if not isinstance(original, str) or not isinstance(stored_name, str):
                    raise TrashError("回收站清单的文件路径无效")
                stored = self._join_checked(entry_path, stored_name)
                destination = self._source_path(original)
                self._validate_within(entry_path, stored)
                if stored == manifest_path or stored == entry_path:
                    raise TrashError("回收站清单试图移动清单或条目根目录")
                normalized_destination = os.path.normcase(str(destination))
                if normalized_destination in seen_destinations:
                    raise TrashError(f"回收站清单包含重复目标：{destination}")
                seen_destinations.add(normalized_destination)
                if not _lexists(stored):
                    raise TrashError(f"回收站文件缺失：{stored}")
                restored_files.append((stored, destination))
        except (ValueError, OSError) as exc:
            logger.error("校验回收站清单失败：%s", manifest_path, exc_info=True)
            raise TrashError(f"校验回收站清单失败：{manifest_path}") from exc

        if not overwrite:
            for _, destination in restored_files:
                if _lexists(destination):
                    raise FileExistsError(f"恢复目标已存在：{destination}")

        backup_root = (
            entry_path
            / f".restore-backup-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}"
        )
        moved: list[tuple[Path, Path]] = []
        backups: list[tuple[Path, Path]] = []
        try:
            for stored, destination in restored_files:
                to_long_path(destination.parent).mkdir(parents=True, exist_ok=True)
                if _lexists(destination):
                    if not overwrite:
                        raise FileExistsError(f"恢复目标已存在：{destination}")
                    backup = backup_root / str(len(backups))
                    self._validate_within(entry_path, backup)
                    to_long_path(backup.parent).mkdir(parents=True, exist_ok=True)
                    self._transfer(destination, backup)
                    backups.append((destination, backup))
                self._transfer(stored, destination)
                moved.append((stored, destination))
        except Exception as exc:
            rollback_errors = self._rollback_restore(moved, backups)
            logger.error("恢复回收站条目失败：%s", entry_path, exc_info=True)
            detail = (
                f"；回滚异常：{'; '.join(rollback_errors)}" if rollback_errors else ""
            )
            if isinstance(exc, FileExistsError) and not rollback_errors:
                raise
            raise TrashError(f"恢复回收站条目失败：{entry_path}{detail}") from exc

        try:
            if _lexists(backup_root):
                self._remove_path(backup_root)
            self._remove_path(entry_path)
        except OSError:
            logger.warning(
                "会话已恢复，但清理回收站条目失败：%s", entry_path, exc_info=True
            )

    def permanent_delete(
        self, entry_or_path: TrashEntry | str | os.PathLike[str]
    ) -> None:
        entry_path = self._entry_path(entry_or_path)
        if not _lexists(entry_path):
            return
        try:
            self._remove_path(entry_path)
        except OSError as exc:
            logger.error("永久删除回收站条目失败：%s", entry_path, exc_info=True)
            raise TrashError(f"永久删除回收站条目失败：{entry_path}") from exc

    def empty(self) -> None:
        if not _lexists(self.trash_root):
            return
        self._ensure_trash()
        try:
            with _scandir(self.trash_root) as children:
                paths = [logical_path(Path(child.path)) for child in children]
            for path in paths:
                self._validate_within(self.trash_root, path)
                self._remove_path(path)
        except OSError as exc:
            logger.error("清空回收站失败：%s", self.trash_root, exc_info=True)
            raise TrashError("清空回收站失败") from exc

    def auto_clean(self, days: int) -> int:
        if days < 0:
            raise ValueError("保留天数不能为负数")
        cutoff = datetime.now().astimezone() - timedelta(days=days)
        removed = 0
        for entry in self.list_entries():
            if (
                entry.deleted_at is not None
                and entry.deleted_at.timestamp() <= cutoff.timestamp()
            ):
                self.permanent_delete(entry)
                removed += 1
        return removed

    def total_size(self) -> int:
        return sum(entry.size for entry in self.list_entries())

    def _ensure_trash(self) -> None:
        try:
            to_long_path(self.root).mkdir(parents=True, exist_ok=True)
            to_long_path(self.trash_root).mkdir(parents=False, exist_ok=True)
            self._validate_within(self.root, self.trash_root)
        except OSError as exc:
            logger.error("创建回收站失败：%s", self.trash_root, exc_info=True)
            raise TrashError(f"创建回收站失败：{self.trash_root}") from exc

    def _validate_within(self, root: Path, candidate: Path) -> Path:
        try:
            resolved = Path(ensure_within(root, candidate))
        except (OSError, ValueError) as exc:
            raise TrashError(f"路径越界或无法解析：{candidate}") from exc
        try:
            resolved.relative_to(logical_path(to_long_path(root).resolve()))
        except ValueError as exc:
            raise TrashError(f"路径越界：{candidate}") from exc
        return candidate

    def _validate_source(self, source: Path) -> None:
        self._validate_within(self.root, source)
        if source == self.root:
            raise TrashError("不能移动数据目录本身")
        if source == self.trash_root or self.trash_root in source.parents:
            raise TrashError("不能把回收站自身作为待移动内容")
        resolved = logical_path(to_long_path(source).resolve())
        if resolved == self.trash_root or self.trash_root in resolved.parents:
            raise TrashError("待移动内容不能指向回收站")

    def _join_checked(self, root: Path, relative: str | os.PathLike[str]) -> Path:
        safe_join(root, relative)
        return Path(os.path.normpath(str(root / Path(relative))))

    def _source_path(self, relative: str | os.PathLike[str]) -> Path:
        path = Path(relative)
        if path.is_absolute():
            raise TrashError(f"必须使用相对数据目录的路径：{relative}")
        try:
            source = self._join_checked(self.root, path.as_posix())
        except (OSError, ValueError) as exc:
            raise TrashError(f"无效的数据目录相对路径：{relative}") from exc
        self._validate_source(source)
        return source

    def _new_entry_path(self, session_id: str) -> Path:
        safe_id = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", session_id).strip(" .")
        safe_id = (safe_id or "session")[:100]
        stem = f"{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}-{safe_id}"
        index = 0
        while True:
            suffix = f"-{index}" if index else ""
            candidate = self.trash_root / f"{stem}{suffix}"
            self._validate_within(self.trash_root, candidate)
            try:
                to_long_path(candidate).mkdir(parents=False, exist_ok=False)
                return candidate
            except FileExistsError:
                index += 1
            except OSError as exc:
                logger.error("创建回收站条目失败：%s", candidate, exc_info=True)
                raise TrashError(f"创建回收站条目失败：{candidate}") from exc

    def _entry_path(self, entry_or_path: TrashEntry | str | os.PathLike[str]) -> Path:
        value = (
            entry_or_path.path
            if isinstance(entry_or_path, TrashEntry)
            else entry_or_path
        )
        path = Path(value)
        if not path.is_absolute():
            if path.parts and path.parts[0] == self.TRASH_DIRECTORY:
                path = self.root / path
            else:
                path = self.trash_root / path
        path = Path(os.path.abspath(path))
        if path.parent != self.trash_root or path == self.trash_root:
            raise TrashError(f"回收站条目必须是回收站的直接子目录：{path}")
        self._validate_within(self.trash_root, path)
        if to_long_path(path).is_symlink():
            raise TrashError(f"回收站条目不能是符号链接：{path}")
        return path

    def _transfer(self, source: Path, destination: Path) -> None:
        try:
            os.rename(to_long_path(source), to_long_path(destination))
            return
        except OSError:
            logger.debug(
                "直接移动失败，改用复制校验：%s -> %s",
                source,
                destination,
                exc_info=True,
            )

        try:
            self._copy_path(source, destination)
            if self._tree_stats(source) != self._tree_stats(destination):
                raise TrashError(f"复制校验失败：{source}")
        except Exception:
            try:
                if _lexists(destination):
                    self._remove_path(destination)
            except OSError:
                logger.error("清理未通过校验的副本失败：%s", destination, exc_info=True)
            raise

        try:
            self._remove_path(source)
        except OSError as exc:
            try:
                self._merge_missing(destination, source)
                if self._tree_stats(source) != self._tree_stats(destination):
                    raise TrashError(f"删除源失败后的恢复校验不一致：{source}")
                self._remove_path(destination)
            except (OSError, TrashError) as recovery_error:
                logger.error("删除源失败且回滚副本失败：%s", source, exc_info=True)
                raise TrashError(
                    f"源删除失败；安全副本保留在：{destination}"
                ) from recovery_error
            raise TrashError(f"删除源路径失败，已恢复原数据：{source}") from exc

    def _copy_path(self, source: Path, destination: Path) -> None:
        source_stat = _lstat(source)
        mode = source_stat.st_mode
        if stat.S_ISLNK(mode):
            to_long_path(destination.parent).mkdir(parents=True, exist_ok=True)
            os.symlink(
                os.readlink(to_long_path(source)),
                to_long_path(destination),
                target_is_directory=to_long_path(source).is_dir(),
            )
            return
        if stat.S_ISDIR(mode):
            to_long_path(destination).mkdir(parents=False, exist_ok=False)
            with _scandir(source) as children:
                child_paths = [logical_path(Path(child.path)) for child in children]
            for child in child_paths:
                self._copy_path(child, destination / child.name)
            shutil.copystat(
                to_long_path(source), to_long_path(destination), follow_symlinks=False
            )
            return
        if stat.S_ISREG(mode):
            to_long_path(destination.parent).mkdir(parents=True, exist_ok=True)
            shutil.copyfile(
                to_long_path(source), to_long_path(destination), follow_symlinks=False
            )
            shutil.copystat(
                to_long_path(source), to_long_path(destination), follow_symlinks=False
            )
            return
        raise TrashError(f"不支持移动特殊文件：{source}")

    def _tree_stats(self, path: Path) -> tuple[int, int]:
        path_stat = _lstat(path)
        if stat.S_ISDIR(path_stat.st_mode) and not stat.S_ISLNK(path_stat.st_mode):
            count = 0
            size = 0
            with _scandir(path) as children:
                child_paths = [logical_path(Path(child.path)) for child in children]
            for child in child_paths:
                child_count, child_size = self._tree_stats(child)
                count += child_count
                size += child_size
            return count, size
        return 1, path_stat.st_size

    def _merge_missing(self, source: Path, destination: Path) -> None:
        source_stat = _lstat(source)
        if not _lexists(destination):
            self._copy_path(source, destination)
            return
        destination_stat = _lstat(destination)
        if stat.S_ISDIR(source_stat.st_mode) and not stat.S_ISLNK(source_stat.st_mode):
            if not stat.S_ISDIR(destination_stat.st_mode) or stat.S_ISLNK(
                destination_stat.st_mode
            ):
                raise TrashError(f"回滚目标类型冲突：{destination}")
            with _scandir(source) as children:
                child_paths = [logical_path(Path(child.path)) for child in children]
            for child in child_paths:
                self._merge_missing(child, destination / child.name)

    def _remove_path(self, path: Path) -> None:
        path_stat = _lstat(path)
        if stat.S_ISDIR(path_stat.st_mode) and not stat.S_ISLNK(path_stat.st_mode):
            with _scandir(path) as children:
                child_paths = [logical_path(Path(child.path)) for child in children]
            for child in child_paths:
                self._remove_path(child)
            os.rmdir(to_long_path(path))
        else:
            os.unlink(to_long_path(path))

    def _rollback_operations(self, operations: list[tuple[Path, Path]]) -> list[str]:
        errors: list[str] = []
        for source, stored in reversed(operations):
            try:
                if not _lexists(stored):
                    if not _lexists(source):
                        errors.append(f"原路径与回收站副本均缺失：{source}")
                    continue
                if _lexists(source):
                    self._merge_missing(stored, source)
                    if self._tree_stats(source) != self._tree_stats(stored):
                        errors.append(f"原路径与回收站副本不一致，保留双方：{source}")
                        continue
                    self._remove_path(stored)
                    continue
                to_long_path(source.parent).mkdir(parents=True, exist_ok=True)
                self._transfer(stored, source)
            except (OSError, TrashError) as exc:
                errors.append(str(exc))
                logger.error("回滚移动失败：%s -> %s", stored, source, exc_info=True)
        return errors

    def _rollback_restore(
        self,
        moved: list[tuple[Path, Path]],
        backups: list[tuple[Path, Path]],
    ) -> list[str]:
        errors: list[str] = []
        for stored, destination in reversed(moved):
            try:
                if _lexists(destination) and not _lexists(stored):
                    to_long_path(stored.parent).mkdir(parents=True, exist_ok=True)
                    self._transfer(destination, stored)
                elif _lexists(destination):
                    errors.append(f"回滚时源路径已存在：{stored}")
            except (OSError, TrashError) as exc:
                errors.append(str(exc))
                logger.error("回滚恢复文件失败：%s", destination, exc_info=True)
        for destination, backup in reversed(backups):
            try:
                if _lexists(backup) and not _lexists(destination):
                    to_long_path(destination.parent).mkdir(parents=True, exist_ok=True)
                    self._transfer(backup, destination)
                elif _lexists(backup):
                    errors.append(f"回滚时覆盖目标仍存在：{destination}")
            except (OSError, TrashError) as exc:
                errors.append(str(exc))
                logger.error("回滚被覆盖文件失败：%s", destination, exc_info=True)
        return errors

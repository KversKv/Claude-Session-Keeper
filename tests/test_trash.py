from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from pathlib import Path

import pytest

import cc_session_keeper.core.trash as trash_module
from cc_session_keeper.core.models import Session
from cc_session_keeper.core.trash import TrashError, TrashManager


def _session(path: Path) -> Session:
    return Session(
        session_id=path.stem,
        file_path=str(path),
        project_dir=path.parent.name,
        cwd="/home/demo/work/alpha",
        title="测试会话",
        size=path.stat().st_size,
    )


def test_delete_related_files_and_restore(tmp_path: Path, session_file_factory) -> None:
    path = session_file_factory(tmp_path)
    session = _session(path)
    related_dir = path.with_suffix("")
    related_dir.mkdir()
    (related_dir / "agent.jsonl").write_text("agent", encoding="utf-8")
    todo_dir = tmp_path / "todos"
    todo_dir.mkdir()
    todo = todo_dir / f"{session.session_id}-agent.json"
    todo.write_text("[]", encoding="utf-8")
    history = tmp_path / "file-history" / session.session_id
    history.mkdir(parents=True)
    (history / "snapshot.txt").write_text("snapshot", encoding="utf-8")

    manager = TrashManager(tmp_path)
    entry = manager.move_to_trash(session)
    assert not os.path.lexists(path)
    assert not related_dir.exists()
    assert not todo.exists()
    assert not history.exists()
    assert Path(entry.manifest_path).is_file()
    manifest = json.loads(Path(entry.manifest_path).read_text(encoding="utf-8"))
    assert len(manifest["files"]) == 4
    assert all(not Path(item["original"]).is_absolute() for item in manifest["files"])

    listed = manager.list_entries()
    assert len(listed) == 1
    manager.restore(listed[0])
    assert path.read_text(encoding="utf-8").startswith('{"type"')
    assert (related_dir / "agent.jsonl").read_text(encoding="utf-8") == "agent"
    assert todo.exists()
    assert (history / "snapshot.txt").read_text(encoding="utf-8") == "snapshot"
    assert manager.list_entries() == []


def test_rename_failure_falls_back_to_verified_copy(
    tmp_path: Path, session_file_factory, monkeypatch
) -> None:
    path = session_file_factory(tmp_path)
    original_bytes = path.read_bytes()

    def no_rename(_source, _destination):
        raise OSError("模拟网络文件系统不支持 rename")

    monkeypatch.setattr(trash_module.os, "rename", no_rename)
    manager = TrashManager(tmp_path)
    entry = manager.move_to_trash(_session(path))
    assert not path.exists()
    stored = Path(entry.path) / "projects" / path.parent.name / path.name
    assert stored.read_bytes() == original_bytes
    monkeypatch.undo()
    manager.restore(entry)
    assert path.read_bytes() == original_bytes


def test_failure_rolls_back_previously_moved_paths(
    tmp_path: Path, session_file_factory, monkeypatch
) -> None:
    first = session_file_factory(tmp_path)
    second = session_file_factory(tmp_path)
    manager = TrashManager(tmp_path)
    original_transfer = manager._transfer

    def fail_second(source: Path, destination: Path) -> None:
        if source == second:
            raise OSError("模拟第二个文件移动失败")
        original_transfer(source, destination)

    monkeypatch.setattr(manager, "_transfer", fail_second)
    with pytest.raises(TrashError):
        manager.move_paths(
            [
                first.relative_to(tmp_path).as_posix(),
                second.relative_to(tmp_path).as_posix(),
            ],
            "batch",
            "批量测试",
            "",
        )
    assert first.exists()
    assert second.exists()
    assert manager.list_entries() == []


def test_restore_conflict_requires_explicit_overwrite(
    tmp_path: Path, session_file_factory
) -> None:
    path = session_file_factory(tmp_path)
    expected = path.read_bytes()
    manager = TrashManager(tmp_path)
    entry = manager.move_to_trash(_session(path))
    path.write_text("new conflicting data", encoding="utf-8")
    with pytest.raises(FileExistsError):
        manager.restore(entry)
    assert path.read_text(encoding="utf-8") == "new conflicting data"
    manager.restore(entry, overwrite=True)
    assert path.read_bytes() == expected


def test_traversal_and_trash_self_move_are_rejected(
    tmp_path: Path, session_file_factory
) -> None:
    path = session_file_factory(tmp_path)
    manager = TrashManager(tmp_path)
    with pytest.raises(TrashError):
        manager.move_paths(["../outside"], "bad", "bad", "")
    with pytest.raises(TrashError):
        manager.move_paths([".cc-keeper-trash"], "bad", "bad", "")
    assert path.exists()


def test_permanent_delete_and_auto_clean(tmp_path: Path, session_file_factory) -> None:
    path = session_file_factory(tmp_path)
    manager = TrashManager(tmp_path)
    entry = manager.move_to_trash(_session(path))
    manifest_path = Path(entry.manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["deleted_at"] = (
        datetime.now().astimezone() - timedelta(days=40)
    ).isoformat()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    assert manager.auto_clean(30) == 1
    assert not Path(entry.path).exists()

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from cc_session_keeper.core.cleaner import (
    CleanupCancelled,
    CleanupPlanner,
    execute_plan,
)
from cc_session_keeper.core.scanner import SessionScanner
from cc_session_keeper.core.trash import TrashManager


def test_plan_excludes_active_and_freezes_exact_execution_list(
    tmp_path: Path, session_file_factory
) -> None:
    first = session_file_factory(tmp_path)
    second = session_file_factory(tmp_path)
    sessions = (
        SessionScanner(tmp_path, cache_dir=tmp_path / "cache", deep=True)
        .scan()
        .sessions
    )
    by_id = {item.session_id: item for item in sessions}
    for session in sessions:
        session.active = False
    by_id[first.stem].active = True
    by_id[second.stem].user_messages = 0
    plan = CleanupPlanner(tmp_path).build(
        sessions,
        older_days=0,
        delete_empty=True,
        now=datetime.now().astimezone() + timedelta(days=1),
    )
    assert [item.session_id for item in plan.items] == [second.stem]
    expected_paths = list(plan.items[0].paths)
    entries = execute_plan(plan, TrashManager(tmp_path))
    assert len(entries) == 1
    for relative in expected_paths:
        assert not os.path.lexists(tmp_path / relative)
    manifest = json.loads(Path(entries[0].manifest_path).read_text(encoding="utf-8"))
    assert [item["original"] for item in manifest["files"]] == expected_paths
    assert first.exists()


def test_keep_recent_is_per_project(tmp_path: Path, session_file_factory) -> None:
    paths = [
        session_file_factory(tmp_path, cwd="/work/a"),
        session_file_factory(tmp_path, cwd="/work/a"),
        session_file_factory(tmp_path, cwd="/work/b"),
    ]
    sessions = SessionScanner(tmp_path, cache_dir=tmp_path / "cache").scan().sessions
    now = datetime.now().astimezone()
    for index, session in enumerate(sessions):
        session.last_active = now - timedelta(hours=index)
        session.active = False
    plan = CleanupPlanner(tmp_path).build(sessions, keep_recent=1)
    assert len(plan.items) == 1
    assert plan.items[0].cwd == "/work/a"
    assert any(path.exists() for path in paths)


def test_orphan_cleanup_only_targets_unrelated_files(
    tmp_path: Path, session_file_factory
) -> None:
    existing = session_file_factory(tmp_path)
    todos = tmp_path / "todos"
    todos.mkdir()
    related = todos / f"{existing.stem}-agent.json"
    related.write_text("[]", encoding="utf-8")
    orphan_id = str(uuid.uuid4())
    orphan = todos / f"{orphan_id}.json"
    orphan.write_text("[]", encoding="utf-8")
    history = tmp_path / "file-history" / orphan_id
    history.mkdir(parents=True)
    (history / "old.txt").write_text("old", encoding="utf-8")
    sessions = SessionScanner(tmp_path, cache_dir=tmp_path / "cache").scan().sessions
    plan = CleanupPlanner(tmp_path).build(sessions, include_orphans=True)
    paths = [path for item in plan.items for path in item.paths]
    assert f"todos/{orphan_id}.json" in paths
    assert f"file-history/{orphan_id}" in paths
    assert related.exists()
    execute_plan(plan, TrashManager(tmp_path))
    assert related.exists()
    assert not orphan.exists()
    assert not history.exists()


def test_cleanup_cancellation_keeps_sources(
    tmp_path: Path, session_file_factory
) -> None:
    path = session_file_factory(tmp_path)
    sessions = SessionScanner(tmp_path, cache_dir=tmp_path / "cache").scan().sessions
    for session in sessions:
        session.active = False
    plan = CleanupPlanner(tmp_path).build(sessions, delete_empty=True, min_kb=1024)
    with pytest.raises(CleanupCancelled):
        execute_plan(plan, TrashManager(tmp_path), cancel=lambda: True)
    assert path.exists()

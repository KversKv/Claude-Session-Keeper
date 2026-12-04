from __future__ import annotations

import os
import time
import uuid
from pathlib import Path

import pytest

import cc_session_keeper.core.scanner as scanner_module
from cc_session_keeper.core.scanner import (
    ScanCancelled,
    SessionScanner,
    find_fulltext_matches,
)


def test_clock_offset_protects_recent_remote_session(
    tmp_path: Path, session_file_factory
) -> None:
    first_id = str(uuid.uuid4())
    second_id = str(uuid.uuid4())
    first = session_file_factory(tmp_path, first_id)
    second = session_file_factory(tmp_path, second_id, cwd="/home/demo/work/beta")
    remote_now = time.time() + 3600
    os.utime(first, (remote_now - 60, remote_now - 60))
    os.utime(second, (remote_now - 3600, remote_now - 3600))
    (tmp_path / "todos").mkdir()
    (tmp_path / "todos" / f"{first_id}.json").write_text("[]", encoding="utf-8")
    (tmp_path / "todos" / f"{first_id}-agent.json").write_text("[]", encoding="utf-8")

    result = SessionScanner(
        tmp_path, cache_dir=tmp_path / "cache", clock_offset=3600, active_minutes=5
    ).scan()
    sessions = {item.session_id: item for item in result.sessions}
    assert sessions[first_id].active
    assert not sessions[second_id].active
    assert sessions[first_id].todo_count == 2
    assert sessions[first_id].project_dir == first.parent.name
    assert len(result.projects) == 2


def test_fallback_uses_latest_mtime_and_extra_window(
    tmp_path: Path, session_file_factory
) -> None:
    latest = session_file_factory(tmp_path)
    older = session_file_factory(tmp_path)
    reference = time.time() - 86400
    os.utime(latest, (reference, reference))
    os.utime(older, (reference - 3600, reference - 3600))
    result = SessionScanner(
        tmp_path, cache_dir=tmp_path / "cache", clock_offset=None
    ).scan()
    by_path = {item.file_path: item for item in result.sessions}
    assert by_path[str(latest)].active
    assert not by_path[str(older)].active


def test_incremental_cache_avoids_reparsing(
    tmp_path: Path, session_file_factory, monkeypatch
) -> None:
    session_file_factory(tmp_path)
    cache = tmp_path / "cache"
    first = SessionScanner(tmp_path, cache_dir=cache).scan()
    assert len(first.sessions) == 1
    assert len(list(cache.glob("*.json"))) == 1

    def unexpected_parse(*_args, **_kwargs):
        raise AssertionError("未变化文件不应重新解析")

    monkeypatch.setattr(scanner_module, "parse_session", unexpected_parse)
    second = SessionScanner(tmp_path, cache_dir=cache).scan()
    assert len(second.sessions) == 1
    assert second.sessions[0].title == first.sessions[0].title


def test_corrupt_jsonl_does_not_abort_scan(
    tmp_path: Path, session_file_factory
) -> None:
    session_file_factory(tmp_path, corrupt=True)
    result = SessionScanner(tmp_path, cache_dir=tmp_path / "cache", deep=True).scan()
    assert len(result.sessions) == 1
    assert result.sessions[0].error_lines == 1
    assert not result.sessions[0].read_failed


def test_read_failure_isolated(
    tmp_path: Path, session_file_factory, monkeypatch
) -> None:
    failed = session_file_factory(tmp_path)
    session_file_factory(tmp_path)
    original = scanner_module.parse_session

    def flaky(path, *args, **kwargs):
        if Path(path) == failed:
            raise OSError("模拟网络读取失败")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(scanner_module, "parse_session", flaky)
    result = SessionScanner(tmp_path, cache_dir=tmp_path / "cache").scan()
    assert len(result.sessions) == 2
    assert sum(item.read_failed for item in result.sessions) == 1
    assert result.errors


def test_cancellation_and_fulltext(tmp_path: Path, session_file_factory) -> None:
    path = session_file_factory(tmp_path, text="唯一全文搜索标记")
    scanner = SessionScanner(tmp_path, cache_dir=tmp_path / "cache")
    with pytest.raises(ScanCancelled):
        scanner.scan(cancel=lambda: True)
    result = scanner.scan()
    matches = find_fulltext_matches(result.sessions, "唯一全文搜索标记")
    assert matches == {path.stem}

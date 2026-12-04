from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from cc_session_keeper.core.exporter import (
    ExportCancelled,
    backup_projects,
    export_sessions,
)
from cc_session_keeper.core.scanner import SessionScanner


def test_markdown_json_export_and_zip_backup(
    tmp_path: Path, session_file_factory
) -> None:
    session_file_factory(tmp_path, text="导出测试消息")
    session = (
        SessionScanner(tmp_path, cache_dir=tmp_path / "cache", deep=True)
        .scan()
        .sessions[0]
    )
    markdown = export_sessions([session], tmp_path / "md", "markdown")
    json_paths = export_sessions([session], tmp_path / "json", "json")
    assert "导出测试消息" in Path(markdown[0]).read_text(encoding="utf-8")
    payload = json.loads(Path(json_paths[0]).read_text(encoding="utf-8"))
    assert payload["metadata"]["session_id"] == session.session_id
    assert len(payload["records"]) == 2
    backup = backup_projects(tmp_path, tmp_path / "backup.zip")
    with zipfile.ZipFile(backup) as archive:
        assert (
            f"projects/{Path(session.file_path).parent.name}/{session.session_id}.jsonl"
            in archive.namelist()
        )
    assert not Path(f"{backup}.part").exists()


def test_export_cancellation_removes_partial_file(
    tmp_path: Path, session_file_factory
) -> None:
    session_file_factory(tmp_path)
    session = SessionScanner(tmp_path, cache_dir=tmp_path / "cache").scan().sessions[0]
    with pytest.raises(ExportCancelled):
        export_sessions([session], tmp_path / "out", cancel=lambda: True)
    assert list((tmp_path / "out").iterdir()) == []

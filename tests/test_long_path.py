from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

import pytest

from cc_session_keeper.core.paths import to_long_path
from cc_session_keeper.core.scanner import SessionScanner
from cc_session_keeper.core.trash import TrashManager


@pytest.mark.skipif(os.name != "nt", reason="Windows 长路径专用")
def test_scan_delete_and_restore_path_over_260_chars(tmp_path: Path) -> None:
    root = tmp_path / "long-root"
    project = root / "projects" / ("p" * 230)
    session_id = str(uuid.uuid4())
    path = project / f"{session_id}.jsonl"
    assert len(str(path)) > 260
    to_long_path(project).mkdir(parents=True)
    record = {
        "type": "user",
        "sessionId": session_id,
        "cwd": "/home/demo/work/long-path",
        "message": {"role": "user", "content": "长路径会话"},
    }
    with to_long_path(path).open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")

    result = SessionScanner(root, cache_dir=tmp_path / "cache").scan()
    assert len(result.sessions) == 1
    session = result.sessions[0]
    assert session.title == "长路径会话"
    manager = TrashManager(root)
    entry = manager.move_to_trash(session)
    assert not os.path.lexists(to_long_path(path))
    manager.restore(entry)
    assert to_long_path(path).is_file()

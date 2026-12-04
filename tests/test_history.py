from __future__ import annotations

from pathlib import Path

import pytest

import cc_session_keeper.core.history as history_module
from cc_session_keeper.core.history import filter_history


def test_history_filter_preserves_lf_and_invalid_lines(tmp_path: Path) -> None:
    original = (
        b'{"display":"a","project":"/work/a"}\n'
        b'{"display":"b","project":"/work/b"}\n'
        b"not valid json\n"
        b'{"display":"a2","cwd":"/work/a"}\n'
    )
    path = tmp_path / "history.jsonl"
    path.write_bytes(original)
    result = filter_history(tmp_path, ["/work/a"])
    assert result.removed == 2
    assert result.retained == 2
    assert path.read_bytes() == b'{"display":"b","project":"/work/b"}\nnot valid json\n'
    assert b"\r\n" not in path.read_bytes()
    assert not path.read_bytes().startswith(b"\xef\xbb\xbf")
    backup = Path(result.backup_path)
    assert backup.read_bytes() == original


def test_history_preserves_each_original_newline(tmp_path: Path) -> None:
    original = b'{"project":"/remove"}\n{"project":"/keep"}\r\nraw line\n'
    path = tmp_path / "history.jsonl"
    path.write_bytes(original)
    result = filter_history(tmp_path, ["/remove"])
    assert path.read_bytes() == b'{"project":"/keep"}\r\nraw line\n'
    assert Path(result.backup_path).read_bytes() == original


def test_history_replace_failure_keeps_backup_and_original(
    tmp_path: Path, monkeypatch
) -> None:
    original = b'{"project":"/remove"}\n{"project":"/keep"}\n'
    path = tmp_path / "history.jsonl"
    path.write_bytes(original)

    def fail_replace(_source, _destination):
        raise OSError("模拟原子替换失败")

    monkeypatch.setattr(history_module.os, "replace", fail_replace)
    with pytest.raises(OSError):
        filter_history(tmp_path, ["/remove"])
    assert path.read_bytes() == original
    backups = list(tmp_path.glob("history.jsonl.bak-*"))
    assert len(backups) == 1
    assert backups[0].read_bytes() == original
    assert not list(tmp_path.glob(".history.jsonl.*.tmp"))


def test_history_bom_removed_from_output_but_backup_is_exact(tmp_path: Path) -> None:
    original = b'\xef\xbb\xbf{"project":"/remove"}\n{"project":"/keep"}\n'
    path = tmp_path / "history.jsonl"
    path.write_bytes(original)
    result = filter_history(tmp_path, ["/remove"])
    assert path.read_bytes() == b'{"project":"/keep"}\n'
    assert Path(result.backup_path).read_bytes() == original

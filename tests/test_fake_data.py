from __future__ import annotations

from pathlib import Path

from cc_session_keeper.core.scanner import SessionScanner
from scripts.make_fake_data import create_fake_data


def test_fake_data_demonstrates_active_corrupt_and_windows_cwd(tmp_path: Path) -> None:
    root = tmp_path / "fake"
    create_fake_data(root, count=8, cwd_style="windows", active=1, corrupt=1, seed=7)
    result = SessionScanner(root, cache_dir=tmp_path / "cache", deep=True).scan()
    assert len(result.sessions) == 8
    assert sum(item.active for item in result.sessions) >= 1
    assert sum(item.error_lines > 0 for item in result.sessions) == 1
    assert any(item.cwd.startswith(("C:", "D:", "\\\\")) for item in result.sessions)
    assert (root / "history.jsonl").is_file()

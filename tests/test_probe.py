from __future__ import annotations

from pathlib import Path

from cc_session_keeper.core import probe
from cc_session_keeper.core.probe import probe_root


def test_probe_valid_writable_root(tmp_path: Path, session_file_factory) -> None:
    session_file_factory(tmp_path)
    result = probe_root(tmp_path)
    assert result.exists and result.readable
    assert result.has_projects and result.has_jsonl
    assert result.writable and not result.read_only
    assert result.clock_offset is not None
    assert result.clock_source == "probe"
    assert (tmp_path / ".cc-keeper-trash").is_dir()
    assert not list((tmp_path / ".cc-keeper-trash").glob(".write-probe-*"))


def test_probe_without_projects_warns_but_allows(tmp_path: Path) -> None:
    result = probe_root(tmp_path)
    assert result.exists and result.readable
    assert not result.has_projects
    assert any(check.status == "warning" for check in result.checks)


def test_probe_read_only_fallback(tmp_path: Path, monkeypatch) -> None:
    def denied(*args, **kwargs):
        raise PermissionError("模拟只读网络目录")

    monkeypatch.setattr(probe.tempfile, "NamedTemporaryFile", denied)
    result = probe_root(tmp_path)
    assert result.exists and result.readable
    assert result.read_only and not result.writable
    assert result.clock_offset is None
    assert result.clock_source == "fallback"
    assert any(
        check.status == "warning" and check.label == "写入权限"
        for check in result.checks
    )


def test_missing_root_is_friendly(tmp_path: Path) -> None:
    result = probe_root(tmp_path / "not-connected")
    assert not result.exists
    assert not result.readable
    assert result.read_only
    assert any(check.status == "error" for check in result.checks)

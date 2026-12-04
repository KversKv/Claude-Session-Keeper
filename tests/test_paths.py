from __future__ import annotations

import os
from pathlib import Path

import pytest

from cc_session_keeper.core.cwd_utils import cwd_display_name, resume_command
from cc_session_keeper.core.paths import (
    cache_name,
    clean_path_input,
    identify_path_type,
    safe_join,
    smart_correct_root,
    to_long_path,
)


def test_clean_path_input_removes_spaces_and_quotes(tmp_path: Path) -> None:
    raw = f'  "{tmp_path}"  '
    assert clean_path_input(raw) == str(tmp_path)


def test_smart_corrects_any_parent_containing_claude(tmp_path: Path) -> None:
    home = tmp_path / "remote-home"
    claude = home / ".claude"
    claude.mkdir(parents=True)
    corrected, message = smart_correct_root(home)
    assert corrected == claude
    assert message


def test_smart_corrects_projects_directory(tmp_path: Path) -> None:
    claude = tmp_path / ".claude"
    projects = claude / "projects"
    projects.mkdir(parents=True)
    corrected, message = smart_correct_root(projects)
    assert corrected == claude
    assert message


def test_safe_join_rejects_traversal(tmp_path: Path) -> None:
    assert safe_join(tmp_path, "projects/a.jsonl") == tmp_path / "projects" / "a.jsonl"
    with pytest.raises(ValueError):
        safe_join(tmp_path, "../outside")
    with pytest.raises(ValueError):
        safe_join(tmp_path, Path(tmp_path / "absolute"))


def test_linux_and_windows_cwd_names_are_host_independent() -> None:
    assert cwd_display_name("/home/u/work/a") == "a"
    assert cwd_display_name("/home/u/work/a/") == "a"
    assert cwd_display_name(r"C:\work\my_project") == "my_project"
    assert cwd_display_name(r"\\server\share\folder") == "folder"
    assert cwd_display_name("", "encoded-project") == "encoded-project"


def test_resume_commands_quote_paths() -> None:
    assert resume_command("/home/u/a", "abc") == "cd '/home/u/a' && claude --resume abc"
    assert "'" in resume_command("/home/u/it's", "abc")
    assert (
        resume_command(r"C:\work\a", "abc")
        == "Set-Location -LiteralPath 'C:\\work\\a'; claude --resume abc"
    )


def test_path_type_and_cache_key() -> None:
    assert identify_path_type(r"\\server\share\.claude") == "unc"
    assert identify_path_type(r"\\wsl$\Ubuntu\home\u\.claude") == "wsl"
    assert cache_name("some-root").endswith(".json")
    assert len(cache_name("some-root")) == 45


@pytest.mark.skipif(os.name != "nt", reason="Windows 长路径专用")
def test_long_path_prefix() -> None:
    long_path = Path("C:\\") / ("a" * 280)
    assert str(to_long_path(long_path)).startswith("\\\\?\\")
    unc = "\\\\server\\share\\" + "b" * 280
    assert str(to_long_path(unc)).startswith("\\\\?\\UNC\\")

from __future__ import annotations

import json
from pathlib import Path

from cc_session_keeper.core.parser import parse_session, read_messages, search_text


def _write_lines(path: Path, lines: list[str]) -> None:
    path.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))


def test_summary_title_and_tolerant_deep_parse(tmp_path: Path) -> None:
    path = tmp_path / "session-id.jsonl"
    records = [
        {
            "type": "user",
            "sessionId": "session-id",
            "cwd": "/home/u/work/a",
            "timestamp": "2026-01-01T00:00:00Z",
            "message": {
                "role": "user",
                "content": "<command-name>/clear</command-name>",
            },
        },
        {
            "type": "user",
            "sessionId": "session-id",
            "cwd": "/home/u/work/a",
            "timestamp": "2026-01-01T00:00:01Z",
            "message": {"role": "user", "content": "第一条真实用户消息"},
        },
        {
            "type": "assistant",
            "sessionId": "session-id",
            "timestamp": "2026-01-01T00:00:02Z",
            "isSidechain": True,
            "gitBranch": "feature/test",
            "version": "2.0",
            "message": {
                "role": "assistant",
                "model": "claude-test",
                "content": [
                    {"type": "thinking", "thinking": "思考"},
                    {"type": "tool_use", "name": "Read", "input": {}},
                    {"type": "text", "text": "回复"},
                ],
            },
        },
        {"type": "summary", "summary": "有意义的摘要标题"},
    ]
    lines = [json.dumps(record, ensure_ascii=False) for record in records]
    lines.insert(2, "{bad json")
    _write_lines(path, lines)

    session = parse_session(path, deep=True)
    assert session.session_id == "session-id"
    assert session.title == "有意义的摘要标题"
    assert session.first_message == "第一条真实用户消息"
    assert session.user_messages == 2
    assert session.assistant_messages == 1
    assert session.tool_calls == 1
    assert session.models == {"claude-test"}
    assert session.git_branch == "feature/test"
    assert session.version == "2.0"
    assert session.has_sidechain
    assert session.error_lines == 1
    assert session.created_at is not None
    assert session.last_active is not None
    assert session.last_active > session.created_at


def test_title_skips_command_wrapper(tmp_path: Path) -> None:
    path = tmp_path / "id.jsonl"
    _write_lines(
        path,
        [
            json.dumps(
                {
                    "type": "user",
                    "message": {"role": "user", "content": "Caveat: injected"},
                }
            ),
            json.dumps(
                {
                    "type": "user",
                    "message": {"role": "user", "content": "真正的标题" + "x" * 100},
                }
            ),
        ],
    )
    session = parse_session(path)
    assert session.title.startswith("真正的标题")
    assert len(session.title) == 80
    assert "Caveat" not in session.title


def test_preview_pagination_and_search(tmp_path: Path) -> None:
    path = tmp_path / "paged.jsonl"
    records = []
    for index in range(5):
        role = "user" if index % 2 == 0 else "assistant"
        records.append(
            json.dumps(
                {
                    "type": role,
                    "timestamp": f"2026-01-01T00:00:0{index}Z",
                    "message": {"role": role, "content": f"消息 {index}"},
                },
                ensure_ascii=False,
            )
        )
    _write_lines(path, records)
    first = read_messages(path, 0, 2)
    second = read_messages(path, first.next_offset, 2)
    third = read_messages(path, second.next_offset, 2)
    assert [message.texts for message in first.messages] == [["消息 0"], ["消息 1"]]
    assert first.has_more
    assert [message.texts for message in second.messages] == [["消息 2"], ["消息 3"]]
    assert not third.has_more
    assert third.next_offset == 5
    assert search_text(path, "消息 4")
    assert not search_text(path, "不存在的文本")


def test_windows_cwd_remains_display_string(tmp_path: Path) -> None:
    path = tmp_path / "windows.jsonl"
    cwd = r"C:\work\alpha"
    _write_lines(
        path,
        [
            json.dumps(
                {
                    "type": "user",
                    "cwd": cwd,
                    "message": {"role": "user", "content": "hello"},
                }
            )
        ],
    )
    session = parse_session(path)
    assert session.cwd == cwd
    assert Path(session.file_path) == path

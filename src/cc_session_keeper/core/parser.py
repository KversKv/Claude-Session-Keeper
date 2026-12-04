from __future__ import annotations

import json
import os
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Union

from .models import MessagePage, PreviewMessage, Session, datetime_from_text
from .paths import to_long_path

HEAD_BYTES = 256 * 1024
TAIL_BYTES = 64 * 1024
TITLE_LENGTH = 80

_WRAPPED_TEXT = re.compile(
    r"^(?:<(?:command-name|command-message|command-args|local-command-stdout|"
    r"local-command-caveat|system-reminder)(?:\s|>)|Caveat:)",
    re.IGNORECASE,
)


@dataclass(slots=True)
class _ContentParts:
    texts: list[str] = field(default_factory=list)
    tools: list[str] = field(default_factory=list)
    thinking: list[str] = field(default_factory=list)
    image_count: int = 0
    tool_calls: int = 0


def _parse_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    return datetime_from_text(value.strip())


def _tool_result_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [_tool_result_text(item) for item in content]
        return "\n".join(part for part in parts if part)
    if isinstance(content, dict):
        text = content.get("text")
        if isinstance(text, str):
            return text
        if "content" in content:
            return _tool_result_text(content.get("content"))
    return ""


def _content_parts(content: Any) -> _ContentParts:
    parts = _ContentParts()
    if isinstance(content, str):
        if content:
            parts.texts.append(content)
        return parts
    if isinstance(content, dict):
        content = [content]
    if not isinstance(content, list):
        return parts

    for item in content:
        if isinstance(item, str):
            if item:
                parts.texts.append(item)
            continue
        if not isinstance(item, dict):
            continue
        item_type = item.get("type")
        if item_type == "text":
            text = item.get("text")
            if isinstance(text, str) and text:
                parts.texts.append(text)
        elif item_type in {"thinking", "redacted_thinking"}:
            thinking = item.get("thinking", item.get("text"))
            if isinstance(thinking, str) and thinking:
                parts.thinking.append(thinking)
        elif item_type == "tool_use":
            parts.tool_calls += 1
            name = item.get("name")
            parts.tools.append(name if isinstance(name, str) and name else "tool_use")
        elif item_type == "tool_result":
            text = _tool_result_text(item.get("content"))
            parts.tools.append(text if text else "tool_result")
        elif item_type == "image":
            parts.image_count += 1
    return parts


def _message_mapping(record: dict[str, Any]) -> dict[str, Any]:
    message = record.get("message")
    return message if isinstance(message, dict) else record


def _message_role(record: dict[str, Any], message: dict[str, Any]) -> str:
    record_type = record.get("type")
    if record_type in {"user", "assistant"}:
        return str(record_type)
    role = message.get("role")
    return role if role in {"user", "assistant"} else ""


def _message_model(record: dict[str, Any], message: dict[str, Any]) -> str:
    model = message.get("model", record.get("model"))
    return model if isinstance(model, str) else ""


def _decode_record(raw_text: str) -> dict[str, Any] | None:
    try:
        value = json.loads(raw_text)
    except (json.JSONDecodeError, TypeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def iter_raw_records(
    path: Union[str, os.PathLike[str]],
) -> Iterator[tuple[int, dict[str, Any] | None, str]]:
    with to_long_path(Path(path)).open(
        "r", encoding="utf-8", errors="replace"
    ) as handle:
        for line_number, line in enumerate(handle, 1):
            raw_text = line.rstrip("\r\n")
            record = _decode_record(raw_text) if raw_text.strip() else None
            yield line_number, record, raw_text


def _byte_lines(
    data: bytes, drop_first: bool = False, drop_last: bool = False
) -> Iterator[str]:
    lines = data.split(b"\n")
    if drop_first and lines:
        lines = lines[1:]
    if drop_last and lines:
        lines = lines[:-1]
    for line in lines:
        if line.endswith(b"\r"):
            line = line[:-1]
        yield line.decode("utf-8", errors="replace")


def _iter_shallow_lines(path: Path, file_size: int) -> Iterator[str]:
    with to_long_path(path).open("rb") as handle:
        actual_size = file_size if file_size > 0 else os.fstat(handle.fileno()).st_size
        head = handle.read(HEAD_BYTES)
        if actual_size <= HEAD_BYTES + TAIL_BYTES:
            remainder = handle.read()
            yield from _byte_lines(head + remainder)
            return

        yield from _byte_lines(head, drop_last=True)
        tail_offset = max(HEAD_BYTES, actual_size - TAIL_BYTES)
        handle.seek(tail_offset)
        tail = handle.read(TAIL_BYTES)
        yield from _byte_lines(tail, drop_first=tail_offset > 0)


def _real_user_text(parts: _ContentParts) -> str:
    texts = []
    for text in parts.texts:
        stripped = text.strip()
        if stripped and not _WRAPPED_TEXT.match(stripped):
            texts.append(stripped)
    return "\n".join(texts).strip()


def parse_session(
    path: Union[str, os.PathLike[str]],
    session_id: str | None = None,
    project_dir: str = "",
    deep: bool = False,
    file_size: int = 0,
    todo_count: int = 0,
) -> Session:
    session_path = Path(path)
    identifier = str(session_id or "")
    summary = ""
    first_message = ""
    cwd = ""
    created_at: datetime | None = None
    last_active: datetime | None = None
    models: set[str] = set()
    git_branch = ""
    version = ""
    has_sidechain = False
    user_messages = 0
    assistant_messages = 0
    tool_calls = 0
    error_lines = 0

    records: Iterable[tuple[dict[str, Any] | None, str]]
    if deep:
        records = ((record, raw) for _, record, raw in iter_raw_records(session_path))
    else:
        records = (
            (_decode_record(raw) if raw.strip() else None, raw)
            for raw in _iter_shallow_lines(session_path, file_size)
        )

    for record, raw_text in records:
        if record is None:
            if raw_text.strip():
                error_lines += 1
            continue

        if not identifier:
            record_session_id = record.get("sessionId")
            if isinstance(record_session_id, str):
                identifier = record_session_id
        record_summary = record.get("summary")
        if isinstance(record_summary, str) and record_summary.strip():
            summary = record_summary.strip()

        message = _message_mapping(record)
        timestamp = _parse_timestamp(record.get("timestamp", message.get("timestamp")))
        if timestamp is not None:
            if created_at is None:
                created_at = timestamp
            last_active = timestamp

        record_cwd = record.get("cwd")
        if isinstance(record_cwd, str) and record_cwd:
            cwd = record_cwd
        branch = record.get("gitBranch")
        if isinstance(branch, str) and branch:
            git_branch = branch
        record_version = record.get("version")
        if isinstance(record_version, str) and record_version:
            version = record_version
        if bool(record.get("isSidechain", False)):
            has_sidechain = True
        model = _message_model(record, message)
        if model:
            models.add(model)

        role = _message_role(record, message)
        parts = _content_parts(message.get("content"))
        tool_calls += parts.tool_calls
        if role == "user":
            user_messages += 1
            if (
                not first_message
                and not bool(record.get("isSidechain", False))
                and not bool(record.get("isMeta", False))
                and not bool(record.get("isCompactSummary", False))
            ):
                first_message = _real_user_text(parts)
        elif role == "assistant":
            assistant_messages += 1

    if not identifier:
        identifier = session_path.stem
    compact_message = re.sub(r"\s+", " ", first_message).strip()
    title = summary or compact_message[:TITLE_LENGTH] or "(无标题)"
    return Session(
        session_id=identifier,
        file_path=str(session_path),
        project_dir=str(project_dir),
        cwd=cwd,
        title=title,
        first_message=first_message,
        created_at=created_at,
        last_active=last_active,
        size=file_size,
        file_size=file_size,
        user_messages=user_messages,
        assistant_messages=assistant_messages,
        tool_calls=tool_calls,
        models=models,
        git_branch=git_branch,
        version=version,
        has_sidechain=has_sidechain,
        todo_count=todo_count,
        error_lines=error_lines,
        deep_scanned=deep,
    )


def read_messages(
    path: Union[str, os.PathLike[str]], offset: int = 0, limit: int = 200
) -> MessagePage:
    start = max(0, int(offset))
    page_limit = max(0, int(limit))
    messages: list[PreviewMessage] = []
    seen = 0
    has_more = False

    for _, record, _ in iter_raw_records(path):
        if record is None:
            continue
        message = _message_mapping(record)
        role = _message_role(record, message)
        if not role:
            continue
        if seen < start:
            seen += 1
            continue
        if len(messages) >= page_limit:
            has_more = True
            break

        parts = _content_parts(message.get("content"))
        messages.append(
            PreviewMessage(
                role=role,
                texts=parts.texts,
                tools=parts.tools,
                thinking=parts.thinking,
                timestamp=_parse_timestamp(
                    record.get("timestamp", message.get("timestamp"))
                ),
                model=_message_model(record, message),
                image_count=parts.image_count,
                sidechain=bool(record.get("isSidechain", False)),
            )
        )
        seen += 1

    return MessagePage(
        messages=messages, next_offset=start + len(messages), has_more=has_more
    )


def search_text(path: Union[str, os.PathLike[str]], query: str) -> bool:
    needle = str(query).casefold()
    if not needle:
        return True
    with to_long_path(Path(path)).open(
        "r", encoding="utf-8", errors="replace"
    ) as handle:
        for line in handle:
            if needle in line.casefold():
                return True
    return False

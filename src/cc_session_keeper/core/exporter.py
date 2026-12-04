from __future__ import annotations

import html
import json
import logging
import os
import re
import zipfile
from collections.abc import Callable, Iterable
from datetime import datetime
from pathlib import Path
from typing import TextIO

from .cwd_utils import cwd_display_name
from .models import Session
from .parser import iter_raw_records
from .paths import logical_path, to_long_path

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[int, int], None]
CancelCallback = Callable[[], bool]


class ExportCancelled(Exception):
    def __init__(self, paths: list[str] | None = None) -> None:
        super().__init__("导出已取消")
        self.paths = list(paths or [])


def export_sessions(
    sessions: Iterable[Session],
    destination: str | os.PathLike[str],
    fmt: str = "markdown",
    progress: ProgressCallback | None = None,
    cancel: CancelCallback | None = None,
) -> list[str]:
    if fmt not in {"markdown", "json"}:
        raise ValueError("fmt 必须为 markdown 或 json")
    session_list = list(sessions)
    output_directory = Path(destination).expanduser()
    to_long_path(output_directory).mkdir(parents=True, exist_ok=True)
    if not to_long_path(output_directory).is_dir():
        raise NotADirectoryError(f"导出目标不是目录：{output_directory}")

    exported: list[str] = []
    total = len(session_list)
    extension = ".md" if fmt == "markdown" else ".json"
    for session in session_list:
        if cancel is not None and cancel():
            raise ExportCancelled(exported)
        output_path, handle = _open_new_output(output_directory, session, extension)
        try:
            if fmt == "markdown":
                _write_markdown(handle, session, cancel)
            else:
                _write_json(handle, session, cancel)
            handle.close()
        except ExportCancelled as exc:
            handle.close()
            _remove_partial(output_path)
            exc.paths = list(exported)
            raise
        except Exception:
            handle.close()
            _remove_partial(output_path)
            logger.error("导出会话失败：%s", session.session_id, exc_info=True)
            raise
        exported.append(str(output_path))
        if progress is not None:
            progress(len(exported), total)
    return exported


def backup_projects(
    root: str | os.PathLike[str],
    destination: str | os.PathLike[str],
    progress: ProgressCallback | None = None,
    cancel: CancelCallback | None = None,
) -> str:
    root_path = logical_path(to_long_path(Path(root).expanduser()).resolve())
    projects = root_path / "projects"
    os.lstat(to_long_path(projects))
    if to_long_path(projects).is_symlink() or not to_long_path(projects).is_dir():
        raise NotADirectoryError(f"projects 不是可安全读取的目录：{projects}")

    target = _backup_target(Path(destination).expanduser())
    to_long_path(target.parent).mkdir(parents=True, exist_ok=True)
    partial = target.with_name(f"{target.name}.part")
    try:
        directories, files = _collect_project_entries(projects, cancel)
        if progress is not None:
            progress(0, len(files))
        with zipfile.ZipFile(
            to_long_path(partial),
            mode="w",
            compression=zipfile.ZIP_DEFLATED,
            allowZip64=True,
        ) as archive:
            if not directories and not files:
                archive.writestr("projects/", b"")
            for directory in directories:
                if cancel is not None and cancel():
                    raise ExportCancelled()
                archive.write(
                    to_long_path(directory), directory.relative_to(root_path).as_posix()
                )
            for index, path in enumerate(files, start=1):
                if cancel is not None and cancel():
                    raise ExportCancelled()
                if to_long_path(path).is_symlink() or not to_long_path(path).is_file():
                    logger.warning("备份期间跳过已变化的非普通文件：%s", path)
                    continue
                info = zipfile.ZipInfo.from_file(
                    to_long_path(path), path.relative_to(root_path).as_posix()
                )
                info.compress_type = zipfile.ZIP_DEFLATED
                with (
                    to_long_path(path).open("rb") as source,
                    archive.open(info, mode="w", force_zip64=True) as output,
                ):
                    while True:
                        if cancel is not None and cancel():
                            raise ExportCancelled()
                        chunk = source.read(1024 * 1024)
                        if not chunk:
                            break
                        output.write(chunk)
                if progress is not None:
                    progress(index, len(files))
        if cancel is not None and cancel():
            raise ExportCancelled()
        os.replace(to_long_path(partial), to_long_path(target))
        return str(target)
    except ExportCancelled:
        _remove_partial(partial)
        logger.info("项目备份已取消：%s", target)
        raise
    except Exception:
        _remove_partial(partial)
        logger.error("备份 projects 失败：%s", projects, exc_info=True)
        raise


def _open_new_output(
    directory: Path,
    session: Session,
    extension: str,
) -> tuple[Path, TextIO]:
    base = _safe_filename(f"{session.title}-{session.session_id}")
    index = 0
    while True:
        suffix = f"-{index}" if index else ""
        path = directory / f"{base}{suffix}{extension}"
        try:
            return path, to_long_path(path).open("x", encoding="utf-8", newline="\n")
        except FileExistsError:
            index += 1


def _safe_filename(value: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    cleaned = cleaned[:140].rstrip(" .") or "session"
    reserved = {"CON", "PRN", "AUX", "NUL"}
    reserved.update(f"COM{number}" for number in range(1, 10))
    reserved.update(f"LPT{number}" for number in range(1, 10))
    if cleaned.split(".", 1)[0].upper() in reserved:
        cleaned = f"_{cleaned}"
    return cleaned


def _write_markdown(
    handle: TextIO,
    session: Session,
    cancel: CancelCallback | None,
) -> None:
    metadata = session.to_dict()
    handle.write(f"# {session.title}\n\n## 元数据\n\n")
    handle.write("| 字段 | 值 |\n| --- | --- |\n")
    for key, value in metadata.items():
        if isinstance(value, (dict, list)):
            rendered = json.dumps(value, ensure_ascii=False)
        elif value is None:
            rendered = ""
        else:
            rendered = str(value)
        handle.write(f"| {_markdown_cell(key)} | {_markdown_cell(rendered)} |\n")
    if session.cwd:
        handle.write(
            f"| project_display | {_markdown_cell(cwd_display_name(session.cwd))} |\n"
        )
    handle.write("\n## 完整对话\n\n")

    for line_number, record, raw_text in iter_raw_records(session.file_path):
        if cancel is not None and cancel():
            raise ExportCancelled()
        if record is None:
            handle.write(_invalid_record_markdown(line_number, raw_text))
        else:
            handle.write(_record_markdown(record, line_number))
        handle.write("\n")


def _write_json(
    handle: TextIO,
    session: Session,
    cancel: CancelCallback | None,
) -> None:
    metadata = json.dumps(session.to_dict(), ensure_ascii=False, indent=2)
    handle.write('{\n  "metadata": ')
    handle.write(metadata.replace("\n", "\n  "))
    handle.write(',\n  "records": [\n')
    first = True
    for line_number, record, raw_text in iter_raw_records(session.file_path):
        if cancel is not None and cancel():
            raise ExportCancelled()
        if record is None:
            payload: object = {
                "line_number": line_number,
                "raw": raw_text,
                "error": "invalid_json",
            }
        else:
            payload = record
        if not first:
            handle.write(",\n")
        handle.write("    ")
        handle.write(json.dumps(payload, ensure_ascii=False))
        first = False
    handle.write("\n  ]\n}\n")


def _record_markdown(record: dict, line_number: int) -> str:
    message = record.get("message")
    message_data = message if isinstance(message, dict) else {}
    role = str(
        message_data.get("role") or record.get("role") or record.get("type") or "record"
    )
    role_names = {
        "user": "用户",
        "assistant": "助手",
        "system": "系统",
        "tool": "工具",
    }
    heading = role_names.get(role, role)
    lines = [f"### {heading}"]
    timestamp = record.get("timestamp") or message_data.get("timestamp")
    model = message_data.get("model") or record.get("model")
    context: list[str] = []
    if timestamp:
        context.append(str(timestamp))
    if model:
        context.append(str(model))
    if record.get("isSidechain"):
        context.append("分支会话")
    if context:
        lines.append(f"*{' · '.join(context)}*")

    content_present = "content" in message_data or "content" in record
    content = message_data.get("content", record.get("content"))
    if content_present:
        lines.append(_render_content(content))
    elif isinstance(record.get("text"), str):
        lines.append(str(record["text"]))
    else:
        raw = json.dumps(record, ensure_ascii=False, indent=2)
        lines.append(
            _details(f"原始记录（第 {line_number} 行）", _code_fence(raw, "json"))
        )
    return "\n\n".join(part for part in lines if part) + "\n"


def _render_content(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        rendered = [_render_block(block) for block in content]
        return "\n\n".join(part for part in rendered if part)
    if isinstance(content, dict):
        return _render_block(content)
    return _code_fence(json.dumps(content, ensure_ascii=False, indent=2), "json")


def _render_block(block: object) -> str:
    if isinstance(block, str):
        return block
    if not isinstance(block, dict):
        return _code_fence(json.dumps(block, ensure_ascii=False, indent=2), "json")
    block_type = str(block.get("type", ""))
    if block_type == "text":
        return str(block.get("text", ""))
    if block_type in {"thinking", "redacted_thinking"}:
        thinking = block.get("thinking") or block.get("data") or ""
        return _details("思考", str(thinking))
    if block_type == "tool_use":
        name = str(block.get("name", "未命名工具"))
        body_parts: list[str] = []
        if block.get("id"):
            body_parts.append(f"工具 ID：`{block['id']}`")
        tool_input = json.dumps(block.get("input"), ensure_ascii=False, indent=2)
        body_parts.append(_code_fence(tool_input, "json"))
        return _details(f"工具调用：{name}", "\n\n".join(body_parts))
    if block_type == "tool_result":
        result = _tool_result_text(block.get("content"))
        if block.get("tool_use_id"):
            result = f"工具调用 ID：`{block['tool_use_id']}`\n\n{result}"
        summary = "工具结果（错误）" if block.get("is_error") else "工具结果"
        return _details(summary, result)
    if block_type == "image":
        source = block.get("source")
        media_type = source.get("media_type", "") if isinstance(source, dict) else ""
        return f"[图片{('：' + str(media_type)) if media_type else ''}]"
    raw = json.dumps(block, ensure_ascii=False, indent=2)
    return _details(f"其他内容：{block_type or '未知'}", _code_fence(raw, "json"))


def _tool_result_text(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text", "")))
            elif isinstance(item, str):
                parts.append(item)
            else:
                parts.append(
                    _code_fence(json.dumps(item, ensure_ascii=False, indent=2), "json")
                )
        return "\n\n".join(parts)
    return _code_fence(json.dumps(content, ensure_ascii=False, indent=2), "json")


def _invalid_record_markdown(line_number: int, raw_text: str) -> str:
    body = f"错误：invalid_json\n\n{_code_fence(raw_text.rstrip(chr(13) + chr(10)))}"
    return _details(f"无法解析的记录（第 {line_number} 行）", body) + "\n"


def _details(summary: str, body: str) -> str:
    return (
        f"<details>\n<summary>{html.escape(summary)}</summary>\n\n{body}\n\n</details>"
    )


def _code_fence(text: str, language: str = "") -> str:
    runs = re.findall(r"`+", text)
    length = max([3, *(len(run) + 1 for run in runs)])
    fence = "`" * length
    return f"{fence}{language}\n{text}\n{fence}"


def _markdown_cell(value: object) -> str:
    return str(value).replace("|", "\\|").replace("\r", " ").replace("\n", "<br>")


def _remove_partial(path: Path) -> None:
    try:
        if os.path.lexists(to_long_path(path)):
            os.unlink(to_long_path(path))
    except OSError:
        logger.warning("清理未完成导出文件失败：%s", path, exc_info=True)


def _backup_target(destination: Path) -> Path:
    if to_long_path(destination).is_dir() or not destination.suffix:
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        return destination / f"projects-backup-{timestamp}.zip"
    return destination


def _collect_project_entries(
    projects: Path,
    cancel: CancelCallback | None,
) -> tuple[list[Path], list[Path]]:
    directories: list[Path] = []
    files: list[Path] = []

    def scan(directory: Path) -> None:
        if cancel is not None and cancel():
            raise ExportCancelled()
        with os.scandir(to_long_path(directory)) as children:
            entries = sorted(children, key=lambda item: item.name)
        for child in entries:
            if cancel is not None and cancel():
                raise ExportCancelled()
            path = logical_path(Path(child.path))
            if child.is_symlink():
                logger.warning("备份不跟随符号链接，已跳过：%s", path)
                continue
            if child.is_dir(follow_symlinks=False):
                directories.append(path)
                scan(path)
            elif child.is_file(follow_symlinks=False):
                files.append(path)
            else:
                logger.warning("备份跳过特殊文件：%s", path)

    scan(projects)
    return directories, files

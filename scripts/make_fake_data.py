from __future__ import annotations

import argparse
import json
import logging
import os
import random
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

logger = logging.getLogger(__name__)


def encode_project(cwd: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "-", cwd)


def iso_time(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def make_record(
    record_type: str, session_id: str, cwd: str, timestamp: datetime, content, **extra
) -> dict:
    record = {
        "type": record_type,
        "sessionId": session_id,
        "cwd": cwd,
        "timestamp": iso_time(timestamp),
        "gitBranch": "main",
        "version": "1.0.0-demo",
        "message": {"role": record_type, "content": content},
    }
    if record_type == "assistant":
        record["message"]["model"] = "claude-sonnet-4-demo"
        record["message"]["usage"] = {"input_tokens": 20, "output_tokens": 30}
    record.update(extra)
    return record


def create_fake_data(
    output: Path, count: int, cwd_style: str, active: int, corrupt: int, seed: int
) -> None:
    if count < 1 or active < 0 or corrupt < 0:
        raise ValueError("count 必须大于 0，active 和 corrupt 不能为负数")
    random.seed(seed)
    output = output.expanduser().resolve()
    projects_dir = output / "projects"
    todos_dir = output / "todos"
    history_dir = output / "file-history"
    for directory in (projects_dir, todos_dir, history_dir):
        directory.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    if cwd_style == "linux":
        cwds = [
            "/home/demo/work/alpha",
            "/home/demo/work/beta.service",
            "/home/demo/work/my_project",
        ]
    else:
        cwds = [r"C:\work\alpha", r"D:\work\beta.service", r"\\server\share\my_project"]
    history_records = []
    for index in range(count):
        session_id = str(uuid.UUID(int=random.getrandbits(128), version=4))
        cwd = cwds[index % len(cwds)]
        project_dir = projects_dir / encode_project(cwd)
        project_dir.mkdir(parents=True, exist_ok=True)
        is_active = index < active
        timestamp = (
            now - timedelta(minutes=index % 3)
            if is_active
            else now - timedelta(days=index + 1, hours=index % 12)
        )
        records: list[dict] = []
        if index % 4 == 0:
            records.append(
                {
                    "type": "summary",
                    "summary": f"示例项目 {cwd} 的会话 {index + 1}",
                    "sessionId": session_id,
                    "cwd": cwd,
                    "timestamp": iso_time(timestamp),
                }
            )
        if index % 17 == 0:
            records.append(
                {
                    "type": "system",
                    "sessionId": session_id,
                    "cwd": cwd,
                    "timestamp": iso_time(timestamp),
                    "content": "empty demo",
                }
            )
        else:
            records.append(
                make_record(
                    "user",
                    session_id,
                    cwd,
                    timestamp,
                    "<command-name>/clear</command-name>",
                )
            )
            records.append(
                make_record(
                    "user",
                    session_id,
                    cwd,
                    timestamp + timedelta(seconds=1),
                    f"请检查演示问题 {index + 1}，并给出修改建议。",
                )
            )
            records.append(
                make_record(
                    "assistant",
                    session_id,
                    cwd,
                    timestamp + timedelta(seconds=2),
                    [
                        {"type": "thinking", "thinking": "先分析演示上下文。"},
                        {"type": "text", "text": "我会先查看相关实现。"},
                        {
                            "type": "tool_use",
                            "name": "Read",
                            "input": {"file_path": "demo.py"},
                        },
                    ],
                )
            )
            records.append(
                make_record(
                    "user",
                    session_id,
                    cwd,
                    timestamp + timedelta(seconds=3),
                    [{"type": "tool_result", "content": "demo file"}],
                    isSidechain=index % 9 == 0,
                )
            )
            records.append(
                make_record(
                    "assistant",
                    session_id,
                    cwd,
                    timestamp + timedelta(seconds=4),
                    "这是用于演示的回复，不包含真实数据。",
                )
            )
        path = project_dir / f"{session_id}.jsonl"
        with path.open("w", encoding="utf-8", newline="\n") as stream:
            if index < corrupt:
                stream.write("{this is a damaged json line\n")
            for record in records:
                stream.write(json.dumps(record, ensure_ascii=False) + "\n")
            if index < corrupt:
                stream.write('{"type":"user","broken":')
        modified = timestamp + timedelta(seconds=4)
        os.utime(path, (modified.timestamp(), modified.timestamp()))
        if index % 6 == 0:
            sidechain_dir = project_dir / session_id
            sidechain_dir.mkdir(exist_ok=True)
            (sidechain_dir / "agent.jsonl").write_text(
                json.dumps(records[-1], ensure_ascii=False) + "\n", encoding="utf-8"
            )
        if index % 3 == 0:
            (todos_dir / f"{session_id}.json").write_text(
                json.dumps(
                    [{"content": "演示待办", "status": "pending"}], ensure_ascii=False
                ),
                encoding="utf-8",
            )
        if index % 5 == 0:
            snapshot = history_dir / session_id
            snapshot.mkdir(exist_ok=True)
            (snapshot / "before.txt").write_text(
                "fake snapshot\n", encoding="utf-8", newline="\n"
            )
        history_records.append(
            {
                "display": f"演示提示词 {index + 1}",
                "timestamp": int(timestamp.timestamp() * 1000),
                "project": cwd,
            }
        )
    for index in range(3):
        orphan_id = str(uuid.UUID(int=random.getrandbits(128), version=4))
        (todos_dir / f"{orphan_id}.json").write_text("[]\n", encoding="utf-8")
    with (output / "history.jsonl").open("w", encoding="utf-8", newline="\n") as stream:
        for record in history_records:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")
        stream.write("无法解析的原始历史行\n")
    logger.info("已生成 %s 个假会话：%s", count, output)
    logger.info(
        "其中活跃 %s 个、损坏 %s 个；不会覆盖或删除已有会话。",
        min(active, count),
        min(corrupt, count),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成 Claude Session Keeper 演示数据")
    parser.add_argument(
        "output", type=Path, help="假数据根目录，例如 tests\\tmp\\fake-claude"
    )
    parser.add_argument("--count", type=int, default=50, help="会话数量")
    parser.add_argument("--cwd-style", choices=("linux", "windows"), default="linux")
    parser.add_argument("--active", type=int, default=2, help="最近修改的活跃会话数量")
    parser.add_argument("--corrupt", type=int, default=1, help="包含损坏行的会话数量")
    parser.add_argument("--seed", type=int, default=20261204)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    create_fake_data(
        args.output, args.count, args.cwd_style, args.active, args.corrupt, args.seed
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

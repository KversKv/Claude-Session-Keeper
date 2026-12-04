from __future__ import annotations

import json
import re
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


@pytest.fixture
def session_file_factory():
    def create(
        root: Path,
        session_id: str | None = None,
        cwd: str = "/home/demo/work/alpha",
        text: str = "请分析这个测试会话",
        corrupt: bool = False,
        timestamp: datetime | None = None,
    ) -> Path:
        identifier = session_id or str(uuid.uuid4())
        encoded = re.sub(r"[^A-Za-z0-9]", "-", cwd)
        project = root / "projects" / encoded
        project.mkdir(parents=True, exist_ok=True)
        moment = timestamp or datetime.now(timezone.utc)
        records = [
            {
                "type": "user",
                "sessionId": identifier,
                "cwd": cwd,
                "timestamp": moment.isoformat().replace("+00:00", "Z"),
                "gitBranch": "main",
                "version": "test",
                "message": {"role": "user", "content": text},
            },
            {
                "type": "assistant",
                "sessionId": identifier,
                "cwd": cwd,
                "timestamp": (moment + timedelta(seconds=1))
                .isoformat()
                .replace("+00:00", "Z"),
                "message": {
                    "role": "assistant",
                    "model": "claude-test",
                    "content": [
                        {"type": "text", "text": "测试回复"},
                        {"type": "tool_use", "name": "Read", "input": {"path": "a.py"}},
                    ],
                },
            },
        ]
        path = project / f"{identifier}.jsonl"
        with path.open("w", encoding="utf-8", newline="\n") as stream:
            if corrupt:
                stream.write("{broken json\n")
            for record in records:
                stream.write(json.dumps(record, ensure_ascii=False) + "\n")
        return path

    return create

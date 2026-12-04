from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any


def datetime_to_text(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def datetime_from_text(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.astimezone() if parsed.tzinfo is None else parsed
    except ValueError:
        return None


@dataclass(slots=True)
class Profile:
    name: str
    root: str
    profile_id: str = ""
    path_type: str = "unknown"
    read_only: bool = False
    active_minutes: int = 5
    clock_offset: float | None = None
    last_scan: str | None = None
    poll_interval: int = 60
    deep_scan: bool = False
    full_text_search: bool = False
    trash_retention_days: int = 30
    override_settings: bool = False

    def __post_init__(self) -> None:
        if not self.profile_id:
            from uuid import uuid4

            self.profile_id = uuid4().hex

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Profile:
        fields = cls.__dataclass_fields__
        values = {key: data[key] for key in fields if key in data}
        return cls(**values)


@dataclass(slots=True)
class Session:
    session_id: str
    file_path: str
    project_dir: str
    cwd: str = ""
    title: str = "(无标题)"
    first_message: str = ""
    created_at: datetime | None = None
    last_active: datetime | None = None
    size: int = 0
    file_size: int = 0
    user_messages: int = 0
    assistant_messages: int = 0
    tool_calls: int = 0
    models: set[str] = field(default_factory=set)
    git_branch: str = ""
    version: str = ""
    has_sidechain: bool = False
    todo_count: int = 0
    error_lines: int = 0
    active: bool = False
    read_failed: bool = False
    read_error: str = ""
    mtime: float = 0.0
    deep_scanned: bool = False

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["created_at"] = datetime_to_text(self.created_at)
        data["last_active"] = datetime_to_text(self.last_active)
        data["models"] = sorted(self.models)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Session:
        values = dict(data)
        values["created_at"] = datetime_from_text(values.get("created_at"))
        values["last_active"] = datetime_from_text(values.get("last_active"))
        values["models"] = set(values.get("models", []))
        fields = cls.__dataclass_fields__
        return cls(**{key: value for key, value in values.items() if key in fields})


@dataclass(slots=True)
class Project:
    cwd: str
    display_name: str
    session_count: int = 0
    total_size: int = 0


@dataclass(slots=True)
class ProbeCheck:
    status: str
    label: str
    detail: str = ""


@dataclass(slots=True)
class ProbeResult:
    root: str
    exists: bool
    readable: bool
    has_projects: bool
    has_jsonl: bool
    writable: bool
    read_only: bool
    path_type: str
    clock_offset: float | None
    clock_source: str
    checks: list[ProbeCheck] = field(default_factory=list)
    vscode_cache: bool = False


@dataclass(slots=True)
class ScanResult:
    sessions: list[Session]
    projects: list[Project]
    errors: list[str] = field(default_factory=list)
    trash_size: int = 0


@dataclass(slots=True)
class PreviewMessage:
    role: str
    texts: list[str] = field(default_factory=list)
    tools: list[str] = field(default_factory=list)
    thinking: list[str] = field(default_factory=list)
    timestamp: datetime | None = None
    model: str = ""
    image_count: int = 0
    sidechain: bool = False


@dataclass(slots=True)
class MessagePage:
    messages: list[PreviewMessage]
    next_offset: int
    has_more: bool


@dataclass(slots=True)
class TrashEntry:
    path: str
    session_id: str
    title: str
    cwd: str
    deleted_at: datetime | None
    size: int = 0
    manifest_path: str = ""


@dataclass(slots=True)
class CleanupItem:
    key: str
    session_id: str
    title: str
    cwd: str
    reason: str
    size: int
    paths: list[str]


@dataclass(slots=True)
class CleanupPlan:
    items: list[CleanupItem] = field(default_factory=list)

    @property
    def total_size(self) -> int:
        return sum(item.size for item in self.items)

    @property
    def file_count(self) -> int:
        return sum(len(item.paths) for item in self.items)


@dataclass(slots=True)
class HistoryResult:
    removed: int
    retained: int
    backup_path: str

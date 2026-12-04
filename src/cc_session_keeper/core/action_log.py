from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime
from pathlib import Path

_ACTION_LOGGER_NAME = "cc_session_keeper.actions"
_handler_lock = threading.Lock()


def action_log_path() -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        base_path = Path(base) if base else Path.home() / "AppData" / "Local"
    else:
        base_path = Path.home() / ".cache"
    return base_path / "cc-session-keeper" / "actions.log"


def log_action(profile_name: str, root: str, action: str, details: str = "") -> None:
    path = action_log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "time": datetime.now().astimezone().isoformat(),
        "profile": profile_name,
        "root": root,
        "action": action,
        "details": details,
    }
    message = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
    with _handler_lock:
        action_logger = logging.getLogger(_ACTION_LOGGER_NAME)
        action_logger.setLevel(logging.INFO)
        action_logger.propagate = False
        expected = str(path.resolve())
        matching_handler: logging.FileHandler | None = None
        for handler in list(action_logger.handlers):
            if isinstance(handler, logging.FileHandler) and os.path.normcase(
                os.path.abspath(handler.baseFilename)
            ) == os.path.normcase(expected):
                if matching_handler is None:
                    matching_handler = handler
                    continue
            action_logger.removeHandler(handler)
            handler.close()
        if matching_handler is None:
            matching_handler = logging.FileHandler(path, encoding="utf-8", delay=True)
            matching_handler.setFormatter(logging.Formatter("%(message)s"))
            action_logger.addHandler(matching_handler)
        action_logger.info(message)

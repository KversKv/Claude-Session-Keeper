from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QRunnable, Signal, Slot

logger = logging.getLogger(__name__)


class WorkerSignals(QObject):
    finished = Signal(object)
    error = Signal(object)
    progress = Signal(int, int)
    cancelled = Signal()


class Worker(QRunnable):
    def __init__(
        self,
        function: Callable[..., Any],
        *args: Any,
        with_callbacks: bool = False,
        **kwargs: Any,
    ) -> None:
        super().__init__()
        self.function = function
        self.args = args
        self.kwargs = kwargs
        self.with_callbacks = with_callbacks
        self.signals = WorkerSignals()
        self.cancel_event = threading.Event()
        self.setAutoDelete(True)

    def cancel(self) -> None:
        self.cancel_event.set()

    @Slot()
    def run(self) -> None:
        kwargs = dict(self.kwargs)
        if self.with_callbacks:
            kwargs["progress"] = self.signals.progress.emit
            kwargs["cancel"] = self.cancel_event.is_set
        try:
            result = self.function(*self.args, **kwargs)
        except Exception as exc:
            if self.cancel_event.is_set() or exc.__class__.__name__.endswith(
                "Cancelled"
            ):
                self.signals.cancelled.emit()
            else:
                logger.error("后台任务失败", exc_info=True)
                self.signals.error.emit(exc)
            return
        if self.cancel_event.is_set():
            self.signals.cancelled.emit()
        else:
            self.signals.finished.emit(result)

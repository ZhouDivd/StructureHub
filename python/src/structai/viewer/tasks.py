"""Cancelable background-task controller for the Qt workbench.

A single :class:`TaskController` owns the worker lifecycle: it allows at most
``max_workers`` concurrent tasks, exposes a busy flag so the UI can disable
action buttons (no double-submit), hands every task a :class:`CancelToken`, and
can shut down deterministically instead of calling the useless
``QThread.quit()`` on a blocking worker.
"""

from __future__ import annotations

import inspect
import threading
from dataclasses import dataclass, field
from typing import Any, Callable

from PySide6.QtCore import QObject, Signal

from structai.viewer.workbench import BackgroundTaskWorker


class TaskCancelled(RuntimeError):
    """Raised inside a task when the user asked for cancellation."""


class CancelToken:
    """Cooperative, thread-safe cancellation flag passed to task callables."""

    def __init__(self) -> None:
        self._event = threading.Event()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def cancel(self) -> None:
        self._event.set()

    def raise_if_cancelled(self) -> None:
        """Abort the task body if cancellation has been requested."""
        if self._event.is_set():
            raise TaskCancelled("任务已被用户取消")


def _accepts_token(fn: Callable[..., Any]) -> bool:
    """Return ``True`` when ``fn`` declares a ``token`` parameter."""
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):  # pragma: no cover - builtins/partials
        return False
    if "token" in params:
        return True
    return any(p.kind is inspect.Parameter.VAR_POSITIONAL for p in params.values())


@dataclass
class TaskHandle:
    """Book-keeping record for one submitted task."""

    label: str
    token: CancelToken
    worker: BackgroundTaskWorker
    on_success: Callable[[Any], None] | None = None
    on_failure: Callable[[str], None] | None = None
    on_cancel: Callable[[], None] | None = None
    finished: bool = field(default=False)


class TaskController(QObject):
    """Owns background workers, exposes busy state and cancellation."""

    busyChanged = Signal(bool)
    taskStarted = Signal(str)
    taskSucceeded = Signal(str)
    taskFailed = Signal(str, str)
    taskCancelled = Signal(str)
    taskRejected = Signal(str)

    def __init__(self, parent: QObject | None = None, *, max_workers: int = 1) -> None:
        super().__init__(parent)
        self.max_workers = max(1, int(max_workers))
        self._handles: list[TaskHandle] = []
        self._busy = False

    # ------------------------------------------------------------------
    # State
    # ------------------------------------------------------------------
    @property
    def busy(self) -> bool:
        return self._busy

    @property
    def is_busy(self) -> bool:
        return self._busy

    @property
    def current_label(self) -> str | None:
        for handle in self._handles:
            if not handle.finished:
                return handle.label
        return None

    @property
    def active_workers(self) -> list[BackgroundTaskWorker]:
        return [h.worker for h in self._handles if not h.finished]

    def _set_busy(self, value: bool) -> None:
        if value != self._busy:
            self._busy = value
            self.busyChanged.emit(value)

    # ------------------------------------------------------------------
    # Submission
    # ------------------------------------------------------------------
    def submit(
        self,
        label: str,
        fn: Callable[..., Any],
        on_success: Callable[[Any], None] | None = None,
        on_failure: Callable[[str], None] | None = None,
        on_cancel: Callable[[], None] | None = None,
    ) -> bool:
        """Start ``fn`` in a worker thread; returns ``False`` if the pool is busy."""
        running = [h for h in self._handles if not h.finished]
        if len(running) >= self.max_workers:
            self.taskRejected.emit(label)
            return False

        token = CancelToken()
        call = (lambda: fn(token)) if _accepts_token(fn) else (lambda: fn())
        worker = BackgroundTaskWorker(call, self)
        handle = TaskHandle(
            label=label,
            token=token,
            worker=worker,
            on_success=on_success,
            on_failure=on_failure,
            on_cancel=on_cancel,
        )
        self._handles.append(handle)

        worker.succeeded.connect(lambda result, h=handle: self._on_succeeded(h, result))
        worker.failed.connect(lambda err, h=handle: self._on_failed(h, err))
        self._set_busy(True)
        self.taskStarted.emit(label)
        worker.start()
        return True

    # ------------------------------------------------------------------
    # Worker callbacks (GUI thread)
    # ------------------------------------------------------------------
    def _retire(self, handle: TaskHandle) -> None:
        handle.finished = True
        if handle in self._handles:
            self._handles.remove(handle)
        handle.worker.deleteLater()
        self._set_busy(any(not h.finished for h in self._handles))

    def _on_succeeded(self, handle: TaskHandle, result: Any) -> None:
        cancelled = handle.token.cancelled
        try:
            if handle.on_success is not None:
                handle.on_success(result)
        finally:
            if cancelled:
                self.taskCancelled.emit(handle.label)
                if handle.on_cancel is not None:
                    handle.on_cancel()
            else:
                self.taskSucceeded.emit(handle.label)
            self._retire(handle)

    def _on_failed(self, handle: TaskHandle, error: str) -> None:
        try:
            if handle.on_failure is not None:
                handle.on_failure(error)
            if handle.token.cancelled:
                self.taskCancelled.emit(handle.label)
                if handle.on_cancel is not None:
                    handle.on_cancel()
            else:
                self.taskFailed.emit(handle.label, error)
        finally:
            self._retire(handle)

    # ------------------------------------------------------------------
    # Cancellation / shutdown
    # ------------------------------------------------------------------
    def cancel_current(self) -> bool:
        """Request cancellation of every running task (cooperative)."""
        targets = [h for h in self._handles if not h.finished]
        if not targets:
            return False
        for handle in targets:
            handle.token.cancel()
            handle.worker.requestInterruption()
        return True

    def shutdown(self, timeout_ms: int = 5000) -> bool:
        """Cancel and wait for all workers; returns ``True`` when everything stopped.

        Blocking solver subprocesses cannot be killed safely, so a timeout
        returns ``False`` and leaves the caller to decide (prompt the user)
        rather than silently destroying the window.
        """
        targets = [h for h in self._handles if not h.finished]
        if not targets:
            return True
        for handle in targets:
            handle.token.cancel()
            handle.worker.requestInterruption()

        budget = max(0, int(timeout_ms))
        stopped = True
        for handle in targets:
            if handle.worker.isRunning():
                if not handle.worker.wait(budget):
                    stopped = False
                else:
                    budget = max(1, budget // 2)
        return stopped

    def clear(self) -> None:
        """Drop finished handles (test helper)."""
        self._handles = [h for h in self._handles if not h.finished]
        self._set_busy(False)


__all__ = [
    "CancelToken",
    "TaskCancelled",
    "TaskController",
    "TaskHandle",
]

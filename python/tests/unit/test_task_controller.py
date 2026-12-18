"""Tests for the cancelable background-task controller used by the workbench."""

from __future__ import annotations

import time

from PySide6.QtWidgets import QApplication

from structai.viewer.tasks import TaskCancelled, TaskController


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


def _spin(app: QApplication, seconds: float = 1.0) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.002)


def test_submit_runs_and_reports_result() -> None:
    app = _ensure_qapp()
    controller = TaskController()
    results: list[object] = []
    busy_states: list[bool] = []
    controller.busyChanged.connect(busy_states.append)

    assert controller.submit("fast", lambda: 42, results.append) is True
    _spin(app)

    assert results == [42]
    assert controller.busy is False
    assert busy_states == [True, False]


def test_second_submit_rejected_while_busy() -> None:
    app = _ensure_qapp()
    controller = TaskController()
    rejections: list[str] = []
    controller.taskRejected.connect(rejections.append)

    def _slow(token) -> str:
        for _ in range(50):
            token.raise_if_cancelled()
            time.sleep(0.01)
        return "done"

    assert controller.submit("slow", _slow) is True
    assert controller.submit("second", lambda: 1) is False
    assert rejections == ["second"]
    assert controller.busy is True
    assert controller.current_label == "slow"

    assert controller.shutdown(2000) is True
    _spin(app, 0.3)
    assert controller.busy is False


def test_cancel_token_stops_task() -> None:
    app = _ensure_qapp()
    controller = TaskController()
    cancelled: list[str] = []

    def _slow(token) -> str:
        for _ in range(200):
            token.raise_if_cancelled()
            time.sleep(0.01)
        return "finished"

    controller.submit("slow", _slow, on_cancel=lambda: cancelled.append("cb"))
    controller.taskCancelled.connect(cancelled.append)
    assert controller.cancel_current() is True
    _spin(app, 1.5)

    assert "cb" in cancelled
    assert "slow" in cancelled
    assert controller.busy is False


def test_shutdown_reports_unstoppable_blocking_task() -> None:
    app = _ensure_qapp()
    controller = TaskController()
    started = []

    def _blocking() -> str:
        started.append("yes")
        time.sleep(0.4)
        return "done"

    assert controller.submit("blocking", _blocking) is True
    _spin(app, 0.1)
    assert started
    assert controller.shutdown(50) is False
    assert controller.current_label == "blocking"
    assert controller.shutdown(2000) is True
    _spin(app, 0.2)


def test_cancel_without_task_returns_false() -> None:
    controller = TaskController()
    assert controller.cancel_current() is False
    assert controller.shutdown(10) is True


def test_token_raise_only_when_cancelled() -> None:
    from structai.viewer.tasks import CancelToken

    token = CancelToken()
    token.raise_if_cancelled()  # no-op
    token.cancel()
    assert token.cancelled is True
    try:
        token.raise_if_cancelled()
    except TaskCancelled:
        pass
    else:  # pragma: no cover - defensive
        raise AssertionError("expected TaskCancelled")


def test_task_controller_exposes_busy_and_is_busy_and_copilot_host_trigger() -> None:
    from types import SimpleNamespace

    from structai.viewer.actions.copilot_host import _ViewerCopilotHost

    controller = TaskController()
    assert controller.busy is False
    assert controller.is_busy is False

    called: list[str] = []
    dummy_win = SimpleNamespace(
        _model=object(),
        _tasks=controller,
        _on_run_etabs_clicked=lambda: called.append("etabs"),
        _on_run_abaqus_clicked=lambda **kw: called.append("abaqus"),
    )
    host = _ViewerCopilotHost(dummy_win)
    msg = host.trigger_etabs_solve()
    assert called == ["etabs"]
    assert "ETABS 22" in msg

    controller._busy = True
    controller._label = "ETABS"
    assert controller.is_busy is True
    assert "已有后台任务在运行" in host.trigger_etabs_solve()
    assert "已有后台任务在运行" in host.trigger_abaqus_solve()
    assert "已有后台任务在运行" in host.trigger_report_build()

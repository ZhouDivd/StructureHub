"""Optional IPC bridge polling and event emission for ``StructAIViewerWindow``."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QTimer

from structai.usm import load_usm
from structai.viewer.state import ViewerFilter


def _import_optional(module_name: str) -> Any | None:
    try:
        return __import__(module_name, fromlist=["*"])
    except ImportError:
        return None


class IpcActionsMixin:
    """Mixin providing optional bidirectional viewer IPC bridge integration."""

    def _init_ipc(self) -> None:
        ipc_mod = _import_optional("structai.viewer.ipc")
        if ipc_mod is None or not hasattr(ipc_mod, "ViewerIpcBridge"):
            return
        try:
            self._ipc_bridge = ipc_mod.ViewerIpcBridge()
            start_fn = getattr(self._ipc_bridge, "start", None)
            if callable(start_fn):
                start_fn()
        except Exception:
            self._ipc_bridge = None
            return

        self._ipc_timer = QTimer(self)
        self._ipc_timer.setInterval(100)
        self._ipc_timer.timeout.connect(self._poll_ipc_commands)
        self._ipc_timer.start()

    def _poll_ipc_commands(self) -> None:
        if self._ipc_bridge is None:
            return
        for method_name in ("drain_commands", "poll_commands", "pop_commands"):
            fn = getattr(self._ipc_bridge, method_name, None)
            if callable(fn):
                for cmd in fn() or ():
                    self._apply_ipc_command(cmd)
                return

        for method_name in ("pop_command", "poll", "receive"):
            fn = getattr(self._ipc_bridge, method_name, None)
            if callable(fn):
                cmd = fn()
                if cmd is not None:
                    self._apply_ipc_command(cmd)
                return

    def _apply_ipc_command(self, cmd: Any) -> None:
        action = getattr(cmd, "action", getattr(cmd, "command", ""))
        payload = getattr(cmd, "payload", {}) or {}
        if action == "set_mode" and "mode" in payload:
            self.set_mode(payload["mode"])
        elif action == "set_case" and "case_name" in payload:
            self.set_case(str(payload["case_name"]))
        elif action == "set_camera" and "preset" in payload:
            self.set_camera(payload["preset"])
        elif action == "set_filter":
            self.set_filter(ViewerFilter.model_validate(payload))
        elif action == "screenshot" and "output_path" in payload:
            self.export_screenshot(payload["output_path"])
        elif action == "reload_model" and "usm_path" in payload:
            preserve_camera = bool(payload.get("preserve_camera", True))
            plotter = getattr(self, "plotter", None)
            cam_pos = (
                getattr(plotter, "camera_position", None)
                if preserve_camera and plotter is not None
                else None
            )
            loaded = load_usm(payload["usm_path"])
            self.load_model(
                loaded,
                path=payload["usm_path"],
                reset_filter=bool(payload.get("reset_filter", False)),
            )
            if preserve_camera and cam_pos is not None and plotter is not None:
                try:
                    plotter.camera_position = cam_pos
                except Exception:
                    pass

    def _publish_ipc_event(self, evt: Any) -> None:
        if self._ipc_bridge is None:
            return
        for method_name in ("publish", "emit", "send_event"):
            fn = getattr(self._ipc_bridge, method_name, None)
            if callable(fn):
                try:
                    fn(evt)
                except Exception:
                    pass
                return

    def _emit_ipc_state(self) -> None:
        if self._ipc_bridge is None:
            return
        ipc_mod = _import_optional("structai.viewer.ipc")
        if ipc_mod is None or not hasattr(ipc_mod, "ViewerEvent"):
            return
        self._publish_ipc_event(
            ipc_mod.ViewerEvent(
                event_type="scene_updated",
                payload={
                    "mode": self._options.mode.value,
                    "case_name": self._options.case_name,
                },
            )
        )


__all__ = ["IpcActionsMixin"]

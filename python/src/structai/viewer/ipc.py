"""Localhost TCP line-delimited JSON IPC bridge for the StructAI 3D viewer."""

from __future__ import annotations

import socket
import threading
from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel, Field


class ViewerCommand(BaseModel):
    """Inbound command received by the viewer IPC bridge."""

    action: Literal[
        "highlight",
        "set_mode",
        "set_case",
        "set_camera",
        "focus_object",
        "export_png",
        "ping",
    ]
    payload: dict[str, Any] = Field(default_factory=dict)


class ViewerEvent(BaseModel):
    """Outbound event emitted by the viewer IPC bridge."""

    event: str
    payload: dict[str, Any] = Field(default_factory=dict)


def parse_viewer_command(raw: str) -> ViewerCommand:
    """Parse a single line-delimited JSON string into a ``ViewerCommand``."""
    return ViewerCommand.model_validate_json(raw.strip())


def serialize_viewer_event(evt: ViewerEvent) -> str:
    """Serialize a ``ViewerEvent`` into a single-line JSON string."""
    return evt.model_dump_json()


class ViewerIpcBridge:
    """Threaded localhost TCP line-delimited JSON server for viewer control."""

    def __init__(self, host: str = "127.0.0.1", port: int = 0) -> None:
        self.host = host
        self.port = port
        self._bound_port = 0
        self._server_sock: socket.socket | None = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._clients: list[socket.socket] = []
        self._threads: list[threading.Thread] = []
        self._accept_thread: threading.Thread | None = None
        self._handlers: list[Callable[[ViewerCommand], dict[str, Any] | None]] = []

    @property
    def bound_port(self) -> int:
        """Return the active bound port (or ``0`` if not started)."""
        return self._bound_port

    def register_handler(self, fn: Callable[[ViewerCommand], dict[str, Any] | None]) -> None:
        """Register a callback invoked when a valid ``ViewerCommand`` arrives."""
        with self._lock:
            self._handlers.append(fn)

    def start(self) -> int:
        """Start listening on ``host:port`` and return the bound TCP port."""
        with self._lock:
            if self._server_sock is not None:
                return self._bound_port

            self._stop_event.clear()
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv.bind((self.host, self.port))
            srv.listen(8)
            srv.settimeout(0.2)
            self._server_sock = srv
            self._bound_port = int(srv.getsockname()[1])

            accept_thread = threading.Thread(
                target=self._accept_loop,
                name=f"structai-viewer-ipc-{self._bound_port}",
                daemon=True,
            )
            self._accept_thread = accept_thread
            accept_thread.start()
            return self._bound_port

    def stop(self) -> None:
        """Shut down the TCP server and disconnect all clients cleanly."""
        self._stop_event.set()
        with self._lock:
            srv = self._server_sock
            self._server_sock = None
            clients = list(self._clients)
            self._clients.clear()
            accept_thread = self._accept_thread
            self._accept_thread = None
            threads = list(self._threads)
            self._threads.clear()

        if srv is not None:
            try:
                srv.close()
            except OSError:
                pass

        for conn in clients:
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                conn.close()
            except OSError:
                pass

        current = threading.current_thread()
        if accept_thread is not None and accept_thread is not current:
            accept_thread.join(timeout=1.5)
        for th in threads:
            if th is not current:
                th.join(timeout=1.5)
        self._bound_port = 0

    def broadcast(self, evt: ViewerEvent) -> None:
        """Send a ``ViewerEvent`` line to all currently connected clients."""
        wire = (serialize_viewer_event(evt) + "\n").encode("utf-8")
        dead: list[socket.socket] = []
        with self._lock:
            clients = list(self._clients)
        for conn in clients:
            try:
                conn.sendall(wire)
            except OSError:
                dead.append(conn)
        if dead:
            self._remove_clients(dead)

    def _remove_clients(self, conns: list[socket.socket]) -> None:
        with self._lock:
            for conn in conns:
                if conn in self._clients:
                    self._clients.remove(conn)
                try:
                    conn.close()
                except OSError:
                    pass

    def _accept_loop(self) -> None:
        while not self._stop_event.is_set():
            srv = self._server_sock
            if srv is None:
                break
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break

            conn.settimeout(0.2)
            with self._lock:
                self._clients.append(conn)
                th = threading.Thread(
                    target=self._client_loop,
                    args=(conn,),
                    name=f"structai-viewer-ipc-client-{self._bound_port}",
                    daemon=True,
                )
                self._threads = [t for t in self._threads if t.is_alive()]
                self._threads.append(th)
                th.start()

    def _dispatch_command(self, cmd: ViewerCommand) -> ViewerEvent:
        with self._lock:
            handlers = list(self._handlers)

        result_payload: dict[str, Any] = {"action": cmd.action}
        for fn in handlers:
            out = fn(cmd)
            if out is not None:
                result_payload.update(out)

        event_name = "pong" if cmd.action == "ping" else "ack"
        return ViewerEvent(event=event_name, payload=result_payload)

    def _client_loop(self, conn: socket.socket) -> None:
        buffer = ""
        try:
            while not self._stop_event.is_set():
                try:
                    chunk = conn.recv(4096)
                except socket.timeout:
                    continue
                except OSError:
                    break

                if not chunk:
                    break

                buffer += chunk.decode("utf-8", errors="replace")
                while "\n" in buffer:
                    line, buffer = buffer.split("\n", 1)
                    stripped = line.strip()
                    if not stripped:
                        continue
                    try:
                        cmd = parse_viewer_command(stripped)
                        response = self._dispatch_command(cmd)
                    except Exception as exc:
                        response = ViewerEvent(
                            event="error",
                            payload={"message": str(exc)},
                        )
                    wire = (serialize_viewer_event(response) + "\n").encode("utf-8")
                    try:
                        conn.sendall(wire)
                    except OSError:
                        return
        finally:
            self._remove_clients([conn])

    def __enter__(self) -> ViewerIpcBridge:
        self.start()
        return self

    def __exit__(self, *_: Any) -> None:
        self.stop()


__all__ = [
    "ViewerCommand",
    "ViewerEvent",
    "ViewerIpcBridge",
    "parse_viewer_command",
    "serialize_viewer_event",
]

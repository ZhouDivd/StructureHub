"""Lazy stdio MCP client bridge to Rhino 9 (rhino-ai / rhino-mcp-router)."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from typing import Any

import anyio
import mcp.client.stdio as _mcp_stdio
from mcp import ClientSession, StdioServerParameters


class RhinoBridgeError(RuntimeError):
    """Raised when Rhino 9 MCP is unavailable or a tool invocation fails."""


def discover_rhino_mcp_server() -> tuple[str, list[str], dict[str, str]] | None:
    """Locate Rhino 9 MCP server command, args, and environment variables."""
    env_exe = os.environ.get("RHINO_MCP_ROUTER_EXE", "").strip()
    if env_exe and Path(env_exe).is_file():
        return (env_exe, [], {})

    plugin_cfg = Path.home() / ".gemini" / "config" / "plugins" / "rhino-ai" / "mcp_config.json"
    if plugin_cfg.is_file():
        try:
            raw = json.loads(plugin_cfg.read_text(encoding="utf-8"))
            rhino_entry = (raw.get("mcpServers") or {}).get("rhino") or {}
            cmd = str(rhino_entry.get("command") or "").strip()
            if cmd and Path(cmd).is_file():
                args = [str(a) for a in (rhino_entry.get("args") or [])]
                env = {str(k): str(v) for k, v in (rhino_entry.get("env") or {}).items()}
                return (cmd, args, env)
        except Exception:
            pass

    appdata = os.environ.get("APPDATA", "").strip()
    if appdata:
        default_exe = Path(appdata) / "McNeel" / "Rhinoceros" / "ai" / "bin" / "rhino-mcp-router.exe"
        if default_exe.is_file():
            return (str(default_exe), [], {"RHINO_MCP_DEFAULT_VERSION": "9"})

    return None


def _extract_mcp_result(result: Any) -> dict[str, Any]:
    """Normalize an MCP CallToolResult into a JSON-friendly dictionary."""
    is_error = bool(getattr(result, "isError", False))
    structured = getattr(result, "structuredContent", None)
    text_parts: list[str] = []
    for item in getattr(result, "content", None) or ():
        txt = getattr(item, "text", None)
        if isinstance(txt, str) and txt:
            text_parts.append(txt)
    joined = "\n".join(text_parts).strip()

    parsed: Any = structured
    if parsed is None and joined:
        try:
            parsed = json.loads(joined)
        except ValueError:
            parsed = None

    return {
        "ok": not is_error,
        "text": joined,
        "data": parsed if isinstance(parsed, dict) else ({"value": parsed} if parsed is not None else {}),
    }


@asynccontextmanager
async def _open_stdio_without_job_lock(
    server: StdioServerParameters,
) -> AsyncIterator[tuple[Any, Any]]:
    """Open stdio MCP transport without mcp's non-breakaway Windows Job Object.

    ``mcp.client.stdio.stdio_client`` assigns child processes on Windows to a
    Job Object without ``JOB_OBJECT_LIMIT_BREAKAWAY_OK``, causing
    ``rhino-mcp-router.exe`` to fail with Win32 error 5 when spawning Rhino.exe.
    """
    read_stream_writer, read_stream = anyio.create_memory_object_stream(0)
    write_stream, write_stream_reader = anyio.create_memory_object_stream(0)

    creationflags = 0
    if sys.platform == "win32":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    process = await anyio.open_process(
        [server.command, *server.args],
        env=server.env,
        creationflags=creationflags,
        stderr=sys.stderr,
        cwd=server.cwd,
    )

    async def _stdout_reader() -> None:
        assert process.stdout is not None
        try:
            async with read_stream_writer:
                buf = ""
                async for chunk in _mcp_stdio.TextReceiveStream(
                    process.stdout,
                    encoding=server.encoding,
                    errors=server.encoding_error_handler,
                ):
                    lines = (buf + chunk).split("\n")
                    buf = lines.pop()
                    for line in lines:
                        if not line.strip():
                            continue
                        try:
                            msg = _mcp_stdio.types.JSONRPCMessage.model_validate_json(line)
                        except Exception as exc:
                            await read_stream_writer.send(exc)
                            continue
                        await read_stream_writer.send(_mcp_stdio.SessionMessage(msg))
        except anyio.ClosedResourceError:
            await anyio.lowlevel.checkpoint()

    async def _stdin_writer() -> None:
        assert process.stdin is not None
        try:
            async with write_stream_reader:
                async for session_msg in write_stream_reader:
                    raw = session_msg.message.model_dump_json(by_alias=True, exclude_none=True)
                    await process.stdin.send(
                        (raw + "\n").encode(
                            encoding=server.encoding,
                            errors=server.encoding_error_handler,
                        )
                    )
        except anyio.ClosedResourceError:
            await anyio.lowlevel.checkpoint()

    async with anyio.create_task_group() as tg, process:
        tg.start_soon(_stdout_reader)
        tg.start_soon(_stdin_writer)
        try:
            yield read_stream, write_stream
        finally:
            if process.stdin is not None:
                try:
                    await process.stdin.aclose()
                except Exception:
                    pass
            try:
                with anyio.fail_after(2.0):
                    await process.wait()
            except TimeoutError:
                try:
                    process.terminate()
                except Exception:
                    pass
            except ProcessLookupError:
                pass
            await read_stream.aclose()
            await write_stream.aclose()
            await read_stream_writer.aclose()
            await write_stream_reader.aclose()


class RhinoMcpBridge:
    """Thread-safe lazy stdio MCP client communicating with Rhino 9."""

    def __init__(
        self,
        server_spec: tuple[str, list[str], dict[str, str]] | None = None,
    ) -> None:
        self._explicit_spec = server_spec
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._exit_stack: AsyncExitStack | None = None
        self._session: ClientSession | None = None

    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        if self._loop is not None and self._thread is not None and self._thread.is_alive():
            return self._loop

        ready = threading.Event()
        holder: dict[str, asyncio.AbstractEventLoop] = {}

        def _run_loop() -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            holder["loop"] = loop
            ready.set()
            loop.run_forever()
            loop.close()

        thread = threading.Thread(
            target=_run_loop,
            name="structai-rhino-mcp-loop",
            daemon=True,
        )
        thread.start()
        ready.wait(timeout=5.0)
        if "loop" not in holder:
            raise RhinoBridgeError("无法启动 Rhino MCP 后台事件循环。")
        self._loop = holder["loop"]
        self._thread = thread
        return self._loop

    async def _async_ensure_session(self) -> ClientSession:
        if self._session is not None:
            return self._session

        spec = self._explicit_spec if self._explicit_spec is not None else discover_rhino_mcp_server()
        if spec is None:
            raise RhinoBridgeError(
                "未检测到 Rhino 9 MCP (`rhino-mcp-router.exe`)，请确认已安装 Rhino 9 与 rhino-ai 插件。"
            )
        cmd, args, env_extra = spec
        merged_env = {**os.environ, **env_extra}
        params = StdioServerParameters(command=cmd, args=args, env=merged_env)

        stack = AsyncExitStack()
        try:
            read_stream, write_stream = await stack.enter_async_context(
                _open_stdio_without_job_lock(params)
            )
            session = await stack.enter_async_context(ClientSession(read_stream, write_stream))
            await session.initialize()
        except Exception as exc:
            await stack.aclose()
            raise RhinoBridgeError(f"连接 Rhino 9 MCP 失败: {exc}") from exc

        self._exit_stack = stack
        self._session = session
        return session

    async def _async_close_session(self) -> None:
        stack = self._exit_stack
        self._session = None
        self._exit_stack = None
        if stack is not None:
            try:
                await stack.aclose()
            except Exception:
                pass

    async def _async_call_tool(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        session = await self._async_ensure_session()
        try:
            result = await session.call_tool(tool_name, arguments=arguments)
        except Exception:
            await self._async_close_session()
            session = await self._async_ensure_session()
            result = await session.call_tool(tool_name, arguments=arguments)
        return _extract_mcp_result(result)

    def call_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
        *,
        timeout_s: float = 90.0,
    ) -> dict[str, Any]:
        """Synchronously call a Rhino 9 MCP tool over the lazy stdio session."""
        with self._lock:
            loop = self._ensure_loop()
            fut = asyncio.run_coroutine_threadsafe(
                self._async_call_tool(tool_name, dict(arguments or {})),
                loop,
            )
            try:
                return fut.result(timeout=timeout_s)
            except RhinoBridgeError:
                raise
            except Exception as exc:
                raise RhinoBridgeError(f"Rhino MCP 工具 `{tool_name}` 调用失败: {exc}") from exc

    def close(self) -> None:
        """Tear down the Rhino MCP stdio session and background loop."""
        with self._lock:
            loop = self._loop
            if loop is not None and loop.is_running():
                try:
                    fut = asyncio.run_coroutine_threadsafe(self._async_close_session(), loop)
                    fut.result(timeout=5.0)
                except Exception:
                    pass
                loop.call_soon_threadsafe(loop.stop)
            if self._thread is not None and self._thread.is_alive():
                self._thread.join(timeout=2.0)
            self._loop = None
            self._thread = None


_SINGLETON_LOCK = threading.Lock()
_BRIDGE_SINGLETON: RhinoMcpBridge | None = None


def get_rhino_bridge() -> RhinoMcpBridge:
    """Return the shared lazy RhinoMcpBridge instance."""
    global _BRIDGE_SINGLETON
    with _SINGLETON_LOCK:
        if _BRIDGE_SINGLETON is None:
            _BRIDGE_SINGLETON = RhinoMcpBridge()
        return _BRIDGE_SINGLETON


def close_rhino_bridge() -> None:
    """Close and clear the shared RhinoMcpBridge instance if active."""
    global _BRIDGE_SINGLETON
    with _SINGLETON_LOCK:
        bridge = _BRIDGE_SINGLETON
        _BRIDGE_SINGLETON = None
    if bridge is not None:
        bridge.close()


__all__ = [
    "RhinoBridgeError",
    "RhinoMcpBridge",
    "close_rhino_bridge",
    "discover_rhino_mcp_server",
    "get_rhino_bridge",
]

"""Shared GBK-safe read-only SQLite helpers for YJK ``.ydb`` databases."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any


def decode_sqlite_text(raw: bytes | bytearray | str) -> str:
    """Decode SQLite text values as UTF-8 with GBK fallback for YJK strings."""
    if isinstance(raw, str):
        return raw
    data = bytes(raw)
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("gbk", errors="replace")


def as_text(val: object) -> str:
    """Safely convert any SQLite cell value (including bytes/None) into ``str``."""
    if val is None:
        return ""
    if isinstance(val, (bytes, bytearray)):
        return decode_sqlite_text(val)
    return str(val)


def open_ydb_readonly(path: str | Path) -> sqlite3.Connection:
    """Open a YJK ``.ydb`` SQLite database in read-only mode with GBK-safe decoding."""
    resolved = Path(path).resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"YDB file not found: {resolved}")
    try:
        uri = f"{resolved.as_uri()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True)
    except (sqlite3.Error, ValueError):
        conn = sqlite3.connect(str(resolved))
    conn.text_factory = decode_sqlite_text
    return conn


def list_tables(conn: sqlite3.Connection) -> set[str]:
    """Return all user table names in ``conn``."""
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    ).fetchall()
    return {str(row[0]) for row in rows if row and row[0]}


def table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    """Return column names for ``table``, or an empty set if missing."""
    if table not in list_tables(conn):
        return set()
    escaped = table.replace('"', '""')
    rows = conn.execute(f'PRAGMA table_info("{escaped}")').fetchall()
    return {str(row[1]) for row in rows if len(row) > 1 and row[1]}


def fetch_rows_dict(
    conn: sqlite3.Connection,
    table: str,
    wanted_cols: tuple[str, ...],
    *,
    where_sql: str = "",
    order_by_sql: str = "",
) -> list[dict[str, Any]]:
    """Fetch rows as lowercase-keyed dicts using only columns present in ``table``."""
    existing = table_columns(conn, table)
    if not existing:
        return []
    col_by_lower = {col.lower(): col for col in existing}
    selected: list[tuple[str, str]] = []
    for want in wanted_cols:
        actual = col_by_lower.get(want.lower())
        if actual is not None:
            selected.append((want.lower(), actual))
    if not selected:
        return []
    cols_sql = ", ".join(f'"{actual}"' for _, actual in selected)
    tbl_sql = table.replace('"', '""')
    sql = f'SELECT {cols_sql} FROM "{tbl_sql}"'
    if where_sql:
        sql += f" WHERE {where_sql}"
    if order_by_sql:
        sql += f" ORDER BY {order_by_sql}"
    rows = conn.execute(sql).fetchall()
    keys = [key for key, _ in selected]
    return [dict(zip(keys, row)) for row in rows]


__all__ = [
    "as_text",
    "decode_sqlite_text",
    "fetch_rows_dict",
    "list_tables",
    "open_ydb_readonly",
    "table_columns",
]

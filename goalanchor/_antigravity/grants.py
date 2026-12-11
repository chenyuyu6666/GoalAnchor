"""Cross-process one-time grants for Antigravity PreToolUse hooks.

Antigravity runs each hook as a separate process. GoalAnchor therefore cannot
reuse the in-memory OneTimeAuthorizationLedger; this module stores grants in a
small SQLite database shared by the MCP preflight tool and the hook runner.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
import uuid
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from .paths import grants_path

DEFAULT_TTL_SECONDS = 600
_ENV_PATH = "GOALANCHOR_ANTIGRAVITY_GRANTS"


def _path(root: str | Path | None = None) -> Path:
    override = os.environ.get(_ENV_PATH, "").strip()
    return Path(override).expanduser() if override else grants_path(root)


def signature(tool: str, input_data: Mapping[str, Any]) -> str:
    payload = json.dumps(
        {"tool": tool, "input": input_data},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA busy_timeout=10000")
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS grants (
            id TEXT PRIMARY KEY,
            conversation_id TEXT NOT NULL,
            model TEXT NOT NULL,
            signature TEXT NOT NULL,
            tool TEXT NOT NULL,
            created_at REAL NOT NULL,
            expires_at REAL NOT NULL,
            consumed INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS grants_lookup "
        "ON grants (conversation_id, model, signature, consumed, expires_at)"
    )
    connection.commit()
    return connection


def issue(
    conversation_id: str,
    model: str,
    operations: Iterable[Mapping[str, Any]],
    *,
    root: str | Path | None = None,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
) -> list[dict[str, Any]]:
    conversation_id = conversation_id.strip() or "*"
    model = model.strip() or "*"
    now = time.time()
    expires = now + max(1, int(ttl_seconds))
    issued: list[dict[str, Any]] = []
    path = _path(root)
    connection = _connect(path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        for operation in operations:
            tool = operation.get("tool")
            input_data = operation.get("input")
            if not isinstance(tool, str) or not tool.strip():
                raise ValueError("operation.tool must be a non-empty string")
            if not isinstance(input_data, Mapping):
                raise ValueError("operation.input must be an object")
            grant_id = uuid.uuid4().hex
            sig = signature(tool, input_data)
            connection.execute(
                "INSERT INTO grants "
                "(id, conversation_id, model, signature, tool, created_at, expires_at, consumed) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 0)",
                (grant_id, conversation_id, model, sig, tool, now, expires),
            )
            issued.append(
                {
                    "id": grant_id,
                    "tool": tool,
                    "signature": sig,
                    "expires_at": expires,
                }
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
    return issued


def consume(
    conversation_id: str,
    model: str,
    tool: str,
    input_data: Mapping[str, Any],
    *,
    root: str | Path | None = None,
) -> dict[str, Any] | None:
    conversation_id = conversation_id.strip()
    model = model.strip()
    if not conversation_id or not model:
        return None
    sig = signature(tool, input_data)
    now = time.time()
    path = _path(root)
    connection = _connect(path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT id, tool, signature, expires_at FROM grants "
            "WHERE (conversation_id = ? OR conversation_id = '*') "
            "AND (model = ? OR model = '*') AND signature = ? "
            "AND consumed = 0 AND expires_at > ? "
            "ORDER BY created_at ASC LIMIT 1",
            (conversation_id, model, sig, now),
        ).fetchone()
        if row is None:
            connection.rollback()
            return None
        connection.execute("UPDATE grants SET consumed = 1 WHERE id = ?", (row["id"],))
        connection.commit()
        return {
            "id": row["id"],
            "tool": row["tool"],
            "signature": row["signature"],
            "expires_at": row["expires_at"],
        }
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def cleanup(*, root: str | Path | None = None) -> int:
    """Delete expired or consumed grants; returns the number removed."""

    path = _path(root)
    if not path.exists():
        return 0
    connection = _connect(path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        cursor = connection.execute(
            "DELETE FROM grants WHERE consumed = 1 OR expires_at <= ?",
            (time.time(),),
        )
        connection.commit()
        return int(cursor.rowcount)
    finally:
        connection.close()

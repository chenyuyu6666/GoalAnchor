"""Cross-process one-time grants for Antigravity PreToolUse hooks.

Antigravity runs each hook as a separate process. GoalAnchor therefore cannot
reuse the in-memory OneTimeAuthorizationLedger; this module stores grants in a
small SQLite database shared by the MCP preflight tool and the hook runner.

The store implementation is host neutral and lives in :mod:`goalanchor._grants`;
this module only decides where Antigravity keeps its file.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from .._grants import DEFAULT_TTL_SECONDS
from .._grants import cleanup as _cleanup
from .._grants import consume as _consume
from .._grants import issue as _issue
from .._grants import signature as _signature
from .paths import grants_path

_ENV_PATH = "GOALANCHOR_ANTIGRAVITY_GRANTS"

__all__ = ["DEFAULT_TTL_SECONDS", "cleanup", "consume", "issue", "signature", "store_path"]


def _path(root: str | Path | None = None) -> Path:
    override = os.environ.get(_ENV_PATH, "").strip()
    return Path(override).expanduser() if override else grants_path(root)


def store_path(root: str | Path | None = None) -> Path:
    """Return the file Antigravity grants are stored in."""

    return _path(root)


def signature(tool: str, input_data: Mapping[str, Any]) -> str:
    """Return the exact-match signature of one tool operation."""

    return _signature(tool, input_data)


def issue(
    conversation_id: str,
    model: str,
    operations: Iterable[Mapping[str, Any]],
    *,
    root: str | Path | None = None,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
) -> list[dict[str, Any]]:
    """Record one-time grants for *operations* and return what was issued."""

    return _issue(
        _path(root), conversation_id, model, operations, ttl_seconds=ttl_seconds
    )


def consume(
    conversation_id: str,
    model: str,
    tool: str,
    input_data: Mapping[str, Any],
    *,
    root: str | Path | None = None,
) -> dict[str, Any] | None:
    """Consume one matching grant, or return ``None`` when there is none."""

    return _consume(_path(root), conversation_id, model, tool, input_data)


def cleanup(*, root: str | Path | None = None) -> int:
    """Delete expired or consumed grants; returns the number removed."""

    return _cleanup(_path(root))

"""Cross-process one-time grants shared by the host hook adapters.

Every native host that intercepts a tool call runs the gate as a separate
process, so an in-memory authorization ledger cannot be shared between the
process that issues the grant and the process that consumes it.  This module
stores grants in a small SQLite database that both sides open.

The store is host neutral: the caller decides where the file lives, so a host
adapter can keep its grants next to its own configuration instead of in a
shared location.  A grant is bound to a conversation/session id and a model,
matches one exact operation signature and is consumed on first use.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import uuid
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

DEFAULT_TTL_SECONDS = 600

#: The file name of the grant store inside a host directory.
STORE_FILE = "grants.sqlite3"

#: Directory name each native host uses below ``<project>/.goalanchor``.
GRANT_STORE_DIRS = {
    "antigravity": "antigravity",
    "workbuddy": "workbuddy",
    "minimax": "minimax",
    "stepcode": "stepcode",
}

#: Environment variable that names the host whose grant store the MCP
#: server writes to.  Every native host writes it into its own MCP entry,
#: so a server started by one host never issues a grant into the store of
#: another host - and a grant never lands where no gate reads it.
HOST_ENV = "GOALANCHOR_HOST"

#: The host assumed when neither the caller nor the environment names one.
DEFAULT_HOST = "antigravity"


def nearest_project_root(start: str | Path | None = None) -> Path:
    """Return the nearest directory that looks like a project root."""

    base = Path(start or Path.cwd()).resolve()
    if base.is_file():
        base = base.parent
    for candidate in (base, *base.parents):
        if (candidate / ".git").exists() or (candidate / "pyproject.toml").exists():
            return candidate
    return base


def host_store_path(host: str, *, project_root: str | Path | None = None) -> Path:
    """Return the grant store a native host reads.

    Every host keeps its own store below ``<project>/.goalanchor`` so a grant
    issued for one host can never be consumed by another.
    """

    key = host.strip().lower()
    if key not in GRANT_STORE_DIRS:
        allowed = ", ".join(sorted(GRANT_STORE_DIRS))
        raise ValueError(f"unknown grant host {host!r}; choose one of: {allowed}")
    if key == "antigravity":
        # Antigravity keeps its store behind an environment override, so the
        # hook and the MCP server must agree on the same file.
        from ._antigravity.grants import store_path as antigravity_store

        return antigravity_store()
    if key == "workbuddy":
        # The same for WorkBuddy: an override that only the gate honours
        # would guarantee that the two sides never meet.
        from ._workbuddy.paths import store_path as host_store

        return host_store(project_root)
    base = nearest_project_root(project_root)
    return base / ".goalanchor" / GRANT_STORE_DIRS[key] / STORE_FILE


#: The largest integer a JSON number survives as an exact value.
_EXACT_INT_LIMIT = 2**53


def canonical_input(value: Any) -> Any:
    """Return *value* in the one shape both sides of the gate agree on.

    The issuer hashes a Python object; the gate receives the host's tool
    input as JSON text and parses it back.  A number with no fraction is an
    integer on one side and a float on the other - JSON has one number type,
    so ``30.0`` written by the issuer arrives at the gate as ``30`` - and the
    two would hash to different signatures.  Folding a whole float into an
    integer makes both sides agree, and a float too large to be an exact
    integer keeps its float form because JSON writes it in exponent notation
    on both sides anyway.
    """

    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        if value.is_integer() and abs(value) < _EXACT_INT_LIMIT:
            return int(value)
        return value
    if isinstance(value, Mapping):
        return {key: canonical_input(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [canonical_input(item) for item in value]
    return value


def signature(tool: str, input_data: Mapping[str, Any]) -> str:
    """Return the exact-match signature of one tool operation.

    The tool name is matched case insensitively.  The issuer stores the name
    the preflight record wrote and the gate looks it up under the name the
    host reports, and the two spell the same tool differently often enough
    ("Bash" against "bash") - and a grant that cannot be found is a grant
    that cannot be used, so the operation would be denied for good.
    """

    payload = json.dumps(
        {"tool": tool.strip().lower(), "input": canonical_input(input_data)},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


#: The schema every grant store has.
_SCHEMA = """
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

#: The index the grant lookup uses.
_INDEX = (
    "CREATE INDEX IF NOT EXISTS grants_lookup "
    "ON grants (conversation_id, model, signature, consumed, expires_at)"
)


def _connect(path: Path) -> sqlite3.Connection:
    """Open a grant store, creating the file when it does not exist yet."""

    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA busy_timeout=10000")
    connection.execute(_SCHEMA)
    connection.execute(_INDEX)
    connection.commit()
    return connection


def _open_existing(path: Path, *, write: bool) -> sqlite3.Connection | None:
    """Open a grant store that already exists, or return ``None``.

    Reading and consuming a grant must never create a store.  A store that
    does not exist cannot hold a grant, and creating one would litter every
    directory the host happens to run in - the gate would leave a database
    behind in the working directory of a process it only wanted to read.

    The SQLite URI modes say that explicitly: ``ro`` and ``rw`` open an
    existing file only, while the default mode creates one.  ``rw`` is used
    for the write path, and as a fallback for the read path when a WAL
    store cannot be opened read-only.
    """

    if not path.is_file():
        return None
    for mode in (("rw",) if write else ("ro", "rw")):
        uri = path.resolve().as_uri() + f"?mode={mode}"
        try:
            connection = sqlite3.connect(uri, uri=True, timeout=10)
        except sqlite3.Error:
            continue
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA busy_timeout=10000")
            if write:
                connection.execute("PRAGMA journal_mode=WAL")
                connection.execute(_SCHEMA)
                connection.execute(_INDEX)
                connection.commit()
        except sqlite3.Error:
            connection.close()
            if write:
                raise
            continue
        return connection
    return None


def issue(
    store_path: str | Path,
    conversation_id: str,
    model: str | None,
    operations: Iterable[Mapping[str, Any]],
    *,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
) -> list[dict[str, Any]]:
    """Record one-time grants for *operations* and return what was issued."""

    conversation_id = conversation_id.strip() or "*"
    model = (model or "").strip() or "*"
    now = time.time()
    expires = now + max(1, int(ttl_seconds))
    issued: list[dict[str, Any]] = []
    connection = _connect(Path(store_path))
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
                {"id": grant_id, "tool": tool, "signature": sig, "expires_at": expires}
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
    return issued


def _find(
    connection: sqlite3.Connection,
    conversation_id: str,
    model: str | None,
    sig: str,
    now: float,
) -> sqlite3.Row | None:
    """Return the first grant that matches, without consuming it.

    The model filter is skipped when *model* is ``None``: the caller does not
    know the model, and a gate must not reject a grant because of a binding
    it cannot see.  WorkBuddy does not report the model, so a grant the agent
    bound to its own model would otherwise never be consumable.
    """

    row: sqlite3.Row | None = connection.execute(
        "SELECT id, tool, signature, expires_at FROM grants "
        "WHERE (conversation_id = ? OR conversation_id = '*') "
        "AND (model = ? OR model = '*' OR ? IS NULL) "
        "AND signature = ? "
        "AND consumed = 0 AND expires_at > ? "
        "ORDER BY created_at ASC LIMIT 1",
        (conversation_id, model, model, sig, now),
    ).fetchone()
    return row


def _known_model(model: str | None) -> str | None:
    """Return the model a gate is bound to, or ``None`` when it is unknown.

    An empty model means "not known": the gate accepts a grant whatever model
    it is bound to.  The wildcard ``"*"`` keeps its meaning: the grant itself
    has to be unbound.
    """

    if model is None:
        return None
    return model.strip() or None


def peek(
    store_path: str | Path,
    conversation_id: str,
    model: str | None,
    tool: str,
    input_data: Mapping[str, Any],
) -> dict[str, Any] | None:
    """Return a matching grant *without* consuming it.

    Audit mode needs to know whether a grant would have covered the
    operation, and it must leave the grant usable: the operation it covers
    has not run yet.
    """

    conversation_id = conversation_id.strip()
    model = _known_model(model)
    if not conversation_id:
        return None
    sig = signature(tool, input_data)
    connection = _open_existing(Path(store_path), write=False)
    if connection is None:
        return None
    try:
        try:
            row = _find(connection, conversation_id, model, sig, time.time())
        except sqlite3.OperationalError as exc:
            if "no such table" in str(exc):
                return None
            raise
        if row is None:
            return None
        return {
            "id": row["id"],
            "tool": row["tool"],
            "signature": row["signature"],
            "expires_at": row["expires_at"],
        }
    finally:
        connection.close()


def consume(
    store_path: str | Path,
    conversation_id: str,
    model: str | None,
    tool: str,
    input_data: Mapping[str, Any],
) -> dict[str, Any] | None:
    """Consume one matching grant, or return ``None`` when there is none."""

    conversation_id = conversation_id.strip()
    model = _known_model(model)
    if not conversation_id:
        return None
    sig = signature(tool, input_data)
    now = time.time()
    connection = _open_existing(Path(store_path), write=True)
    if connection is None:
        return None
    try:
        connection.execute("BEGIN IMMEDIATE")
        row = _find(connection, conversation_id, model, sig, now)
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


def cleanup(store_path: str | Path) -> int:
    """Delete expired or consumed grants; returns the number removed."""

    path = Path(store_path)
    if not path.exists():
        return 0
    connection = _open_existing(path, write=True)
    if connection is None:
        return 0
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

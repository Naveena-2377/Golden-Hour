"""SQLite connection lifecycle for the Golden Hour 2.0 release database. Owner: M2.

Rules:
- Every connection enables foreign keys (PRAGMA foreign_keys = ON) before use.
- Journal mode is the SQLite default (not WAL). Readers open a short-lived connection per unit of work
  so the importer can replace the file atomically with os.replace.
- Read paths use a read-only URI and a single deferred transaction, so one request sees one snapshot.
- SQL is always parameterized. User input never reaches an SQL string.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = REPO_ROOT / "db" / "v2" / "schema.sql"
CONNECT_TIMEOUT_S = 5.0


class DatabaseNotReady(RuntimeError):
    """The database file is missing, or it holds no active release."""


def open_connection(path: Path | str, *, readonly: bool = False) -> sqlite3.Connection:
    """Open one connection with foreign keys on. Autocommit mode; callers own explicit transactions."""
    target = Path(path)
    if readonly:
        uri = target.resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=CONNECT_TIMEOUT_S, isolation_level=None)
    else:
        conn = sqlite3.connect(str(target), timeout=CONNECT_TIMEOUT_S, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def connection(path: Path | str, *, readonly: bool = False) -> Iterator[sqlite3.Connection]:
    """Context manager for one connection. The connection is closed on exit."""
    conn = open_connection(path, readonly=readonly)
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def read_unit(path: Path | str) -> Iterator[sqlite3.Connection]:
    """One read-only connection inside one deferred transaction (a consistent snapshot)."""
    if not Path(path).is_file():
        raise DatabaseNotReady(f"release database not found: {Path(path).name}")
    with connection(path, readonly=True) as conn:
        conn.execute("BEGIN")
        try:
            yield conn
        finally:
            conn.execute("ROLLBACK")

"""Database access for SQLite (local use and tests) and Postgres (hosted deployments such as Vercel).

A connection is taken per operation, so it is safe across request threads and server processes.
Repositories write one SQL dialect: SQLite's, with `?` placeholders. For Postgres, `Database` translates
the two things that differ: placeholders, and `BEGIN IMMEDIATE` (SQLite's "take the write lock now"),
which becomes a transaction-wide advisory lock so those transactions still run one at a time.
Upserts use `INSERT ... ON CONFLICT`, which both databases understand.

The schema is created with `CREATE TABLE IF NOT EXISTS` (repeatable). SQLite versions it with
`PRAGMA user_version` and migrates older files in place; Postgres is always created at the current version.
"""
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA_VERSION = 4

_SCHEMA = """
CREATE TABLE IF NOT EXISTS incidents (
    id             TEXT PRIMARY KEY,
    title          TEXT NOT NULL,
    description    TEXT NOT NULL,
    scenario_type  TEXT NOT NULL,
    severity       TEXT NOT NULL,
    affected_hosts TEXT NOT NULL,      -- JSON array
    created_at     TEXT NOT NULL,      -- UTC ISO 8601
    synthetic      INTEGER NOT NULL CHECK (synthetic IN (0, 1)),
    created_by     TEXT                -- added in schema v4
);
CREATE INDEX IF NOT EXISTS idx_incidents_created ON incidents (created_at DESC, id);

CREATE TABLE IF NOT EXISTS runs (
    id             TEXT PRIMARY KEY,
    incident_id    TEXT NOT NULL REFERENCES incidents (id),
    status         TEXT NOT NULL,
    started_at     TEXT NOT NULL,
    finished_at    TEXT,
    model_id       TEXT,
    prompt_version TEXT,
    error_code     TEXT,
    idempotency_key TEXT,              -- added in schema v2
    started_by     TEXT,               -- added in schema v4, with the two token counts
    input_tokens   INTEGER,
    output_tokens  INTEGER
);
CREATE INDEX IF NOT EXISTS idx_runs_incident ON runs (incident_id, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_runs_status ON runs (status);

CREATE TABLE IF NOT EXISTS evidence (
    id          TEXT PRIMARY KEY,
    run_id      TEXT NOT NULL REFERENCES runs (id),
    source_type TEXT NOT NULL,
    host_id     TEXT NOT NULL,
    tool_name   TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    ingested_at TEXT NOT NULL,
    payload     TEXT NOT NULL,         -- JSON
    synthetic   INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_evidence_run ON evidence (run_id);

CREATE TABLE IF NOT EXISTS investigation_reports (
    run_id     TEXT PRIMARY KEY REFERENCES runs (id),
    report     TEXT NOT NULL,          -- JSON
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS proposals (
    id              TEXT NOT NULL,
    version         INTEGER NOT NULL,
    run_id          TEXT NOT NULL REFERENCES runs (id),
    description     TEXT NOT NULL,
    parameters      TEXT NOT NULL,     -- JSON
    target_scope    TEXT NOT NULL,     -- JSON array
    risk_class      TEXT NOT NULL,
    approval_status TEXT NOT NULL,
    proposal_hash   TEXT NOT NULL,
    expires_at      TEXT,
    created_at      TEXT NOT NULL,
    evidence_ids    TEXT NOT NULL DEFAULT '[]',   -- added in schema v3
    policy_reasons  TEXT NOT NULL DEFAULT '[]',   -- added in schema v3
    PRIMARY KEY (id, version)
);
CREATE INDEX IF NOT EXISTS idx_proposals_run ON proposals (run_id);

CREATE TABLE IF NOT EXISTS approval_decisions (
    id            TEXT PRIMARY KEY,
    proposal_id   TEXT NOT NULL,
    proposal_hash TEXT NOT NULL,
    actor         TEXT NOT NULL,
    decision      TEXT NOT NULL,
    reason        TEXT NOT NULL,
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_decisions_proposal ON approval_decisions (proposal_id);

CREATE TABLE IF NOT EXISTS run_events (
    seq         INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      TEXT NOT NULL REFERENCES runs (id),
    event_type  TEXT NOT NULL,
    from_status TEXT,
    to_status   TEXT,
    detail      TEXT,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_run ON run_events (run_id, seq);

CREATE TABLE IF NOT EXISTS users (                -- added in schema v4
    username      TEXT PRIMARY KEY,
    password_hash TEXT NOT NULL,                  -- scrypt, never the password
    role          TEXT NOT NULL,                  -- viewer | operator | reviewer
    disabled      INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,                  -- SHA-256 of the bearer token; the token itself is not stored
    username   TEXT NOT NULL REFERENCES users (username),
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions (username);

CREATE TABLE IF NOT EXISTS login_attempts (
    key          TEXT PRIMARY KEY,                -- "user:<name>" or "ip:<address>"
    failures     INTEGER NOT NULL,
    window_start TEXT NOT NULL,
    locked_until TEXT
);
"""


_PG_EXTRA = """
CREATE INDEX IF NOT EXISTS idx_runs_started ON runs (started_at);
CREATE UNIQUE INDEX IF NOT EXISTS idx_decisions_once ON approval_decisions (proposal_id, proposal_hash);
CREATE UNIQUE INDEX IF NOT EXISTS idx_runs_idem ON runs (incident_id, idempotency_key)
    WHERE idempotency_key IS NOT NULL;
CREATE TABLE IF NOT EXISTS schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def _postgres_schema() -> str:
    # Same tables. Byte-order ("C") collation keeps ORDER BY on IDs and timestamps identical to SQLite.
    schema = _SCHEMA.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY")
    schema = schema.replace(" TEXT", ' TEXT COLLATE "C"')
    return schema + _PG_EXTRA


_WRITE_LOCK_ID = 7_311_001  # any fixed number; shared by every FabricOps process using the database
_SCHEMA_LOCK_ID = 7_311_002


def is_postgres_url(target: str) -> bool:
    return target.startswith(("postgres://", "postgresql://"))


def _operational_errors() -> tuple[type[BaseException], ...]:
    try:
        import psycopg
    except ImportError:
        return (sqlite3.OperationalError,)
    return (sqlite3.OperationalError, psycopg.OperationalError)


# "The database is unreachable or busy": the HTTP layer turns these into a 503.
OPERATIONAL_ERRORS = _operational_errors()


class _Row(dict):
    """A Postgres row that behaves like sqlite3.Row: row["name"], row[0], keys() and dict(row)."""

    def __init__(self, names, values):
        super().__init__(zip(names, values, strict=True))
        self._values = values

    def __getitem__(self, key):
        return self._values[key] if isinstance(key, int) else super().__getitem__(key)


def _row_factory(cursor):
    names = [c.name for c in cursor.description or ()]
    return lambda values: _Row(names, values)


def _translate(sql: str) -> str:
    if sql.strip().upper() == "BEGIN IMMEDIATE":
        return f"SELECT pg_advisory_xact_lock({_WRITE_LOCK_ID})"
    return sql.replace("%", "%%").replace("?", "%s")


class _PgConnection:
    """Gives a psycopg connection the small sqlite3-style surface the repositories use."""

    def __init__(self, conn):
        self._conn = conn

    def execute(self, sql: str, params=()):
        return self._conn.execute(_translate(sql), tuple(params))

    def executemany(self, sql: str, rows):
        cur = self._conn.cursor()
        cur.executemany(_translate(sql), [tuple(r) for r in rows])
        return cur


_pools: dict[str, object] = {}
_pools_lock = threading.Lock()


def _pool(url: str):
    """One small connection pool per database URL per process (a serverless instance reuses it)."""
    with _pools_lock:
        if url not in _pools:
            from psycopg_pool import ConnectionPool

            pool = ConnectionPool(
                url, min_size=0, max_size=4, open=False, check=ConnectionPool.check_connection,
                # prepare_threshold=None: no server-side prepared statements, so PgBouncer-style
                # transaction poolers (Neon's pooled URL, Supabase's pooler) work.
                kwargs={"prepare_threshold": None, "row_factory": _row_factory, "connect_timeout": 15},
            )
            pool.open()
            _pools[url] = pool
        return _pools[url]


class Database:
    """A SQLite file path or a postgres:// URL. Nothing is opened until the first `connect()`."""

    def __init__(self, target: str | Path):
        self.path = str(target)  # for SQLite, the file path
        self.dialect = "postgres" if is_postgres_url(self.path) else "sqlite"
        self._ready = False
        self._lock = threading.Lock()

    def _ensure_schema(self) -> None:
        with self._lock:
            if self._ready:
                return
            if self.dialect == "postgres":
                self._ensure_postgres_schema()
            else:
                self._ensure_sqlite_schema()
            self._ready = True

    def _ensure_sqlite_schema(self) -> None:
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        conn = self._open()
        try:
            conn.executescript(_SCHEMA)
            self._migrate(conn)
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            conn.commit()
        finally:
            conn.close()

    def _ensure_postgres_schema(self) -> None:
        with _pool(self.path).connection() as conn:
            # Several cold-starting instances may get here at once; the lock makes them take turns.
            conn.execute(f"SELECT pg_advisory_xact_lock({_SCHEMA_LOCK_ID})")
            conn.execute(_postgres_schema())
            conn.execute("INSERT INTO schema_meta (key, value) VALUES ('version', %s)"
                         " ON CONFLICT (key) DO UPDATE SET value = excluded.value", (str(SCHEMA_VERSION),))

    def schema_version(self) -> int:
        with self.connect() as conn:
            if self.dialect == "postgres":
                return int(conn.execute("SELECT value FROM schema_meta WHERE key = 'version'").fetchone()[0])
            return conn.execute("PRAGMA user_version").fetchone()[0]

    @staticmethod
    def _migrate(conn: sqlite3.Connection) -> None:
        """Bring a SQLite file created by an older version up to the current schema."""
        columns = {r[1] for r in conn.execute("PRAGMA table_info(runs)")}
        if "idempotency_key" not in columns:  # v1 -> v2
            conn.execute("ALTER TABLE runs ADD COLUMN idempotency_key TEXT")
        pcols = {r[1] for r in conn.execute("PRAGMA table_info(proposals)")}
        if "evidence_ids" not in pcols:  # v2 -> v3
            conn.execute("ALTER TABLE proposals ADD COLUMN evidence_ids TEXT NOT NULL DEFAULT '[]'")
        if "policy_reasons" not in pcols:
            conn.execute("ALTER TABLE proposals ADD COLUMN policy_reasons TEXT NOT NULL DEFAULT '[]'")
        if "started_by" not in columns:  # v3 -> v4: who started a run, and what its model call cost
            conn.execute("ALTER TABLE runs ADD COLUMN started_by TEXT")
        if "input_tokens" not in columns:
            conn.execute("ALTER TABLE runs ADD COLUMN input_tokens INTEGER")
        if "output_tokens" not in columns:
            conn.execute("ALTER TABLE runs ADD COLUMN output_tokens INTEGER")
        icols = {r[1] for r in conn.execute("PRAGMA table_info(incidents)")}
        if "created_by" not in icols:
            conn.execute("ALTER TABLE incidents ADD COLUMN created_by TEXT")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_runs_started ON runs (started_at)")
        # A proposal version can be decided at most once: the database enforces it.
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_decisions_once"
                     " ON approval_decisions (proposal_id, proposal_hash)")
        # One run per (incident, key): the database itself prevents duplicate starts.
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_runs_idem ON runs (incident_id, idempotency_key)"
            " WHERE idempotency_key IS NOT NULL"
        )

    def _open(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30)  # wait for a competing writer instead of failing
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    @contextmanager
    def connect(self) -> Iterator:
        """Yield a connection; commit on success, roll back on error, always release it."""
        self._ensure_schema()
        if self.dialect == "postgres":
            with _pool(self.path).connection() as conn:  # the pool commits, or rolls back on error
                yield _PgConnection(conn)
            return
        conn = self._open()
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()


def close_pools() -> None:
    """Close every Postgres connection pool this process opened (tests and clean shutdown)."""
    with _pools_lock:
        pools = list(_pools.values())
        _pools.clear()
    for pool in pools:
        pool.close()

"""Repositories: the only code that writes SQL for incidents, runs and run events."""
import json
from datetime import datetime, timezone

from app.schemas.common import ApprovalStatus, RunStatus
from app.schemas.domain import (
    ApprovalDecision,
    EvidenceRecord,
    Incident,
    InvestigationReport,
    Proposal,
    Run,
)
from app.storage.db import Database

Row = Connection = object  # a sqlite3 or Postgres row / connection (see app.storage.db)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _incident(row: Row) -> Incident:
    return Incident(
        id=row["id"],
        title=row["title"],
        description=row["description"],
        scenario_type=row["scenario_type"],
        severity=row["severity"],
        affected_hosts=json.loads(row["affected_hosts"]),
        created_at=row["created_at"],
        synthetic=bool(row["synthetic"]),
        created_by=row["created_by"],
    )


_RUN_FIELDS = ("id", "incident_id", "status", "started_at", "finished_at", "model_id",
               "prompt_version", "error_code", "started_by", "input_tokens", "output_tokens")
ACTIVE_STATUSES = (RunStatus.CREATED.value, RunStatus.RUNNING.value, RunStatus.WAITING_APPROVAL.value)


def _run(row: Row) -> Run:
    return Run(**{k: row[k] for k in _RUN_FIELDS})


class IncidentRepository:
    def __init__(self, db: Database):
        self._db = db

    def add(self, incident: Incident) -> None:
        with self._db.connect() as conn:
            conn.execute(
                "INSERT INTO incidents (id, title, description, scenario_type, severity,"
                " affected_hosts, created_at, synthetic, created_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    incident.id,
                    incident.title,
                    incident.description,
                    incident.scenario_type.value,
                    incident.severity.value,
                    json.dumps(incident.affected_hosts),
                    _iso(incident.created_at),
                    int(incident.synthetic),
                    incident.created_by,
                ),
            )

    def get(self, incident_id: str) -> Incident | None:
        with self._db.connect() as conn:
            row = conn.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,)).fetchone()
        return _incident(row) if row else None

    def count_since(self, since: datetime, created_by: str) -> int:
        with self._db.connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM incidents WHERE created_at >= ? AND created_by = ?",
                                (_iso(since), created_by)).fetchone()[0]

    def list(self, limit: int, offset: int) -> tuple[list[Incident], int]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM incidents ORDER BY created_at DESC, id LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
            total = conn.execute("SELECT COUNT(*) FROM incidents").fetchone()[0]
        return [_incident(r) for r in rows], total


class RunRepository:
    def __init__(self, db: Database):
        self._db = db

    def add(self, run: Run) -> None:
        with self._db.connect() as conn:
            self._insert(conn, run, None)

    def _insert(self, conn: Connection, run: Run, key: str | None) -> None:
        conn.execute(
            "INSERT INTO runs (id, incident_id, status, started_at, finished_at, model_id,"
            " prompt_version, error_code, idempotency_key, started_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (run.id, run.incident_id, run.status.value, _iso(run.started_at),
             _iso(run.finished_at) if run.finished_at else None, run.model_id, run.prompt_version,
             run.error_code, key, run.started_by),
        )
        self._event(conn, run.id, "run_created", None, run.status.value, None, run.started_at)

    def create_or_get(self, run: Run, key: str | None) -> tuple[Run, bool]:
        """Atomically start a run, or return the existing one. Returns (run, created).

        Order: same idempotency key -> that run; else an in-flight run for the incident -> that
        run; else insert. BEGIN IMMEDIATE takes the write lock first, so two concurrent starts
        cannot both insert.
        """
        with self._db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if key is not None:
                row = conn.execute("SELECT * FROM runs WHERE incident_id = ? AND idempotency_key = ?",
                                   (run.incident_id, key)).fetchone()
                if row:
                    return _run(row), False
            marks = ",".join("?" for _ in ACTIVE_STATUSES)
            row = conn.execute(
                f"SELECT * FROM runs WHERE incident_id = ? AND status IN ({marks})"
                " ORDER BY started_at DESC LIMIT 1", (run.incident_id, *ACTIVE_STATUSES)).fetchone()
            if row:
                return _run(row), False
            self._insert(conn, run, key)
            return run, True

    def get(self, run_id: str) -> Run | None:
        with self._db.connect() as conn:
            row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        return _run(row) if row else None

    def list_recent(self, limit: int, offset: int) -> tuple[list[tuple[Run, str, str]], int]:
        """Newest runs first, with each run's incident title and scenario type."""
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT r.*, i.title AS incident_title, i.scenario_type AS scenario_type FROM runs r"
                " JOIN incidents i ON i.id = r.incident_id ORDER BY r.started_at DESC, r.id LIMIT ? OFFSET ?",
                (limit, offset)).fetchall()
            total = conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
        return [(_run(r), r["incident_title"], r["scenario_type"]) for r in rows], total

    def list_for_incident(self, incident_id: str) -> list[Run]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM runs WHERE incident_id = ? ORDER BY started_at DESC, id", (incident_id,)
            ).fetchall()
        return [_run(r) for r in rows]

    def transition(
        self,
        run_id: str,
        expected: RunStatus,
        target: RunStatus,
        now: datetime,
        finished: bool,
        error_code: str | None = None,
    ) -> bool:
        """Compare-and-swap: only updates if the stored status is still `expected`.

        Returns False if another writer changed the status first.
        """
        with self._db.connect() as conn:
            cur = conn.execute(
                "UPDATE runs SET status = ?, finished_at = ?, error_code = COALESCE(?, error_code)"
                " WHERE id = ? AND status = ?",
                (target.value, _iso(now) if finished else None, error_code, run_id, expected.value),
            )
            if cur.rowcount != 1:
                return False
            self._event(conn, run_id, "status_changed", expected.value, target.value, error_code, now)
            return True

    def fail_interrupted(self, started_before: datetime | None = None, run_id: str | None = None) -> list[str]:
        """Close runs that were queued or running but can never finish, and return their IDs.

        With no arguments: every queued or running run (used at startup by a single local server, whose
        previous process has stopped). With `started_before`: only runs started before then, i.e. older than
        any run can live; this is safe with many server processes (a hosted deployment), because a run that
        old has passed its own time limit. `run_id` limits the check to one run.
        Waiting-for-approval runs are left alone: their state is fully stored and a human can still decide.
        """
        now = datetime.now(timezone.utc)
        message = json.dumps({"code": "interrupted", "message":
                              "The server stopped while this investigation was running. Start a new one."})
        sql = "SELECT id FROM runs WHERE status IN (?, ?)"
        args: list = [RunStatus.CREATED.value, RunStatus.RUNNING.value]
        if started_before is not None:
            sql += " AND started_at < ?"
            args.append(_iso(started_before))
        if run_id is not None:
            sql += " AND id = ?"
            args.append(run_id)
        with self._db.connect() as conn:
            if not conn.execute(sql, args).fetchall():  # the common case: nothing to do, and no lock taken
                return []
            conn.execute("BEGIN IMMEDIATE")
            ids = [r["id"] for r in conn.execute(sql, args).fetchall()]
            for run_id in ids:
                conn.execute("UPDATE runs SET status = ?, finished_at = ?, error_code = ? WHERE id = ?",
                             (RunStatus.FAILED.value, _iso(now), "interrupted", run_id))
                self._event(conn, run_id, "stage_failed", None, None, message, now)
                self._event(conn, run_id, "status_changed", "RUNNING", RunStatus.FAILED.value, "interrupted", now)
        return ids

    def record_model_metadata(self, run_id: str, model_id: str | None, prompt_version: str | None,
                              usage: dict[str, int] | None = None) -> None:
        """Remember which model and prompt version produced this run's analysis, and the tokens it used
        (the daily token budget is counted from these)."""
        usage = usage or {}
        with self._db.connect() as conn:
            conn.execute("UPDATE runs SET model_id = ?, prompt_version = ?, input_tokens = ?, output_tokens = ?"
                         " WHERE id = ?",
                         (model_id, prompt_version, usage.get("input_tokens"), usage.get("output_tokens"), run_id))

    def has_idempotency_key(self, incident_id: str, key: str) -> bool:
        with self._db.connect() as conn:
            return conn.execute("SELECT 1 FROM runs WHERE incident_id = ? AND idempotency_key = ?",
                                (incident_id, key)).fetchone() is not None

    def usage_since(self, since: datetime, started_by: str | None = None) -> dict[str, int]:
        """Counts for the usage limits: runs started, runs that called a model, and tokens used."""
        sql = ("SELECT COUNT(*) AS runs, COUNT(model_id) AS model_runs,"
               " COALESCE(SUM(COALESCE(input_tokens, 0) + COALESCE(output_tokens, 0)), 0) AS tokens"
               " FROM runs WHERE started_at >= ?")
        args: list = [_iso(since)]
        if started_by is not None:
            sql += " AND started_by = ?"
            args.append(started_by)
        with self._db.connect() as conn:
            row = conn.execute(sql, args).fetchone()
        return {"runs": row["runs"], "model_runs": row["model_runs"], "tokens": row["tokens"]}

    def add_event(self, run_id: str, event_type: str, detail: str | None = None) -> None:
        with self._db.connect() as conn:
            self._event(conn, run_id, event_type, None, None, detail, datetime.now(timezone.utc))

    def events(self, run_id: str, after_seq: int = 0) -> list[dict]:
        """Ordered events with seq > after_seq, so a reconnecting client can resume where it left off."""
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT seq, event_type, from_status, to_status, detail, created_at"
                " FROM run_events WHERE run_id = ? AND seq > ? ORDER BY seq",
                (run_id, after_seq),
            ).fetchall()
        return [dict(r) for r in rows]

    @staticmethod
    def _event(conn, run_id, event_type, from_status, to_status, detail, now) -> None:
        conn.execute(
            "INSERT INTO run_events (run_id, event_type, from_status, to_status, detail, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (run_id, event_type, from_status, to_status, detail, _iso(now)),
        )


class EvidenceRepository:
    """Stores evidence collected by tools. IDs are deterministic, so re-saving is a no-op."""

    def __init__(self, db: Database):
        self._db = db

    def add_many(self, records: list[EvidenceRecord]) -> None:
        with self._db.connect() as conn:
            conn.executemany(
                "INSERT INTO evidence (id, run_id, source_type, host_id, tool_name,"
                " observed_at, ingested_at, payload, synthetic) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT (id) DO NOTHING",
                [
                    (r.id, r.run_id, r.source_type, r.host_id, r.tool_name, _iso(r.observed_at),
                     _iso(r.ingested_at), json.dumps(r.payload), int(r.synthetic))
                    for r in records
                ],
            )

    def get(self, evidence_id: str) -> EvidenceRecord | None:
        with self._db.connect() as conn:
            row = conn.execute("SELECT * FROM evidence WHERE id = ?", (evidence_id,)).fetchone()
        return _evidence(row) if row else None

    def list_for_run(self, run_id: str) -> list[EvidenceRecord]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM evidence WHERE run_id = ? ORDER BY observed_at, id", (run_id,)
            ).fetchall()
        return [_evidence(r) for r in rows]


def _evidence(row: Row) -> EvidenceRecord:
    data = {k: row[k] for k in row.keys()}
    data["payload"] = json.loads(data["payload"])
    data["synthetic"] = bool(data["synthetic"])
    return EvidenceRecord(**data)


class ReportRepository:
    """Stores the validated investigation report for a run (one per run)."""

    def __init__(self, db: Database):
        self._db = db

    def save(self, report: InvestigationReport) -> None:
        with self._db.connect() as conn:
            conn.execute(
                "INSERT INTO investigation_reports (run_id, report, created_at) VALUES (?, ?, ?)"
                " ON CONFLICT (run_id) DO UPDATE SET report = excluded.report, created_at = excluded.created_at",
                (report.run_id, report.model_dump_json(), _iso(datetime.now(timezone.utc))),
            )

    def get(self, run_id: str) -> InvestigationReport | None:
        with self._db.connect() as conn:
            row = conn.execute("SELECT report FROM investigation_reports WHERE run_id = ?", (run_id,)).fetchone()
        return InvestigationReport.model_validate_json(row["report"]) if row else None


def _proposal(row: Row) -> Proposal:
    data = {k: row[k] for k in ("id", "version", "run_id", "description", "risk_class", "approval_status",
                                "proposal_hash", "expires_at")}
    data["parameters"] = json.loads(row["parameters"])
    data["target_scope"] = json.loads(row["target_scope"])
    data["evidence_ids"] = json.loads(row["evidence_ids"])
    data["policy_reasons"] = json.loads(row["policy_reasons"])
    return Proposal(**data)


def _decision(row: Row) -> ApprovalDecision:
    return ApprovalDecision(**{k: row[k] for k in row.keys()})


class ProposalRepository:
    """Versioned proposals and the approval decisions bound to them."""

    def __init__(self, db: Database):
        self._db = db

    def add(self, p: Proposal, created_at: datetime) -> None:
        with self._db.connect() as conn:
            self._insert(conn, p, created_at)

    @staticmethod
    def _insert(conn: Connection, p: Proposal, created_at: datetime) -> None:
        conn.execute(
            "INSERT INTO proposals (id, version, run_id, description, parameters, target_scope, risk_class,"
            " approval_status, proposal_hash, expires_at, created_at, evidence_ids, policy_reasons)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (p.id, p.version, p.run_id, p.description, json.dumps(p.parameters), json.dumps(p.target_scope),
             p.risk_class.value, p.approval_status.value, p.proposal_hash,
             _iso(p.expires_at) if p.expires_at else None, _iso(created_at),
             json.dumps(p.evidence_ids), json.dumps(p.policy_reasons)),
        )

    def add_revision(self, previous: Proposal, new: Proposal, created_at: datetime) -> bool:
        """Atomically supersede `previous` (it becomes EXPIRED, so its approval can never be reused)
        and store the new version. Returns False if `previous` was no longer the latest version."""
        with self._db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            latest = conn.execute("SELECT MAX(version) FROM proposals WHERE id = ?", (previous.id,)).fetchone()[0]
            if latest != previous.version:
                return False
            conn.execute("UPDATE proposals SET approval_status = ? WHERE id = ? AND version = ?",
                         (ApprovalStatus.EXPIRED.value, previous.id, previous.version))
            self._insert(conn, new, created_at)
            return True

    def get(self, proposal_id: str, version: int | None = None) -> Proposal | None:
        """The given version, or the latest one."""
        with self._db.connect() as conn:
            if version is None:
                row = conn.execute("SELECT * FROM proposals WHERE id = ? ORDER BY version DESC LIMIT 1",
                                   (proposal_id,)).fetchone()
            else:
                row = conn.execute("SELECT * FROM proposals WHERE id = ? AND version = ?",
                                   (proposal_id, version)).fetchone()
        return _proposal(row) if row else None

    def latest_for_run(self, run_id: str) -> list[Proposal]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT p.* FROM proposals p WHERE p.run_id = ? AND p.version ="
                " (SELECT MAX(version) FROM proposals WHERE id = p.id) ORDER BY p.created_at, p.id",
                (run_id,)).fetchall()
        return [_proposal(r) for r in rows]

    def set_status(self, proposal_id: str, version: int, expected: ApprovalStatus, new: ApprovalStatus) -> bool:
        with self._db.connect() as conn:
            cur = conn.execute(
                "UPDATE proposals SET approval_status = ? WHERE id = ? AND version = ? AND approval_status = ?",
                (new.value, proposal_id, version, expected.value))
            return cur.rowcount == 1

    def decision_for(self, proposal_id: str, proposal_hash: str) -> ApprovalDecision | None:
        with self._db.connect() as conn:
            row = conn.execute("SELECT * FROM approval_decisions WHERE proposal_id = ? AND proposal_hash = ?",
                               (proposal_id, proposal_hash)).fetchone()
        return _decision(row) if row else None

    def record_decision(self, d: ApprovalDecision, version: int, new_status: ApprovalStatus) -> bool:
        """Atomically store the decision AND move the proposal PENDING -> APPROVED/REJECTED.

        Returns False (and stores nothing) if the proposal is not PENDING at that version any more.
        """
        with self._db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute(
                "UPDATE proposals SET approval_status = ? WHERE id = ? AND version = ? AND proposal_hash = ?"
                " AND approval_status = ?",
                (new_status.value, d.proposal_id, version, d.proposal_hash, ApprovalStatus.PENDING.value))
            if cur.rowcount != 1:
                return False
            conn.execute(
                "INSERT INTO approval_decisions (id, proposal_id, proposal_hash, actor, decision, reason, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (d.id, d.proposal_id, d.proposal_hash, d.actor, d.decision.value, d.reason, _iso(d.created_at)))
            return True

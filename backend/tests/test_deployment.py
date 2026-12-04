"""Hosted deployment (Vercel): request-mode execution, recovery of runs whose worker died, database choice,
and the client address behind a proxy."""
import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.auth.bootstrap import signed_in_client
from app.auth.service import AuthConfig, AuthService, Role
from app.core.config import Settings
from app.llm.mock import MockProvider
from app.main import create_app
from app.services.services import STALE_GRACE_SECONDS
from app.storage.repositories import RunRepository
from app.workflow.engine import WorkflowLimits

BODY = {"title": "Slow responses on gpu-h21", "description": "No recent data.", "scenario_type": "stale_telemetry",
        "severity": "unknown", "affected_hosts": ["gpu-h21"]}


def abstaining(req):
    return {"observations": [], "hypotheses": [], "missing_evidence": ["more"], "next_test": None,
            "abstain": True, "abstain_reason": "not enough", "limitations": [], "document_citations": []}


@pytest.fixture
def provider():
    return MockProvider(abstaining)


@pytest.fixture
def app(tmp_path, provider):
    return create_app(str(tmp_path / "d.db"), provider=provider, run_execution="request")


def start(client):
    inc = client.post("/api/incidents", json=BODY).json()
    r = client.post(f"/api/incidents/{inc['id']}/runs")
    assert r.status_code == 202
    return inc, r.json()


def age(app, run_id, seconds):
    """Pretend the run was started `seconds` ago."""
    when = (datetime.now(timezone.utc) - timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    with app.state.db.connect() as conn:
        conn.execute("UPDATE runs SET started_at = ? WHERE id = ?", (when, run_id))


# ---------------- request-mode execution ----------------

def test_in_request_mode_a_start_only_queues_the_run(app):
    client = signed_in_client(app, role="operator")
    _, run = start(client)
    assert run["status"] == "CREATED"
    assert client.get(f"/api/runs/{run['id']}").json()["status"] == "CREATED"  # nothing ran after the response


def test_execute_does_the_work_in_the_request_and_returns_the_finished_run(app):
    client = signed_in_client(app, role="operator")
    _, run = start(client)
    r = client.post(f"/api/runs/{run['id']}/execute")
    assert r.status_code == 200 and r.json()["status"] == "ABSTAINED"
    events = [e["event_type"] for e in client.get(f"/api/runs/{run['id']}/events").json()["events"]]
    assert "stage_started" in events and events.count("run_created") == 1


def test_execute_is_safe_to_repeat(tmp_path):
    calls = []

    def counting(req):
        calls.append(1)
        return abstaining(req)

    app = create_app(str(tmp_path / "r.db"), provider=MockProvider(counting), run_execution="request")
    client = signed_in_client(app, role="operator")
    inc = client.post("/api/incidents", json={**BODY, "scenario_type": "inference_slowdown",
                                              "affected_hosts": ["gpu-h07"]}).json()
    run = client.post(f"/api/incidents/{inc['id']}/runs").json()
    first = client.post(f"/api/runs/{run['id']}/execute").json()
    second = client.post(f"/api/runs/{run['id']}/execute").json()
    assert first == second and len(calls) == 1


def test_only_operators_can_execute_and_unknown_runs_are_404(app):
    operator = signed_in_client(app, role="operator")
    _, run = start(operator)
    viewer = signed_in_client(app, role="viewer")
    assert viewer.post(f"/api/runs/{run['id']}/execute").status_code == 403
    assert TestClient(app).post(f"/api/runs/{run['id']}/execute").status_code == 401
    assert operator.post("/api/runs/run_missing/execute").status_code == 404


def test_background_mode_is_still_the_default(tmp_path):
    assert Settings().run_execution == "background"
    client = signed_in_client(create_app(str(tmp_path / "b.db"), provider=MockProvider(abstaining)), role="operator")
    _, run = start(client)
    assert client.get(f"/api/runs/{run['id']}").json()["status"] == "ABSTAINED"  # ran after the response
    assert client.post(f"/api/runs/{run['id']}/execute").json()["status"] == "ABSTAINED"  # harmless repeat


# ---------------- runs whose worker died ----------------

def test_a_run_older_than_its_time_limit_is_failed_when_read(app):
    client = signed_in_client(app, role="operator")
    _, run = start(client)
    limit = app.state.workflow_limits.max_run_seconds
    age(app, run["id"], limit + STALE_GRACE_SECONDS - 5)
    assert client.get(f"/api/runs/{run['id']}").json()["status"] == "CREATED"  # could still be alive
    age(app, run["id"], limit + STALE_GRACE_SECONDS + 5)
    got = client.get(f"/api/runs/{run['id']}").json()
    assert got["status"] == "FAILED" and got["error_code"] == "interrupted"
    events = client.get(f"/api/runs/{run['id']}/events").json()["events"]
    assert any(e["event_type"] == "stage_failed" and "interrupted" in (e["detail"] or "") for e in events)


def test_a_stale_run_does_not_block_a_new_start(app):
    client = signed_in_client(app, role="operator")
    inc, run = start(client)
    again = client.post(f"/api/incidents/{inc['id']}/runs")
    assert again.status_code == 200 and again.json()["id"] == run["id"]  # still in flight: same run
    age(app, run["id"], app.state.workflow_limits.max_run_seconds + STALE_GRACE_SECONDS + 1)
    fresh = client.post(f"/api/incidents/{inc['id']}/runs")
    assert fresh.status_code == 202 and fresh.json()["id"] != run["id"]


def test_a_fresh_run_is_never_closed_by_the_sweep(app):
    client = signed_in_client(app, role="operator")
    _, run = start(client)
    assert RunRepository(app.state.db).fail_interrupted(
        started_before=datetime.now(timezone.utc) - timedelta(seconds=1)) == []


def test_request_mode_startup_leaves_other_processes_runs_alone(tmp_path, provider):
    path = str(tmp_path / "s.db")
    first = create_app(path, provider=provider, run_execution="request")
    _, run = start(signed_in_client(first, role="operator"))
    with TestClient(create_app(path, provider=provider, run_execution="request")):  # runs the startup hook
        pass
    assert RunRepository(first.state.db).get(run["id"]).status.value == "CREATED"
    with TestClient(create_app(path, provider=provider)):  # background mode: one server owns every run
        pass
    assert RunRepository(first.state.db).get(run["id"]).status.value == "FAILED"


def test_a_short_time_limit_shortens_the_stale_cutoff(tmp_path, provider):
    app = create_app(str(tmp_path / "t.db"), provider=provider, run_execution="request",
                     workflow_limits=WorkflowLimits(max_run_seconds=5))
    client = signed_in_client(app, role="operator")
    _, run = start(client)
    age(app, run["id"], 5 + STALE_GRACE_SECONDS + 1)
    assert client.get(f"/api/runs/{run['id']}").json()["status"] == "FAILED"


# ---------------- database choice ----------------

def test_sqlite_is_used_unless_a_postgres_url_is_set(monkeypatch):
    assert Settings().database_target().endswith("fabricops.db")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:pw-123456@db.example/fabricops")
    s = Settings()
    assert s.database_target() == "postgresql://u:pw-123456@db.example/fabricops"
    assert "pw-123456" in s.all_secret_values()  # the password is redacted from logs
    monkeypatch.setenv("FABRICOPS_DATABASE_URL", "postgresql://other/db")
    assert Settings().database_target() == "postgresql://other/db"  # the FabricOps name wins


def test_the_admin_command_uses_the_configured_database(monkeypatch, capsys):
    from app import admin

    seen = []
    monkeypatch.setattr(admin, "Database", lambda target: seen.append(target) or admin.Database.__class__)
    monkeypatch.setattr(admin, "AuthService", lambda db: type("A", (), {"list_users": lambda self: []})())
    monkeypatch.setattr(admin, "describe", lambda db: "x")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:pw@db.example/fab")
    assert admin.main(["list-users"]) == 0
    assert seen == ["postgresql://u:pw@db.example/fab"]


@pytest.mark.sqlite_only  # the Postgres test run turns every SQLite path into Postgres
def test_the_admin_command_names_the_database_without_its_password():
    from app.admin import describe
    from app.storage.db import Database

    text = describe(Database("postgresql://owner:s3cret-pw@ep-x.neon.tech/neondb?sslmode=require"))
    assert text == "Postgres at ep-x.neon.tech/neondb" and "s3cret" not in text
    assert describe(Database("data/x.db")).startswith("SQLite file")


def test_on_vercel_a_missing_database_url_is_a_clear_error(monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    with pytest.raises(RuntimeError, match="needs a Postgres database"):
        Settings().database_target()


def test_the_database_url_never_appears_in_responses(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:secret-pw-98765@db.example/x")
    client = signed_in_client(create_app(str(tmp_path / "x.db")))
    for url in ("/health", "/openapi.json", "/api/auth/me"):
        assert "secret-pw-98765" not in client.get(url).text


# ---------------- the client address behind a proxy ----------------

def test_the_lockout_uses_the_proxy_header_when_configured(tmp_path, monkeypatch):
    monkeypatch.setenv("FABRICOPS_CLIENT_IP_HEADER", "x-real-ip")
    app = create_app(str(tmp_path / "ip.db"), auth_config=AuthConfig(max_failures=2))
    AuthService(app.state.db).create_user("alice", "correct horse battery", Role.VIEWER)
    client = TestClient(app)

    def login(name, ip):
        return client.post("/api/auth/login", json={"username": name, "password": "wrong password!!"},
                           headers={"x-real-ip": ip}).status_code

    assert login("nobody1", "203.0.113.1") == 401 and login("nobody2", "203.0.113.1") == 401
    assert login("nobody3", "203.0.113.1") == 429  # that address is locked
    assert login("nobody4", "203.0.113.2") == 401  # another client behind the same proxy is not


def test_without_the_setting_a_spoofed_header_is_ignored(tmp_path):
    app = create_app(str(tmp_path / "ip2.db"), auth_config=AuthConfig(max_failures=2))
    client = TestClient(app)
    for ip in ("198.51.100.1", "198.51.100.2"):
        client.post("/api/auth/login", json={"username": f"x-{ip}", "password": "wrong password!!"},
                    headers={"x-real-ip": ip})
    r = client.post("/api/auth/login", json={"username": "x-new", "password": "wrong password!!"},
                    headers={"x-real-ip": "198.51.100.3"})
    assert r.status_code == 429  # all from the same real address, whatever the header says


def test_the_dialect_neutral_sql_has_no_sqlite_only_statements():
    from pathlib import Path

    app_dir = Path(__file__).resolve().parents[1] / "app"
    for f in app_dir.rglob("*.py"):
        if f.name == "db.py":
            continue
        text = f.read_text(encoding="utf-8")
        for word in ("INSERT OR", "PRAGMA", "AUTOINCREMENT", "sqlite_master"):
            assert word not in text, (f, word)
    assert json.dumps  # keep the import used

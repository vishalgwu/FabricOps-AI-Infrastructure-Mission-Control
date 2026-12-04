"""Sign-in, roles, login throttling, usage limits and the admin CLI."""
import io
import json
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import admin
from app.auth.bootstrap import signed_in_client
from app.auth.limits import UsageLimits
from app.auth.passwords import (
    DUMMY_HASH,
    PasswordPolicyError,
    check_policy,
    hash_password,
    verify_password,
)
from app.auth.service import AuthConfig, AuthService, Role
from app.core.config import Settings, get_settings
from app.llm.mock import MockProvider
from app.main import create_app
from app.storage.db import Database

PASSWORD = "correct horse battery"
BODY = {"title": "Latency on gpu-h07", "description": "p95 latency rising", "scenario_type": "inference_slowdown",
        "severity": "high", "affected_hosts": ["gpu-h07"]}


def abstaining(req):
    return {"observations": [], "hypotheses": [], "missing_evidence": ["more data"], "next_test": None,
            "abstain": True, "abstain_reason": "not enough evidence", "limitations": [], "document_citations": []}


class Clock:
    def __init__(self):
        self.now = datetime.now(timezone.utc)

    def __call__(self):
        return self.now


@pytest.fixture
def app(tmp_path):
    return create_app(str(tmp_path / "a.db"), provider=MockProvider(abstaining))


def add_user(app, name="alice", role=Role.REVIEWER, password=PASSWORD):
    return AuthService(app.state.db).create_user(name, password, role)


def login(client, name="alice", password=PASSWORD):
    return client.post("/api/auth/login", json={"username": name, "password": password})


# ---------------- passwords ----------------

def test_passwords_are_salted_scrypt_hashes_and_verify():
    a, b = hash_password(PASSWORD), hash_password(PASSWORD)
    assert a.startswith("scrypt$") and a != b and PASSWORD not in a
    assert verify_password(PASSWORD, a) and not verify_password(PASSWORD + "x", a)


def test_malformed_hashes_never_verify():
    for stored in ("", "plain", "md5$x$y$z$a$b", "scrypt$x$8$1$AA==$AA=="):
        assert verify_password(PASSWORD, stored) is False


def test_password_policy_has_a_minimum_and_a_maximum():
    with pytest.raises(PasswordPolicyError):
        check_policy("short")
    with pytest.raises(PasswordPolicyError):
        check_policy("x" * 257)
    check_policy("x" * 12)


def test_the_dummy_hash_never_matches_anything_a_user_would_send():
    assert DUMMY_HASH.startswith("scrypt$") and not verify_password("", DUMMY_HASH)


# ---------------- login, me, logout ----------------

def test_login_me_and_logout(app):
    add_user(app)
    client = TestClient(app)
    r = login(client, "  Alice ")  # usernames are case-insensitive and trimmed
    assert r.status_code == 200
    body = r.json()
    assert body["token_type"] == "bearer" and body["user"] == {"username": "alice", "role": "reviewer"}
    assert body["expires_at"]
    auth = {"Authorization": f"Bearer {body['token']}"}
    assert client.get("/api/auth/me", headers=auth).json() == {"username": "alice", "role": "reviewer"}
    assert client.post("/api/auth/logout", headers=auth).status_code == 204
    assert client.get("/api/auth/me", headers=auth).status_code == 401


def test_the_token_is_stored_only_as_a_hash(app):
    add_user(app)
    token = login(TestClient(app)).json()["token"]
    with app.state.db.connect() as conn:  # works on SQLite and Postgres
        rows = [*conn.execute("SELECT * FROM sessions").fetchall(), *conn.execute("SELECT * FROM users").fetchall()]
    dump = repr([list(dict(r).values()) for r in rows])
    assert len(rows) == 2 and token not in dump and PASSWORD not in dump


def test_control_characters_in_the_username_are_refused_before_any_lookup(app):
    r = TestClient(app).post("/api/auth/login", json={"username": "ali\u0000ce", "password": PASSWORD})
    assert r.status_code == 422


def test_wrong_password_unknown_user_and_disabled_account_look_the_same(app):
    add_user(app)
    add_user(app, "bob", Role.VIEWER)
    AuthService(app.state.db).set_disabled("bob", True)
    client = TestClient(app)
    answers = [login(client, "alice", "wrong password here"), login(client, "nobody", PASSWORD),
               login(client, "bob", PASSWORD)]
    assert {r.status_code for r in answers} == {401}
    assert len({r.json()["error"]["message"] for r in answers}) == 1


def test_the_login_body_rejects_extra_fields(app):
    add_user(app)
    r = TestClient(app).post("/api/auth/login", json={"username": "alice", "password": PASSWORD, "role": "reviewer"})
    assert r.status_code == 422


@pytest.mark.parametrize("header", [None, "", "Bearer", "Bearer ", "Basic abc", "Bearer not-a-real-token"])
def test_every_api_route_needs_a_valid_token(app, header):
    client = TestClient(app)
    headers = {"Authorization": header} if header is not None else {}
    for url in ("/api/incidents", "/api/runs", "/api/scenarios", "/api/auth/me",
                "/api/documents/chunks/RB-KV-001:2.0:symptoms:0"):
        r = client.get(url, headers=headers)
        assert r.status_code == 401 and r.json()["error"]["code"] == "unauthenticated", url
    assert client.post("/api/incidents", json=BODY, headers=headers).status_code == 401


def test_health_and_login_are_open(app):
    client = TestClient(app)
    assert client.get("/health").status_code == 200
    assert login(client).status_code == 401  # reachable, just wrong


def test_sessions_expire(tmp_path):
    clock = Clock()
    app = create_app(str(tmp_path / "e.db"), clock=clock, auth_config=AuthConfig(session_ttl=timedelta(hours=1)))
    add_user(app)
    client = TestClient(app)
    auth = {"Authorization": f"Bearer {login(client).json()['token']}"}
    assert client.get("/api/auth/me", headers=auth).status_code == 200
    clock.now += timedelta(hours=1, seconds=1)
    r = client.get("/api/auth/me", headers=auth)
    assert r.status_code == 401 and "expired" in r.json()["error"]["message"]
    assert AuthService(app.state.db, clock=clock).purge_expired() == 1


def test_a_new_password_signs_the_user_out_everywhere(app):
    add_user(app)
    client = TestClient(app)
    auth = {"Authorization": f"Bearer {login(client).json()['token']}"}
    AuthService(app.state.db).set_password("alice", "another long password")
    assert client.get("/api/auth/me", headers=auth).status_code == 401
    assert login(client, password="another long password").status_code == 200


# ---------------- roles ----------------

def test_a_viewer_can_read_but_not_create_or_start(app):
    operator = signed_in_client(app, role="operator")
    inc = operator.post("/api/incidents", json=BODY).json()
    viewer = signed_in_client(app, role="viewer")
    assert viewer.get("/api/incidents").json()["total"] == 1
    assert viewer.get("/api/scenarios").status_code == 200
    r = viewer.post("/api/incidents", json=BODY)
    assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden"
    assert viewer.post(f"/api/incidents/{inc['id']}/runs").status_code == 403


def test_an_operator_records_who_created_and_started(app):
    operator = signed_in_client(app, role="operator", username="olga")
    inc = operator.post("/api/incidents", json=BODY).json()
    assert inc["created_by"] == "olga"
    run = operator.post(f"/api/incidents/{inc['id']}/runs").json()
    assert run["started_by"] == "olga"


def test_roles_are_ordered():
    from app.auth.service import User

    assert User("a", Role.REVIEWER).can(Role.OPERATOR) and User("a", Role.REVIEWER).can(Role.VIEWER)
    assert not User("a", Role.OPERATOR).can(Role.REVIEWER)
    assert not User("a", Role.REVIEWER, disabled=True).can(Role.VIEWER)


def test_usernames_are_validated_and_unique(app):
    svc = AuthService(app.state.db)
    for bad in ("ab", "Has Space", "x" * 40, "-leading", "semi;colon"):
        with pytest.raises(ValueError):
            svc.create_user(bad, PASSWORD, Role.VIEWER)
    svc.create_user("alice", PASSWORD, Role.VIEWER)
    with pytest.raises(ValueError, match="already exists"):
        svc.create_user("ALICE", PASSWORD, Role.VIEWER)
    with pytest.raises(ValueError, match="no user"):
        svc.set_role("nobody", Role.VIEWER)


# ---------------- login throttling ----------------

def test_repeated_failures_lock_the_username_with_retry_after(tmp_path):
    clock = Clock()
    app = create_app(str(tmp_path / "l.db"), clock=clock,
                     auth_config=AuthConfig(max_failures=3, lockout=timedelta(minutes=10)))
    add_user(app)
    client = TestClient(app)
    for _ in range(3):
        assert login(client, password="wrong password!!").status_code == 401
    r = login(client)  # even the right password is refused while locked
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"
    assert 0 < int(r.headers["Retry-After"]) <= 601
    clock.now += timedelta(minutes=10, seconds=1)
    assert login(client).status_code == 200


def test_a_successful_login_clears_earlier_failures(tmp_path):
    app = create_app(str(tmp_path / "c.db"), auth_config=AuthConfig(max_failures=3))
    add_user(app)
    client = TestClient(app)
    for _ in range(2):
        login(client, password="wrong password!!")
    assert login(client).status_code == 200
    for _ in range(2):
        login(client, password="wrong password!!")
    assert login(client).status_code == 200


def test_guessing_many_usernames_from_one_address_is_also_locked(tmp_path):
    app = create_app(str(tmp_path / "ip.db"), auth_config=AuthConfig(max_failures=3))
    add_user(app)
    client = TestClient(app)
    for name in ("user-one", "user-two", "user-three"):
        assert login(client, name).status_code == 401
    assert login(client).status_code == 429


def test_failures_outside_the_window_start_a_new_count(tmp_path):
    clock = Clock()
    app = create_app(str(tmp_path / "w.db"), clock=clock,
                     auth_config=AuthConfig(max_failures=2, failure_window=timedelta(minutes=5)))
    add_user(app)
    client = TestClient(app)
    login(client, password="wrong password!!")
    clock.now += timedelta(minutes=6)
    login(client, password="wrong password!!")
    assert login(client).status_code == 200


# ---------------- usage limits ----------------

def limited(tmp_path, **limits):
    base = dict(runs_per_user_per_hour=100, runs_per_user_per_day=100, incidents_per_user_per_day=100,
                model_runs_per_day=100, tokens_per_day=0)
    base.update(limits)
    return create_app(str(tmp_path / "u.db"), provider=MockProvider(abstaining), usage_limits=UsageLimits(**base))


def new_incident(client):
    return client.post("/api/incidents", json=BODY).json()["id"]


def start(client, inc, key=None):
    return client.post(f"/api/incidents/{inc}/runs", headers={"Idempotency-Key": key} if key else {})


def test_runs_per_user_per_hour(tmp_path):
    app = limited(tmp_path, runs_per_user_per_hour=2)
    alice = signed_in_client(app, role="operator", username="alice")
    for _ in range(2):
        assert start(alice, new_incident(alice)).status_code == 202
    r = start(alice, new_incident(alice))
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"
    assert r.headers["Retry-After"] == "3600" and "last hour" in r.json()["error"]["message"]
    bob = signed_in_client(app, role="operator", username="bob")  # limits are per user
    assert start(bob, new_incident(bob)).status_code == 202


def test_runs_per_user_per_day(tmp_path):
    app = limited(tmp_path, runs_per_user_per_day=1)
    alice = signed_in_client(app, role="operator", username="alice")
    assert start(alice, new_incident(alice)).status_code == 202
    r = start(alice, new_incident(alice))
    assert r.status_code == 429 and "today" in r.json()["error"]["message"]
    assert 0 < int(r.headers["Retry-After"]) <= 86401


def test_model_runs_per_day_is_shared_by_everyone(tmp_path):
    app = limited(tmp_path, model_runs_per_day=1)
    alice = signed_in_client(app, role="operator", username="alice")
    assert start(alice, new_incident(alice)).status_code == 202
    bob = signed_in_client(app, role="operator", username="bob")
    r = start(bob, new_incident(bob))
    assert r.status_code == 429 and r.json()["error"]["code"] == "budget_exhausted"


def test_token_budget_counts_recorded_usage(tmp_path):
    app = limited(tmp_path, tokens_per_day=150)  # the mock reports 100 input + 50 output tokens per call
    alice = signed_in_client(app, role="operator", username="alice")
    run = start(alice, new_incident(alice)).json()
    for _ in range(50):
        got = alice.get(f"/api/runs/{run['id']}").json()
        if got["status"] not in ("CREATED", "RUNNING"):
            break
        time.sleep(0.05)
    assert got["input_tokens"] == 100 and got["output_tokens"] == 50
    r = start(alice, new_incident(alice))
    assert r.status_code == 429 and r.json()["error"]["code"] == "budget_exhausted"
    assert "token budget" in r.json()["error"]["message"]


def test_a_replayed_start_does_not_use_up_a_limit(tmp_path):
    app = limited(tmp_path, runs_per_user_per_hour=1)
    alice = signed_in_client(app, role="operator", username="alice")
    inc = new_incident(alice)
    first = start(alice, inc, key="k-1")
    assert first.status_code == 202
    again = start(alice, inc, key="k-1")
    assert again.status_code == 200 and again.json()["id"] == first.json()["id"]


def test_incidents_per_user_per_day(tmp_path):
    app = limited(tmp_path, incidents_per_user_per_day=2)
    alice = signed_in_client(app, role="operator", username="alice")
    for _ in range(2):
        assert alice.post("/api/incidents", json=BODY).status_code == 201
    r = alice.post("/api/incidents", json=BODY)
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"


def test_zero_turns_a_limit_off(tmp_path):
    app = limited(tmp_path, runs_per_user_per_hour=0, runs_per_user_per_day=0, model_runs_per_day=0)
    alice = signed_in_client(app, role="operator", username="alice")
    for _ in range(3):
        assert start(alice, new_incident(alice)).status_code == 202


def test_limits_come_from_settings():
    s = Settings(runs_per_user_per_hour=3, runs_per_user_per_day=4, incidents_per_user_per_day=5,
                 model_runs_per_day=6, tokens_per_day=7)
    assert UsageLimits.from_settings(s) == UsageLimits(3, 4, 5, 6, 7)


# ---------------- settings: API docs ----------------

def test_api_docs_can_be_hidden(tmp_path, monkeypatch):
    monkeypatch.setenv("FABRICOPS_EXPOSE_API_DOCS", "false")
    get_settings.cache_clear()
    try:
        client = TestClient(create_app(str(tmp_path / "d.db")))
        assert client.get("/docs").status_code == 404 and client.get("/openapi.json").status_code == 404
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
    assert TestClient(create_app(str(tmp_path / "d2.db"))).get("/docs").status_code == 200


# ---------------- admin CLI ----------------

def cli(db, *argv, stdin=None, monkeypatch=None, capsys=None):
    if stdin is not None:
        monkeypatch.setattr("sys.stdin", io.StringIO(stdin))
    code = admin.main(list(argv), db=db)
    return code, capsys.readouterr().out


def test_admin_cli_manages_accounts(tmp_path, monkeypatch, capsys):
    db = Database(str(tmp_path / "cli.db"))

    def run(*a, stdin=None):
        return cli(db, *a, stdin=stdin, monkeypatch=monkeypatch, capsys=capsys)

    assert run("list-users")[1].startswith("No users yet")
    assert run("create-user", "alice", "--role", "operator", "--password-stdin", stdin=PASSWORD + "\n")[0] == 0
    assert "alice" in run("list-users")[1] and "operator" in run("list-users")[1]
    assert run("set-role", "alice", "reviewer")[0] == 0
    assert AuthService(db).get_user("alice").role == Role.REVIEWER
    assert run("disable-user", "alice")[0] == 0 and AuthService(db).get_user("alice").disabled
    assert run("enable-user", "alice")[0] == 0 and not AuthService(db).get_user("alice").disabled
    assert run("set-password", "alice", "--password-stdin", stdin="a new long password\n")[0] == 0
    assert AuthService(db).login("alice", "a new long password", "test")[1].username == "alice"


def test_admin_cli_reports_errors_without_a_traceback(tmp_path, monkeypatch, capsys):
    db = Database(str(tmp_path / "cli.db"))
    code, out = cli(db, "create-user", "alice", "--password-stdin", stdin="short\n",
                    monkeypatch=monkeypatch, capsys=capsys)
    assert code == 1 and out.startswith("Error:") and "12" in out
    code, out = cli(db, "set-role", "nobody", "viewer", monkeypatch=monkeypatch, capsys=capsys)
    assert code == 1 and "no user" in out


def test_admin_cli_never_prints_the_password(tmp_path, monkeypatch, capsys):
    db = Database(str(tmp_path / "cli.db"))
    _, out = cli(db, "create-user", "alice", "--password-stdin", stdin=PASSWORD + "\n",
                 monkeypatch=monkeypatch, capsys=capsys)
    assert PASSWORD not in out and json.dumps(PASSWORD) not in out


def test_the_browser_may_read_retry_after_across_origins(app):
    r = TestClient(app).get("/health", headers={"Origin": "http://localhost:5173"})
    assert "retry-after" in r.headers.get("access-control-expose-headers", "").lower()

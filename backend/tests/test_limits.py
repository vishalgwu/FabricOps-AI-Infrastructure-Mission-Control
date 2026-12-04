"""Usage limits. There is no sign-in, so these are what protect the model bill on an open site.

"Per user" limits count per visitor, told apart by a keyed hash of the network address. To act as two different
visitors in one test, the app is told to read the address from a proxy header, and each client sends its own.
"""
import time

from fastapi.testclient import TestClient

from app.access import VISITOR_HEADER, visitor_client
from app.core.config import Settings, get_settings
from app.limits import UsageLimits
from app.llm.mock import MockProvider
from app.main import create_app

BODY = {"title": "Latency on gpu-h07", "description": "p95 latency rising", "scenario_type": "inference_slowdown",
        "severity": "high", "affected_hosts": ["gpu-h07"]}


def abstaining(req):
    return {"observations": [], "hypotheses": [], "missing_evidence": ["more data"], "next_test": None,
            "abstain": True, "abstain_reason": "not enough evidence", "limitations": [], "document_citations": []}


def limited(tmp_path, **limits):
    base = dict(runs_per_user_per_hour=100, runs_per_user_per_day=100, incidents_per_user_per_day=100,
                model_runs_per_day=100, tokens_per_day=0)
    base.update(limits)
    app = create_app(str(tmp_path / "u.db"), provider=MockProvider(abstaining), usage_limits=UsageLimits(**base))
    app.state.client_ip_header = "x-real-ip"
    return app


def visitor_at(app, address):
    client = visitor_client(app)
    client.headers["x-real-ip"] = address
    return client


def new_incident(client):
    return client.post("/api/incidents", json=BODY).json()["id"]


def start(client, inc, key=None):
    return client.post(f"/api/incidents/{inc}/runs", headers={"Idempotency-Key": key} if key else {})


def test_runs_per_user_per_hour(tmp_path):
    app = limited(tmp_path, runs_per_user_per_hour=2)
    alice = visitor_at(app, "203.0.113.1")
    for _ in range(2):
        assert start(alice, new_incident(alice)).status_code == 202
    r = start(alice, new_incident(alice))
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"
    assert r.headers["Retry-After"] == "3600" and "last hour" in r.json()["error"]["message"]
    bob = visitor_at(app, "203.0.113.2")  # limits are per visitor
    assert start(bob, new_incident(bob)).status_code == 202


def test_runs_per_user_per_day(tmp_path):
    app = limited(tmp_path, runs_per_user_per_day=1)
    alice = visitor_at(app, "203.0.113.1")
    assert start(alice, new_incident(alice)).status_code == 202
    r = start(alice, new_incident(alice))
    assert r.status_code == 429 and "today" in r.json()["error"]["message"]
    assert 0 < int(r.headers["Retry-After"]) <= 86401


def test_model_runs_per_day_is_shared_by_everyone(tmp_path):
    app = limited(tmp_path, model_runs_per_day=1)
    alice = visitor_at(app, "203.0.113.1")
    assert start(alice, new_incident(alice)).status_code == 202
    bob = visitor_at(app, "203.0.113.2")
    r = start(bob, new_incident(bob))
    assert r.status_code == 429 and r.json()["error"]["code"] == "budget_exhausted"


def test_token_budget_counts_recorded_usage(tmp_path):
    app = limited(tmp_path, tokens_per_day=150)  # the mock reports 100 input + 50 output tokens per call
    alice = visitor_at(app, "203.0.113.1")
    run = start(alice, new_incident(alice)).json()
    for _ in range(50):
        got = alice.get(f"/api/runs/{run['id']}").json()
        if got["status"] not in ("CREATED", "RUNNING"):
            break
        time.sleep(0.05)
    assert got["input_tokens"] == 100 and got["output_tokens"] == 50
    r = start(visitor_at(app, "203.0.113.9"), new_incident(alice))  # a different visitor: the budget is shared
    assert r.status_code == 429 and r.json()["error"]["code"] == "budget_exhausted"
    assert "token budget" in r.json()["error"]["message"]


def test_a_replayed_start_does_not_use_up_a_limit(tmp_path):
    app = limited(tmp_path, runs_per_user_per_hour=1)
    alice = visitor_at(app, "203.0.113.1")
    inc = new_incident(alice)
    first = start(alice, inc, key="k-1")
    assert first.status_code == 202
    again = start(alice, inc, key="k-1")
    assert again.status_code == 200 and again.json()["id"] == first.json()["id"]


def test_incidents_per_user_per_day(tmp_path):
    app = limited(tmp_path, incidents_per_user_per_day=2)
    alice = visitor_at(app, "203.0.113.1")
    for _ in range(2):
        assert alice.post("/api/incidents", json=BODY).status_code == 201
    r = alice.post("/api/incidents", json=BODY)
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"


def test_zero_turns_a_limit_off(tmp_path):
    app = limited(tmp_path, runs_per_user_per_hour=0, runs_per_user_per_day=0, model_runs_per_day=0)
    alice = visitor_at(app, "203.0.113.1")
    for _ in range(3):
        assert start(alice, new_incident(alice)).status_code == 202


def test_limits_come_from_settings():
    s = Settings(runs_per_user_per_hour=3, runs_per_user_per_day=4, incidents_per_user_per_day=5,
                 model_runs_per_day=6, tokens_per_day=7)
    assert UsageLimits.from_settings(s) == UsageLimits(3, 4, 5, 6, 7)


def test_the_defaults_are_low_because_the_site_is_open(monkeypatch):
    for name in ("RUNS_PER_USER_PER_HOUR", "RUNS_PER_USER_PER_DAY", "INCIDENTS_PER_USER_PER_DAY",
                 "MODEL_RUNS_PER_DAY", "TOKENS_PER_DAY"):
        monkeypatch.delenv(f"FABRICOPS_{name}", raising=False)
    s = Settings(_env_file=None)
    assert (s.runs_per_user_per_hour, s.runs_per_user_per_day, s.model_runs_per_day, s.tokens_per_day) == \
        (5, 15, 20, 200_000)


def test_old_sign_in_settings_are_ignored(monkeypatch):
    """A deployment may still have the variables of the removed sign-in; they must not break start-up."""
    monkeypatch.setenv("FABRICOPS_SESSION_HOURS", "12")
    monkeypatch.setenv("FABRICOPS_LOGIN_MAX_FAILURES", "5")
    assert Settings(_env_file=None).app_name == "FabricOps"


def test_only_a_hash_of_the_address_is_stored(tmp_path):
    app = limited(tmp_path)
    client = visitor_at(app, "203.0.113.77")
    inc = client.post("/api/incidents", json=BODY).json()
    assert inc["created_by"].startswith("visitor-") and "203.0.113.77" not in inc["created_by"]
    run = start(client, inc["id"]).json()
    assert "203.0.113.77" not in str(client.get(f"/api/runs/{run['id']}").json())


def test_reading_needs_no_name_but_changing_does(tmp_path):
    client = TestClient(limited(tmp_path))
    assert client.get("/api/incidents").status_code == 200
    r = client.post("/api/incidents", json=BODY)
    assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden"
    assert client.post("/api/incidents", json=BODY, headers={VISITOR_HEADER: "Owner"}).status_code == 201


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


def test_the_browser_may_read_retry_after_across_origins(tmp_path):
    r = TestClient(limited(tmp_path)).get("/health", headers={"Origin": "http://localhost:5173"})
    assert "retry-after" in r.headers.get("access-control-expose-headers", "").lower()

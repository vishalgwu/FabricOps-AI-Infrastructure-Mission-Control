"""Real data: the scenario replayed from Alibaba's public GPU trace, its importer, and the real/synthetic label."""
import copy
import json

import pytest

from app.auth.bootstrap import signed_in_client
from app.domain.fixture_loader import FIXTURE_DIR, load_fixture
from app.importers.alibaba_gpu_2020 import (
    SliceError,
    build_fixture,
    read_samples,
    read_specs,
)
from app.llm.demo import _package
from app.llm.mock import MockProvider
from app.main import create_app
from app.schemas.fixtures import ScenarioFixture
from app.tools.telemetry import DEFAULT_FRESHNESS

REAL = FIXTURE_DIR / "s4_real_gpu_trace.json"
AFFECTED = "t4-198908d1"


@pytest.fixture(scope="module")
def real():
    return load_fixture(REAL)


# ---------------- the committed slice ----------------

def test_the_real_slice_is_labelled_real_everywhere_and_credits_its_source(real):
    assert real.synthetic is False and real.incident.synthetic is False
    assert all(h.synthetic is False for h in real.hosts)
    assert real.data_notice.startswith("REAL DATA") and "CC BY 4.0" in real.data_notice
    src = real.source
    assert src.license == "CC BY 4.0" and "alibaba/clusterdata" in str(src.url)
    assert any("sha256" in f for f in src.files) and len(src.modifications) >= 5
    assert real.logs == []  # the trace has no logs; nothing was made up


def test_the_slice_compares_the_affected_host_with_same_type_peers(real):
    assert real.incident.affected_hosts == [AFFECTED]
    assert {h.id for h in real.hosts} == {AFFECTED, "t4-01cb9295", "t4-1df159a8", "t4-fa81e4f2"}
    assert {c.settings["gpu_type"] for c in real.configs} == {"T4"}
    assert {m.metric for m in real.metrics} == {"gpu_utilization", "cpu_utilization", "load_average_1m",
                                               "co_located_workers"}


def test_every_host_has_a_reading_fresh_enough_for_an_investigation(real):
    for host in real.hosts:
        newest = max(m.observed_at for m in real.metrics if m.host_id == host.id)
        assert real.reference_time - newest <= DEFAULT_FRESHNESS, host.id


# ---------------- the importer ----------------

SPEC = [["aaaaaaaa1", "T4", "96", "512", "2"], ["bbbbbbbb2", "T4", "96", "512", "2"],
        ["cccccccc3", "CPU", "96", "512", "0"]]


def metric_row(machine, start, end, gpu="40", cpu="20", load="10", workers="3"):
    return ["w", machine, str(start), str(end), "0.1", "1", "2", gpu, load, "1000", workers, cpu]


def test_the_importer_divides_gpu_by_gpu_count_and_skips_what_it_cannot_trust():
    specs = read_specs(SPEC)
    rows = [
        metric_row("aaaaaaaa1", 9000, 9500, gpu="150"),             # 75% per GPU on a 2-GPU machine
        metric_row("aaaaaaaa1", 9000, 9900, gpu="250"),             # 125% per GPU: impossible, skipped
        metric_row("aaaaaaaa1", 1000, 9800),                       # ran longer than the window: skipped
        metric_row("aaaaaaaa1", 9000, 9700, cpu=""),               # blank value: skipped
        metric_row("aaaaaaaa1", 100, 200),                         # ended before the slice: ignored
        metric_row("bbbbbbbb2", 9100, 9950, gpu="80"),
        metric_row("dddddddd4", 9100, 9950),                       # another machine: ignored
    ]
    samples, skipped = read_samples(rows, specs, {"aaaaaaaa1", "bbbbbbbb2"}, as_of=10000, window=3600)
    assert [(s.machine, s.gpu_per_gpu_pct) for s in samples] == [("aaaaaaaa1", 75.0), ("bbbbbbbb2", 40.0)]
    assert skipped == {"blank_value": 1, "over_100_percent": 1, "longer_than_window": 1}
    fx = build_fixture(specs, samples, skipped, "aaaaaaaa1", ["bbbbbbbb2"], as_of=10000, window=3600)
    parsed = ScenarioFixture.model_validate(fx)
    assert parsed.synthetic is False and parsed.incident.affected_hosts == ["t4-aaaaaaaa"]
    assert parsed.reference_time.isoformat() == "1970-01-01T02:46:40+00:00"  # trace second 10000
    assert "blank value: 1" in " ".join(parsed.source.modifications)


def test_the_importer_refuses_a_slice_it_cannot_build_honestly():
    specs = read_specs(SPEC)
    samples, skipped = read_samples([metric_row("aaaaaaaa1", 9000, 9500)], specs, {"aaaaaaaa1", "bbbbbbbb2"},
                                    10000, 3600)
    with pytest.raises(SliceError, match="no usable samples"):
        build_fixture(specs, samples, skipped, "aaaaaaaa1", ["bbbbbbbb2"], 10000, 3600)
    with pytest.raises(SliceError, match="no GPU"):
        build_fixture(specs, samples, skipped, "aaaaaaaa1", ["cccccccc3"], 10000, 3600)
    with pytest.raises(SliceError, match="not in pai_machine_spec"):
        build_fixture(specs, samples, skipped, "aaaaaaaa1", ["zzzz"], 10000, 3600)


# ---------------- the label cannot be faked or dropped ----------------

def raw():
    return json.loads(REAL.read_text(encoding="utf-8"))


@pytest.mark.parametrize("change, message", [
    (lambda d: d.pop("source"), "must name its data source"),
    (lambda d: d["incident"].update(synthetic=True), "incident must be marked synthetic: false"),
    (lambda d: d["hosts"][0].update(synthetic=True), "must be marked synthetic: false"),
    (lambda d: d.update(data_notice="Data from a cluster."), "must say REAL"),
    (lambda d: d.update(synthetic=True), "must say SYNTHETIC"),
])
def test_a_mislabelled_fixture_is_rejected(change, message):
    d = copy.deepcopy(raw())
    change(d)
    with pytest.raises(ValueError, match=message):
        ScenarioFixture.model_validate(d)


# ---------------- end to end ----------------

def careful_answer(req):
    pkg = _package(req)
    ev = {(e["host_id"], e["payload"]["metric"]): e["id"] for e in pkg["evidence"] if e["source_type"] == "metric"}
    peer = next(h for h in pkg["allowed_hosts"] if h != AFFECTED)
    return {
        "observations": [{"statement": f"{AFFECTED} shows high CPU use and low GPU use; {peer} does not.",
                          "evidence_ids": [ev[(AFFECTED, "cpu_utilization")], ev[(peer, "cpu_utilization")]]}],
        "hypotheses": [{"statement": "A CPU-bound input pipeline may have been starving the GPUs.",
                        "supporting_evidence_ids": [ev[(AFFECTED, "load_average_1m")]],
                        "opposing_evidence_ids": [], "counterevidence": ["The trace has no logs."],
                        "confidence": "low", "uncertainty": "Which jobs ran is unknown.", "citations": []}],
        "missing_evidence": ["job-level CPU and data-loading metrics"],
        "next_test": {"description": f"Compare per-job CPU use on {AFFECTED} in the trace's sensor table.",
                      "target_scope": [AFFECTED], "risk_class": "read_only_diagnostic"},
        "abstain": False, "abstain_reason": "", "limitations": [], "document_citations": [],
    }


def test_a_real_trace_investigation_runs_end_to_end_and_stays_labelled_real(tmp_path, real):
    provider = MockProvider(careful_answer)
    client = signed_in_client(create_app(str(tmp_path / "real.db"), provider=provider), role="operator")
    info = next(s for s in client.get("/api/scenarios").json() if s["scenario_type"] == "real_gpu_trace")
    inc = client.post("/api/incidents", json={
        "title": info["title"], "description": info["description"], "scenario_type": "real_gpu_trace",
        "severity": info["severity"], "affected_hosts": info["suggested_affected_hosts"]}).json()
    assert inc["synthetic"] is False  # the incident takes its label from the scenario's data
    run = client.post(f"/api/incidents/{inc['id']}/runs").json()
    run = client.get(f"/api/runs/{run['id']}").json()
    assert run["status"] == "COMPLETE" and provider.calls == 1  # fresh data: the model was asked

    system, user = provider.requests[0].system, provider.requests[0].user
    assert "REPLAYED from a public historical cluster trace" in system
    assert '"synthetic": false' in user and "DS-ALI-2020" in user  # the data notes were retrieved
    evidence = client.get(f"/api/runs/{run['id']}/evidence").json()
    records = evidence["items"] if isinstance(evidence, dict) else evidence
    assert records and all(r["synthetic"] is False for r in records)
    report = client.get(f"/api/runs/{run['id']}/report").json()
    assert any("real but historical" in x for x in report["limitations"])
    assert not any("All data is synthetic" in x for x in report["limitations"])


def test_synthetic_scenarios_still_say_synthetic(tmp_path):
    client = signed_in_client(create_app(str(tmp_path / "s.db"), provider=MockProvider("{}")), role="operator")
    inc = client.post("/api/incidents", json={"title": "t", "description": "d", "scenario_type": "stale_telemetry",
                                              "affected_hosts": ["gpu-h21"]}).json()
    assert inc["synthetic"] is True
    run = client.post(f"/api/incidents/{inc['id']}/runs").json()
    report = client.get(f"/api/runs/{run['id']}/report").json()
    assert "All data is synthetic." in report["limitations"]


def test_a_long_incident_description_still_retrieves_documentation():
    from app.retrieval.models import MAX_QUERY_CHARS
    from app.workflow.engine import search_query

    q = search_query("KV cache pressure", "latency " * 400)
    assert len(q) <= MAX_QUERY_CHARS and q.startswith("KV cache pressure.") and not q.endswith("laten")
    assert search_query("Short", "one  two\nthree") == "Short. one two three"


# ---------------- a narrow repair of one copying slip (seen from gpt-4.1 on this slice) ----------------

def run_real(tmp_path, answer):
    provider = MockProvider(answer)
    client = signed_in_client(create_app(str(tmp_path / "fix.db"), provider=provider), role="operator")
    info = next(s for s in client.get("/api/scenarios").json() if s["scenario_type"] == "real_gpu_trace")
    inc = client.post("/api/incidents", json={
        "title": info["title"], "description": info["description"], "scenario_type": "real_gpu_trace",
        "severity": "unknown", "affected_hosts": [AFFECTED]}).json()
    run = client.post(f"/api/incidents/{inc['id']}/runs").json()
    return client, client.get(f"/api/runs/{run['id']}").json()


def citing(*ids):
    def answer(req):
        a = careful_answer(req)
        a["hypotheses"][0]["citations"] = list(ids)
        return a
    return answer


def test_a_document_id_missing_only_its_chunk_number_is_corrected_and_disclosed(tmp_path):
    client, run = run_real(tmp_path, citing("DS-ALI-2020:1.0:what-the-trace-cannot-tell-you"))
    assert run["status"] == "COMPLETE"
    report = client.get(f"/api/runs/{run['id']}/report").json()
    assert report["hypotheses"][0]["citations"] == ["DS-ALI-2020:1.0:what-the-trace-cannot-tell-you:0"]
    assert any("was read as 'DS-ALI-2020:1.0:what-the-trace-cannot-tell-you:0'" in x for x in report["limitations"])


@pytest.mark.parametrize("bad", [
    "DS-ALI-2020:1.0",                             # matches several passages: ambiguous
    "DS-ALI-2020:1.0:what-the-trace-cannot-tell",  # a different, unknown section
    "RB-NET-001:1.0:symptoms",                     # not retrieved for this run
])
def test_any_other_unknown_document_id_is_still_rejected(tmp_path, bad):
    _, run = run_real(tmp_path, citing(bad))
    assert run["status"] == "FAILED" and run["error_code"] == "model_output_rejected"


def test_an_observation_without_evidence_is_still_rejected(tmp_path):
    def answer(req):
        a = careful_answer(req)
        a["observations"].append({"statement": "No logs are available.", "evidence_ids": []})
        return a
    _, run = run_real(tmp_path, answer)
    assert run["status"] == "FAILED" and run["error_code"] == "model_output_rejected"


def test_the_prompt_says_to_copy_ids_exactly_and_where_absences_go():
    from app.llm.prompt import SYSTEM_PROMPT

    assert "character for character" in SYSTEM_PROMPT and '":0"' in SYSTEM_PROMPT
    assert "never an observation" in SYSTEM_PROMPT

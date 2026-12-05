"""Real data: the three scenarios replayed from Microsoft's public Philly GPU cluster trace (2017), and their importer."""
from datetime import datetime, timezone

import pytest

from app.access import visitor_client
from app.domain.fixture_loader import FIXTURE_DIR, load_fixture
from app.importers.philly_2017 import (
    SLICES,
    Collected,
    Slice,
    SliceError,
    build_fixture,
    collect,
    job_events,
    to_utc,
)
from app.llm.demo import _package
from app.llm.mock import MockProvider
from app.main import create_app
from app.tools.telemetry import DEFAULT_FRESHNESS

IDS = [s.scenario_id for s in SLICES]


@pytest.fixture(scope="module", params=IDS)
def fx(request):
    return load_fixture(FIXTURE_DIR / f"{request.param}.json")


# ---------------- the committed slices ----------------

def test_every_philly_slice_is_labelled_real_and_credits_its_source(fx):
    assert fx.synthetic is False and fx.incident.synthetic is False
    assert all(h.synthetic is False for h in fx.hosts)
    assert fx.data_notice.startswith("REAL DATA") and "CC BY 4.0" in fx.data_notice
    assert fx.source.license == "CC BY 4.0" and "msr-fiddle/philly-traces" in str(fx.source.url)
    assert any("sha256" in f for f in fx.source.files)
    assert fx.incident.scenario_type.value.startswith("real_")
    assert "(real trace)" in fx.incident.title and "no record of causes" in fx.incident.description


def test_every_host_has_fresh_readings_and_the_gpu_count_comes_from_the_readings(fx):
    for host in fx.hosts:
        newest = max(m.observed_at for m in fx.metrics if m.host_id == host.id)
        assert fx.reference_time - newest <= DEFAULT_FRESHNESS, host.id
    for cfg in fx.configs:  # the machine list is not trusted for the GPU count; the readings are
        assert int(cfg.settings["gpu_count_reporting"]) == 8
    assert all(h.id.startswith("philly-m") for h in fx.hosts)


def test_affected_hosts_get_per_gpu_series_and_peers_only_the_mean(fx):
    affected = set(fx.incident.affected_hosts)
    per_gpu = {m.host_id for m in fx.metrics if m.source.endswith(tuple(f"gpu{g}" for g in range(8)))}
    assert per_gpu == affected
    assert len({m.host_id for m in fx.metrics}) == len(fx.hosts) > len(affected)  # there are peers to compare with


def test_the_logs_are_derived_from_the_job_log_and_say_so(fx):
    assert fx.logs and all(r.source == "philly-2017/cluster_job_log (derived)" for r in fx.logs)
    assert all("job application_" in r.message for r in fx.logs)


def test_the_crash_loop_slice_shows_failures_only_on_the_affected_machine():
    fx = load_fixture(FIXTURE_DIR / "s5_real_job_crash_loop.json")
    bad = [r for r in fx.logs if r.level in ("warning", "error")]
    assert len(bad) >= 20 and {r.host_id for r in bad} == {"philly-m192"}


def test_the_idle_slice_shows_the_drop_to_zero_while_the_job_still_holds_the_gpus():
    fx = load_fixture(FIXTURE_DIR / "s7_real_idle_allocated_gpus.json")
    mean = sorted((m.observed_at, m.value) for m in fx.metrics
                  if m.host_id == "philly-m402" and "mean of" in m.source)
    assert mean[0][1] > 80 and all(v == 0 for _, v in mean[-6:])
    held = [r for r in fx.logs if r.host_id == "philly-m402"]
    assert len(held) == 1 and "already running" in held[0].message and "gpu7" in held[0].message


# ---------------- the importer ----------------

S = Slice("t", "real_job_crash_loop", "T-1", ("m1",), ("m2",), "2017-11-10 23:00:00", "PST", "on {affected}")


def test_local_trace_times_are_converted_to_utc():
    assert to_utc("2017-11-10 23:00:00", "PST") == datetime(2017, 11, 11, 7, tzinfo=timezone.utc)
    assert to_utc("2017-10-15 08:30:00", "PDT") == datetime(2017, 10, 15, 15, 30, tzinfo=timezone.utc)


def gpu_line(t, m, values, tz="PST"):
    return f"{t} {tz},{m}," + ",".join(values) + "\n"


def lines_for(m, values_by_minute):
    return [gpu_line(f"2017-11-10 22:{i:02d}:00", m, v) for i, v in enumerate(values_by_minute)]


def test_collect_averages_only_the_gpus_that_report_and_skips_other_time_zones():
    g = lines_for("m1", [["50", "100", "NA", "NA", "", "", "", ""]] * 60)
    g.append(gpu_line("2017-11-10 22:30:00", "m1", ["0"] * 8, tz="PDT"))  # wrong zone for this slice: ignored
    c = collect(g, [], [S])["t"]
    assert c.minutes["m1"] == 60
    assert c.reporting["m1"] == {(0, 1)}
    assert all(v == 75 for b in range(12) for v in c.gpu[("m1", b)])


def job(status, attempts):
    return {"jobid": "application_1", "user": "u1", "vc": "vc1", "status": status, "attempts": [
        {"start_time": s, "end_time": e, "detail": [{"ip": m, "gpus": ["gpu0", "gpu1"]}]} for s, e, m in attempts]}


def test_job_attempts_become_log_records_with_honest_levels():
    ev = job_events([
        job("Failed", [("2017-11-10 22:05:00", "2017-11-10 22:10:00", "m1"),
                       ("2017-11-10 22:20:00", "2017-11-10 22:25:00", "m1")]),
        job("Pass", [("2017-11-09 00:00:00", "2017-11-12 00:00:00", "m2")]),
        job("Pass", [("2017-11-09 00:00:00", "None", "m2")]),  # an unknown end is not "already running"
    ], S)
    m1 = [(e["level"], e["message"]) for e in ev["m1"]]
    assert [lvl for lvl, _ in m1] == ["info", "warning", "info", "error"]
    assert "scheduled again" in m1[1][1] and "final status is Failed" in m1[3][1]
    assert len(ev["m2"]) == 1 and "already running" in ev["m2"][0]["message"]


def full_collected(minutes=60, gpus=(0, 1)):
    c = Collected()
    for m in ("m1", "m2"):
        c.minutes[m] = minutes
        c.reporting[m].add(gpus)
        for b in range(12):
            c.gpu[(m, b)] = [50.0]
            c.cpu[(m, b)] = [10.0]
            for g in gpus:
                c.per_gpu[(m, b, g)] = [50.0]
    return c


MACHINES = {"m1": (2, "24GB"), "m2": (2, "24GB")}


def test_the_importer_builds_a_valid_fixture_from_consistent_data():
    d = build_fixture(S, full_collected(), {}, MACHINES)
    assert d["synthetic"] is False and d["incident"]["affected_hosts"] == ["philly-m1"]


@pytest.mark.parametrize("change, message", [
    (lambda c, e, m: m.pop("m2"), "not in cluster_machine_list"),
    (lambda c, e, m: c.minutes.update(m1=30), "only 30 minutes"),
    (lambda c, e, m: c.reporting["m1"].add((0,)), "reporting GPUs changes"),
    (lambda c, e, m: e.update(m1=[{"level": "info", "observed_at": None, "message": "job x using gpu5"}]),
     "report no readings"),
])
def test_the_importer_refuses_a_slice_it_cannot_build_honestly(change, message):
    c, events, machines = full_collected(), {}, dict(MACHINES)
    change(c, events, machines)
    with pytest.raises(SliceError, match=message):
        build_fixture(S, c, events, machines)


# ---------------- end to end ----------------

def careful_answer(req):
    pkg = _package(req)
    affected = pkg["incident"]["affected_hosts"][0]
    ev = {}
    for e in pkg["evidence"]:
        if e["source_type"] == "metric":
            ev.setdefault((e["host_id"], e["payload"]["metric"]), e["id"])
    peer = next(h for h in pkg["allowed_hosts"] if h != affected)
    return {
        "observations": [{"statement": f"GPU use on {affected} differs from {peer}.",
                          "evidence_ids": [ev[(affected, "gpu_utilization")], ev[(peer, "gpu_utilization")]]}],
        "hypotheses": [{"statement": f"Something specific to the jobs on {affected} may explain the difference.",
                        "supporting_evidence_ids": [ev[(affected, "gpu_utilization")]],
                        "opposing_evidence_ids": [], "counterevidence": ["The trace records no causes."],
                        "confidence": "low", "uncertainty": "The trace has no error messages.", "citations": []}],
        "missing_evidence": ["job error messages, which the trace does not contain"],
        "next_test": {"description": f"Compare {affected} with {peer} over a longer stretch of the trace.",
                      "target_scope": [affected], "risk_class": "read_only_diagnostic"},
        "abstain": False, "abstain_reason": "", "limitations": [], "document_citations": [],
    }


@pytest.mark.parametrize("scenario_type", ["real_job_crash_loop", "real_failures_across_hosts",
                                           "real_idle_allocated_gpus"])
def test_a_philly_investigation_runs_end_to_end_and_stays_labelled_real(tmp_path, scenario_type):
    provider = MockProvider(careful_answer)
    client = visitor_client(create_app(str(tmp_path / "p.db"), provider=provider))
    info = next(s for s in client.get("/api/scenarios").json() if s["scenario_type"] == scenario_type)
    inc = client.post("/api/incidents", json={
        "title": info["title"], "description": info["description"], "scenario_type": scenario_type,
        "severity": info["severity"], "affected_hosts": info["suggested_affected_hosts"]}).json()
    assert inc["synthetic"] is False
    run = client.post(f"/api/incidents/{inc['id']}/runs").json()
    run = client.get(f"/api/runs/{run['id']}").json()
    assert run["status"] == "COMPLETE" and provider.calls == 1
    assert "REPLAYED from a public historical cluster trace" in provider.requests[0].system
    evidence = client.get(f"/api/runs/{run['id']}/evidence").json()
    records = evidence["items"] if isinstance(evidence, dict) else evidence
    assert records and all(r["synthetic"] is False for r in records)
    assert any(r["source_type"] == "log" for r in records)  # the derived job records reached the evidence

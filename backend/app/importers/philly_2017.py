"""Turn slices of Microsoft's public Philly GPU cluster trace (2017) into FabricOps fixtures.

The trace: https://github.com/msr-fiddle/philly-traces (CC BY 4.0). It records DNN training jobs on Microsoft's
internal Philly clusters between August and December 2017. Four of its files are read:

- ``cluster_gpu_util``: per-minute utilisation of each GPU, as reported by nvidia-smi.
- ``cluster_cpu_util``: per-minute CPU utilisation of each server.
- ``cluster_job_log``: every job, its final status (Pass, Killed, Failed) and each scheduling attempt (start, end,
  machine, GPUs).
- ``cluster_machine_list``: each server's GPU count and per-GPU memory.

How the trace becomes FabricOps data (each change is also listed in the fixture's ``source.modifications``):

- Per-minute readings are averaged into 5-minute buckets, timed at the bucket's end, so an hour is 12 samples per
  series. ``gpu_utilization`` is given per GPU and as the mean over the GPUs that report readings. The GPU count
  comes from the readings: ``cluster_machine_list`` often lists fewer GPUs than report (2 where 8 do).
- Times carry a PDT/PST suffix in the utilisation files and are converted to UTC. The job log has no time zone; its
  times are taken to be the same Pacific local time (the job events line up with the utilisation changes).
- The trace has no log lines. FabricOps' "logs" are records DERIVED from the job log: an attempt starting or ending
  on the machine, or (at the start of the slice) an attempt that was already running there. Each says so.
- The ``mem_util`` file is not used: it reports free memory excluding the page cache, so nearly every machine
  looks full. ``NA`` GPU readings are not treated as offline GPUs (see docs/REAL_DATA.md). A slice is refused if a
  machine's set of reporting GPUs changes during it, or if a job used a GPU that reports nothing.

Run it on the downloaded, checksum-verified trace (see docs/REAL_DATA.md). One pass builds every slice in SLICES:

    python -m app.importers.philly_2017 --trace-dir <trace-data> --out-dir data/fixtures
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.schemas.fixtures import ScenarioFixture

TRACE_URL = "https://github.com/msr-fiddle/philly-traces"
ARCHIVE_SHA256 = "2037ccf63a725a02be718b0e1aeee6142c90b7f62d0d849295120e9f6ba13d2c"  # trace-data.tar.gz (Git LFS oid)
TZ_OFFSETS = {"PDT": -7, "PST": -8}
BUCKET_MINUTES = 5
WINDOW_MINUTES = 60
JOB_TIME = "%Y-%m-%d %H:%M:%S"


class SliceError(ValueError):
    """The requested slice cannot be built honestly (unknown machine, NA readings, too little data, ...)."""


@dataclass(frozen=True)
class Slice:
    scenario_id: str
    scenario_type: str
    incident_id: str
    affected: tuple[str, ...]
    peers: tuple[str, ...]
    end_local: str           # "YYYY-MM-DD HH:MM:SS", the slice ends here (exclusive of later minutes)
    tz: str                  # "PDT" or "PST"
    title: str               # "{affected}" is replaced by the affected host IDs


# The slices in the repository. They were found by scanning the whole trace (see docs/REAL_DATA.md).
SLICES = [
    Slice("s5_real_job_crash_loop", "real_job_crash_loop", "PHILLY-2017-001", ("m192",), ("m349", "m184", "m14"),
          "2017-11-10 23:00:00", "PST", "Repeated job failures and low GPU use on {affected} (real trace)"),
    Slice("s6_real_failures_across_hosts", "real_failures_across_hosts", "PHILLY-2017-002", ("m0", "m49"),
          ("m413", "m319"), "2017-11-13 06:00:00", "PST",
          "Job failures on several hosts at once: {affected} (real trace)"),
    Slice("s7_real_idle_allocated_gpus", "real_idle_allocated_gpus", "PHILLY-2017-003", ("m402",),
          ("m77", "m112", "m201"), "2017-10-15 08:30:00", "PDT",
          "GPUs allocated to a job but idle on {affected} (real trace)"),
]


@dataclass
class Collected:
    gpu: dict[tuple[str, int], list[float]] = field(default_factory=lambda: defaultdict(list))
    cpu: dict[tuple[str, int], list[float]] = field(default_factory=lambda: defaultdict(list))
    per_gpu: dict[tuple[str, int, int], list[float]] = field(default_factory=lambda: defaultdict(list))
    reporting: dict[str, set[tuple[int, ...]]] = field(default_factory=lambda: defaultdict(set))
    minutes: dict[str, int] = field(default_factory=lambda: defaultdict(int))


def to_utc(local: str, tz: str) -> datetime:
    return datetime.strptime(local, JOB_TIME).replace(tzinfo=timezone.utc) - timedelta(hours=TZ_OFFSETS[tz])


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def host_id(machine: str) -> str:
    return f"philly-{machine}"


def read_machine_list(lines) -> dict[str, tuple[int, str]]:
    out = {}
    for line in lines:
        p = [x.strip() for x in line.split(",")]
        if len(p) >= 3 and p[1].isdigit():
            out[p[0]] = (int(p[1]), p[2])
    return out


def bucket_of(s: Slice, local: str, tz: str) -> int | None:
    """Which 5-minute bucket of the slice a reading falls in, or None if outside the slice."""
    if tz != s.tz:
        return None
    end = to_utc(s.end_local, s.tz)
    t = to_utc(local, tz)
    start = end - timedelta(minutes=WINDOW_MINUTES)
    if not start <= t < end:
        return None
    return int((t - start).total_seconds() // (BUCKET_MINUTES * 60))


def collect(gpu_lines, cpu_lines, slices: list[Slice]) -> dict[str, Collected]:
    """One pass over each utilisation file, keeping only the slices' machines and minutes."""
    wanted = {m: [s for s in slices if m in s.affected + s.peers] for s in slices for m in s.affected + s.peers}
    days = {s.end_local[:10] for s in slices} | {(datetime.strptime(s.end_local, JOB_TIME) - timedelta(minutes=WINDOW_MINUTES)).strftime("%Y-%m-%d") for s in slices}
    out = {s.scenario_id: Collected() for s in slices}
    for line in gpu_lines:
        if line[:10] not in days:
            continue
        p = line.rstrip("\n").split(",")
        for s in wanted.get(p[1], ()):
            b = bucket_of(s, p[0][:19], p[0][20:23])
            if b is None:
                continue
            c = out[s.scenario_id]
            c.minutes[p[1]] += 1
            values = {g: float(v) for g, v in enumerate(p[2:10]) if v not in ("NA", "")}
            c.reporting[p[1]].add(tuple(sorted(values)))
            if values:
                c.gpu[(p[1], b)].append(statistics.fmean(values.values()))
            for g, v in values.items():
                c.per_gpu[(p[1], b, g)].append(v)
    for line in cpu_lines:
        if line[:10] not in days:
            continue
        p = line.rstrip("\n").split(",")
        for s in wanted.get(p[1], ()):
            b = bucket_of(s, p[0][:19], p[0][20:23])
            if b is not None and p[2] not in ("NA", ""):
                out[s.scenario_id].cpu[(p[1], b)].append(float(p[2]))
    return out


def job_events(jobs: list[dict], s: Slice) -> dict[str, list[dict]]:
    """Log records derived from the job log for each machine of the slice."""
    end = to_utc(s.end_local, s.tz)
    start = end - timedelta(minutes=WINDOW_MINUTES)
    machines = set(s.affected + s.peers)
    events: dict[str, list[dict]] = defaultdict(list)

    def when(v):
        return to_utc(v, s.tz) if v and v != "None" else None

    for j in jobs:
        attempts = j.get("attempts") or []
        for k, a in enumerate(attempts, 1):
            a_start, a_end = when(a.get("start_time")), when(a.get("end_time"))
            last = k == len(attempts)
            for det in a.get("detail") or []:
                m = det.get("ip")
                if m not in machines:
                    continue
                gpus = ", ".join(det.get("gpus") or []) or "no GPUs listed"
                who = f"job {j['jobid']} (user {j['user']}, virtual cluster {j['vc']})"
                if a_start and start <= a_start < end:
                    events[m].append({"level": "info", "observed_at": a_start,
                                      "message": f"{who}: attempt {k} of {len(attempts)} started on this machine "
                                                 f"using {gpus}"})
                elif a_start and a_end and a_start < start and a_end >= start:  # an unknown end is not "running"
                    events[m].append({"level": "info", "observed_at": start,
                                      "message": f"{who}: attempt {k} of {len(attempts)} was already running on this "
                                                 f"machine using {gpus} (started {_iso(a_start)})"})
                if a_end and start <= a_end < end:
                    if not last:
                        level, outcome = "warning", "the job was scheduled again afterwards"
                    else:
                        level = {"Failed": "error", "Killed": "warning"}.get(j["status"], "info")
                        outcome = f"this was its last attempt; the job's final status is {j['status']}"
                    events[m].append({"level": level, "observed_at": a_end,
                                      "message": f"{who}: attempt {k} of {len(attempts)} ended on this machine "
                                                 f"(used {gpus}); {outcome}"})
    for m in events:
        events[m].sort(key=lambda e: e["observed_at"])
    return events


def build_fixture(s: Slice, c: Collected, events: dict[str, list[dict]],
                  machines: dict[str, tuple[int, str]]) -> dict:
    all_m = list(s.affected + s.peers)
    gpu_ids: dict[str, tuple[int, ...]] = {}
    for m in all_m:
        if m not in machines:
            raise SliceError(f"machine {m} is not in cluster_machine_list")
        if c.minutes.get(m, 0) < WINDOW_MINUTES - 5:
            raise SliceError(f"machine {m} has only {c.minutes.get(m, 0)} minutes of GPU readings in the slice")
        if len(c.reporting[m]) != 1 or not next(iter(c.reporting[m])):
            raise SliceError(f"machine {m}'s set of reporting GPUs changes during the slice; choose another")
        gpu_ids[m] = next(iter(c.reporting[m]))
        for e in events.get(m, []):
            used = {int(x[3:]) for x in re.findall(r"gpu\d+", e["message"])}
            if not used <= set(gpu_ids[m]):
                raise SliceError(f"a job on machine {m} used GPUs {sorted(used)} that report no readings")
    end = to_utc(s.end_local, s.tz)
    start = end - timedelta(minutes=WINDOW_MINUTES)
    buckets = WINDOW_MINUTES // BUCKET_MINUTES

    metrics = []
    for m in all_m:
        for b in range(buckets):
            at = _iso(start + timedelta(minutes=BUCKET_MINUTES * (b + 1)))
            series = [("gpu_utilization", f"philly-2017/cluster_gpu_util (mean of {len(gpu_ids[m])} GPUs)",
                       c.gpu.get((m, b))),
                      ("cpu_utilization", "philly-2017/cluster_cpu_util", c.cpu.get((m, b)))]
            series += [("gpu_utilization", f"philly-2017/cluster_gpu_util gpu{g}", c.per_gpu.get((m, b, g)))
                       for g in gpu_ids[m] if m in s.affected]  # per GPU only where it matters
            for name, source, vals in series:
                metrics.append({"host_id": host_id(m), "source": source, "metric": name,
                                "value": round(statistics.fmean(vals), 2) if vals else None,
                                "unit": "percent", "observed_at": at})

    def mean(m, series):
        vals = [v for b in range(buckets) for v in series.get((m, b), [])]
        return round(statistics.fmean(vals), 1) if vals else None

    def counts(m):
        ev = events.get(m, [])
        failed = sum(1 for e in ev if "ended" in e["message"] and e["level"] != "info")
        return failed, sum(1 for e in ev if "started on" in e["message"])

    def latest(m, series, n=3):
        vals = [v for b in range(buckets - n, buckets) for v in series.get((m, b), [])]
        return round(statistics.fmean(vals), 1) if vals else None

    def timeline(m):
        """The 5-minute GPU means, each labelled with the end of its bucket, so the timing of a change is explicit."""
        parts = []
        for b in range(buckets):
            vals = c.gpu.get((m, b))
            at = (start + timedelta(minutes=BUCKET_MINUTES * (b + 1))).strftime("%H:%M")
            parts.append(f"{at} {round(statistics.fmean(vals)) if vals else 'none'}")
        return ", ".join(parts)

    def describe(m):
        failed, started = counts(m)
        detail = (f" (GPU % by 5-minute bucket, UTC time at the end of each bucket: {timeline(m)})"
                  if m in s.affected else f" (last 15 minutes {latest(m, c.gpu)}%)")
        return (f"{host_id(m)}: GPU {mean(m, c.gpu)}% over the hour{detail}, CPU {mean(m, c.cpu)}%, "
                f"{failed} attempt(s) ended without the "
                f"job passing, {started} attempt(s) started")

    affected_ids = ", ".join(host_id(m) for m in s.affected)
    title = s.title.format(affected=affected_ids)
    gpu_n = {len(gpu_ids[m]) for m in all_m}
    description = (
        f"Replayed from Microsoft's public Philly GPU cluster trace (real, historical data from 2017). In the hour up "
        f"to {_iso(end)}: " + "; ".join(describe(m) for m in s.affected) + ". Peer machines with the same number of "
        f"GPUs ({'/'.join(str(n) for n in sorted(gpu_n))}) over the same hour: "
        + "; ".join(describe(m) for m in s.peers) + ". The importer wrote this description from the numbers; the "
        "trace has no incident report, no log lines and no record of causes."
    )
    logs = [{"host_id": host_id(m), "source": "philly-2017/cluster_job_log (derived)", "level": e["level"],
             "message": e["message"], "observed_at": _iso(e["observed_at"])}
            for m in all_m for e in events.get(m, [])]
    hosts = [{"id": host_id(m), "role": f"GPU server with {len(gpu_ids[m])} GPUs, trace machine {m}", "synthetic": False}
             for m in all_m]
    configs = [{"host_id": host_id(m), "source": "philly-2017/cluster_gpu_util + cluster_machine_list",
                "observed_at": _iso(end),
                "settings": {"gpu_count_reporting": len(gpu_ids[m]), "gpu_count_in_machine_list": machines[m][0],
                             "memory_per_gpu_in_machine_list": machines[m][1], "trace_machine_id": m}}
               for m in all_m]
    fixture = {
        "synthetic": False,
        "data_notice": ("REAL DATA (historical): a slice of Microsoft's public Philly GPU cluster trace from 2017 "
                        "(philly-traces, CC BY 4.0), replayed. It does not describe any live system, and nobody "
                        "knows the true cause of what it shows."),
        "scenario_id": s.scenario_id,
        "reference_time": _iso(end),
        "incident": {"id": s.incident_id, "title": title, "description": description,
                     "scenario_type": s.scenario_type, "severity": "unknown",
                     "affected_hosts": [host_id(m) for m in s.affected], "created_at": _iso(end), "synthetic": False},
        "hosts": hosts,
        "metrics": metrics,
        "logs": logs,
        "configs": configs,
        "source": {
            "name": "Microsoft Philly traces (philly-traces)",
            "publisher": "Microsoft Research (Project Fiddle)",
            "url": TRACE_URL,
            "license": "CC BY 4.0",
            "license_url": "https://creativecommons.org/licenses/by/4.0/",
            "citation": ("Myeongjae Jeon, Shivaram Venkataraman, Amar Phanishayee, Junjie Qian, Wencong Xiao and "
                         "Fan Yang. Analysis of Large-Scale Multi-Tenant GPU Clusters for DNN Training Workloads. "
                         "USENIX ATC 2019."),
            "files": [f"trace-data.tar.gz (sha256 {ARCHIVE_SHA256}): cluster_gpu_util, cluster_cpu_util, "
                      "cluster_job_log, cluster_machine_list"],
            "modifications": [
                f"Kept only machines {', '.join(all_m)} and the {WINDOW_MINUTES} minutes before {s.end_local} {s.tz}.",
                (f"Per-minute GPU and CPU utilisation averaged into {BUCKET_MINUTES}-minute buckets timed at each "
                 "bucket's end. gpu_utilization is the mean over the machine's reporting GPUs, and for affected hosts "
                 "also each GPU separately (source ends in gpuN)."),
                ("The GPU count is the number of GPUs with readings, which is constant through the slice. "
                 "cluster_machine_list often lists fewer (for example 2 where 8 report), so its value is shown "
                 "separately and not used."),
                f"Times converted from Pacific time ({s.tz}) to UTC; the job log's times are taken to be Pacific time too.",
                ("Log records are DERIVED from cluster_job_log (attempt started, ended, or already running at the "
                 "slice's start, with the job's final status); the trace has no original log lines."),
                "Host IDs are 'philly-' plus the trace's (already anonymised) machine ID; user and job IDs are the trace's hashes.",
                "Configuration is dated at the slice's end (cluster_machine_list has no time).",
                "Memory readings were not imported (free memory there excludes the page cache, so it misleads).",
                "The incident title and description were written by the importer from these numbers.",
            ],
        },
    }
    ScenarioFixture.model_validate(fixture)  # never write a fixture the app would reject
    return fixture


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--trace-dir", required=True, type=Path, help="the extracted trace-data folder")
    ap.add_argument("--out-dir", required=True, type=Path)
    args = ap.parse_args(argv)
    d = args.trace_dir
    with (d / "cluster_machine_list").open(encoding="utf-8") as f:
        next(f)
        machines = read_machine_list(f)
    with (d / "cluster_gpu_util").open(encoding="utf-8") as g, (d / "cluster_cpu_util").open(encoding="utf-8") as c:
        next(g), next(c)
        collected = collect(g, c, SLICES)
    with (d / "cluster_job_log").open(encoding="utf-8") as f:
        jobs = json.load(f)
    for s in SLICES:
        fixture = build_fixture(s, collected[s.scenario_id], job_events(jobs, s), machines)
        out = args.out_dir / f"{s.scenario_id}.json"
        out.write_text(json.dumps(fixture, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(f"wrote {out}: {len(fixture['metrics'])} metric samples, {len(fixture['logs'])} log records, "
              f"{len(fixture['hosts'])} hosts")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

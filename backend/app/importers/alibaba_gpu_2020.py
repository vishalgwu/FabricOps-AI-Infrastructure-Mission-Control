"""Turn a slice of Alibaba's public GPU cluster trace (cluster-trace-gpu-v2020) into a FabricOps fixture.

The trace: https://github.com/alibaba/clusterdata/tree/master/cluster-trace-gpu-v2020 (CC BY 4.0).
Only two of its tables are read:

- ``pai_machine_metric.csv``: one row per job instance that ran on a machine. Its machine-level metrics are
  the machine's AVERAGES over that instance's lifetime (``start_time`` to ``end_time``), not instant readings.
- ``pai_machine_spec.csv``: each machine's GPU model, GPU count, CPU cores and memory.

How a row becomes FabricOps samples (each change is also listed in the fixture's ``source.modifications``):

- ``observed_at`` is the instance's ``end_time``. The trace's times are seconds with an undisclosed offset
  (its README: dates are fake; time of day and day of week in UTC+8 are kept), so they are shown as seconds
  after 1970-01-01T00:00:00Z. Only intervals and time of day mean anything.
- ``gpu_utilization`` is ``machine_gpu / cap_gpu``: the trace sums utilisation over the machine's GPUs
  (values reach 787 on 8-GPU machines), so this is the average per GPU, in percent.
- ``cpu_utilization`` is ``machine_cpu`` (percent), ``load_average_1m`` is ``machine_load_1`` and
  ``co_located_workers`` is ``machine_num_worker``.
- Only instances that lasted at most ``window`` seconds are kept, so every average covers recent time.
  Rows with a blank value, or a per-GPU utilisation above 100, are skipped.
- Network and I/O-wait columns are not imported: the trace does not state their units.

Run it on the downloaded, checksum-verified CSVs (see docs/REAL_DATA.md):

    python -m app.importers.alibaba_gpu_2020 --trace-dir <dir> --affected 198908d1 \
        --peers 01cb9295 1df159a8 fa81e4f2 --as-of 2370636 --out data/fixtures/s4_real_gpu_trace.json
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.schemas.fixtures import ScenarioFixture

TRACE_URL = "https://github.com/alibaba/clusterdata/tree/master/cluster-trace-gpu-v2020"
SOURCE = "alibaba-gpu-trace-2020/pai_machine_metric"
SPEC_SOURCE = "alibaba-gpu-trace-2020/pai_machine_spec"
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
# Published SHA-256 checksums of the extracted CSVs (from the trace's README).
CHECKSUMS = {
    "pai_machine_metric.csv": "8b6592daab0373ef7fec730198b4df5891b1722c2ab4c7016249166e131402d3",
    "pai_machine_spec.csv": "251e9e33649155a6a935fdc1dc0e90cd4698206936b60bd8fce60ff2ccd51439",
}
METRIC_COLUMNS = ["worker_name", "machine", "start_time", "end_time", "machine_cpu_iowait", "machine_cpu_kernel",
                  "machine_cpu_usr", "machine_gpu", "machine_load_1", "machine_net_receive", "machine_num_worker",
                  "machine_cpu"]


class SliceError(ValueError):
    """The requested slice cannot be built honestly (unknown machine, too little data, ...)."""


@dataclass(frozen=True)
class Spec:
    machine: str
    gpu_type: str
    cpu_cores: int
    memory_gb: int
    gpu_count: int


@dataclass(frozen=True)
class Sample:
    machine: str
    end: float
    gpu_per_gpu_pct: float
    cpu_pct: float
    load_1m: float
    workers: float


def trace_time(seconds: float) -> datetime:
    return EPOCH + timedelta(seconds=seconds)


def _iso(seconds: float) -> str:
    return trace_time(seconds).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_specs(rows: Iterable[list[str]]) -> dict[str, Spec]:
    specs = {}
    for r in rows:
        if len(r) != 5:
            continue
        machine, gpu_type, cpu, mem, gpu = r
        specs[machine] = Spec(machine, gpu_type, int(float(cpu)), int(float(mem)), int(float(gpu)))
    return specs


def read_samples(rows: Iterable[list[str]], specs: dict[str, Spec], machines: set[str], as_of: float,
                 window: float) -> tuple[list[Sample], dict[str, int]]:
    """Keep the given machines' instances that ended inside (as_of - window, as_of] and lasted <= window."""
    kept: list[Sample] = []
    skipped = {"blank_value": 0, "over_100_percent": 0, "longer_than_window": 0}
    for r in rows:
        if len(r) != len(METRIC_COLUMNS) or r[1] not in machines:
            continue
        start, end = float(r[2]), float(r[3])
        if not (as_of - window < end <= as_of):
            continue
        if end - start > window or end < start:
            skipped["longer_than_window"] += 1
            continue
        if not all(r[i] for i in (7, 8, 10, 11)):
            skipped["blank_value"] += 1
            continue
        spec = specs[r[1]]
        gpu = float(r[7]) / spec.gpu_count
        if gpu > 100:
            skipped["over_100_percent"] += 1
            continue
        kept.append(Sample(r[1], end, round(gpu, 2), round(float(r[11]), 2), round(float(r[8]), 2),
                           round(float(r[10]), 2)))
    kept.sort(key=lambda s: (s.machine, s.end))
    return kept, skipped


def host_id(spec: Spec) -> str:
    return f"{spec.gpu_type.lower()}-{spec.machine[:8]}"


def _mean(values: list[float]) -> float:
    return round(statistics.fmean(values), 1)


def build_fixture(specs: dict[str, Spec], samples: list[Sample], skipped: dict[str, int], affected: str,
                  peers: list[str], as_of: float, window: float, scenario_id: str = "s4_real_gpu_trace") -> dict:
    machines = [affected, *peers]
    for m in machines:
        if m not in specs:
            raise SliceError(f"machine {m} is not in pai_machine_spec")
        if specs[m].gpu_count == 0:
            raise SliceError(f"machine {m} has no GPU")
    ids = {m: host_id(specs[m]) for m in machines}
    if len(set(ids.values())) != len(ids):
        raise SliceError("two machines share a host ID; choose other machines")
    by_machine = {m: [s for s in samples if s.machine == m] for m in machines}
    for m, rows in by_machine.items():
        if not rows:
            raise SliceError(f"machine {m} has no usable samples in the slice")

    metrics = []
    for m in machines:
        for s in by_machine[m]:
            for name, value, unit in (("gpu_utilization", s.gpu_per_gpu_pct, "percent"),
                                      ("cpu_utilization", s.cpu_pct, "percent"),
                                      ("load_average_1m", s.load_1m, "load_average"),
                                      ("co_located_workers", s.workers, "count")):
                metrics.append({"host_id": ids[m], "source": SOURCE, "metric": name, "value": value, "unit": unit,
                                "observed_at": _iso(s.end)})

    def summary(m: str) -> tuple[float, float, float]:
        rows = by_machine[m]
        return (_mean([r.cpu_pct for r in rows]), _mean([r.load_1m for r in rows]),
                _mean([r.gpu_per_gpu_pct for r in rows]))

    cpu, load, gpu = summary(affected)
    peer_text = "; ".join(f"{ids[p]}: CPU {summary(p)[0]}%, load {summary(p)[1]}, GPU {summary(p)[2]}%" for p in peers)
    a = specs[affected]
    minutes = int(window // 60)
    title = f"High CPU load with mostly idle GPUs on {ids[affected]} (real trace)"
    description = (
        f"Replayed from Alibaba's public 2020 GPU cluster trace (real, historical data). In the {minutes} minutes "
        f"before the slice ends, the instances that finished on {ids[affected]} ({a.gpu_type}, {a.gpu_count} GPUs, "
        f"{a.cpu_cores} CPU cores) report an average CPU use of {cpu}%, a 1-minute load average of {load} and "
        f"GPU utilisation of {gpu}% per GPU. Other {a.gpu_type} machines over the same period: {peer_text}. "
        "The importer wrote this description from the numbers; the trace has no incident report, logs or known cause."
    )
    hosts = [{"id": ids[m], "role": f"{specs[m].gpu_type} GPU server, trace machine {m}", "synthetic": False}
             for m in machines]
    configs = [{"host_id": ids[m], "source": SPEC_SOURCE, "observed_at": _iso(as_of),
                "settings": {"gpu_type": specs[m].gpu_type, "gpu_count": specs[m].gpu_count,
                             "cpu_cores": specs[m].cpu_cores, "memory_gb": specs[m].memory_gb,
                             "trace_machine_id": m}}
               for m in machines]
    skipped_text = ", ".join(f"{k.replace('_', ' ')}: {v}" for k, v in skipped.items())
    fixture = {
        "synthetic": False,
        "data_notice": ("REAL DATA (historical): a slice of Alibaba's public GPU cluster trace from 2020 "
                        "(cluster-trace-gpu-v2020, CC BY 4.0), replayed. It does not describe any live system, "
                        "and nobody knows the true cause of what it shows."),
        "scenario_id": scenario_id,
        "reference_time": _iso(as_of),
        "incident": {"id": "TRACE-2020-001", "title": title, "description": description,
                     "scenario_type": "real_gpu_trace", "severity": "unknown",
                     "affected_hosts": [ids[affected]], "created_at": _iso(as_of), "synthetic": False},
        "hosts": hosts,
        "metrics": metrics,
        "logs": [],
        "configs": configs,
        "source": {
            "name": "Alibaba cluster-trace-gpu-v2020 (PAI)",
            "publisher": "Alibaba Group",
            "url": TRACE_URL,
            "license": "CC BY 4.0",
            "license_url": "https://creativecommons.org/licenses/by/4.0/",
            "citation": ("Qizhen Weng et al. MLaaS in the Wild: Workload Analysis and Scheduling in Large-Scale "
                         "Heterogeneous GPU Clusters. NSDI 2022."),
            "files": [f"{name} (sha256 {digest})" for name, digest in CHECKSUMS.items()],
            "modifications": [
                (f"Kept only machines {', '.join(machines)} and instances that ended in the {minutes} minutes before "
                f"trace second {int(as_of)} and lasted at most {minutes} minutes."),
                f"Rows skipped inside that slice: {skipped_text}.",
                ("Times are the trace's offset seconds shown as seconds after 1970-01-01T00:00:00Z; the real dates "
                "are not published. Each sample's time is the instance's end time."),
                "gpu_utilization is machine_gpu divided by the machine's GPU count (the trace sums over GPUs).",
                ("Renamed machine_cpu to cpu_utilization, machine_load_1 to load_average_1m and machine_num_worker "
                "to co_located_workers; rounded to two decimals. Network and I/O-wait columns were not imported."),
                ("Host IDs are the GPU type plus the first 8 characters of the trace's (already anonymised) machine "
                "ID. Machine specs from pai_machine_spec are shown as configuration dated at the slice's end, "
                "because that table has no time."),
                "The incident title and description were written by the importer from these numbers.",
            ],
        },
    }
    ScenarioFixture.model_validate(fixture)  # never write a fixture the app would reject
    return fixture


def _resolve(prefixes: list[str], specs: dict[str, Spec]) -> list[str]:
    out = []
    for p in prefixes:
        matches = [m for m in specs if m.startswith(p)]
        if len(matches) != 1:
            raise SliceError(f"machine prefix {p!r} matches {len(matches)} machines")
        out.append(matches[0])
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--trace-dir", required=True, type=Path, help="folder holding the two extracted CSVs")
    ap.add_argument("--affected", required=True, help="machine ID (or unique prefix) of the affected host")
    ap.add_argument("--peers", required=True, nargs="+", help="machine IDs (or prefixes) to compare with")
    ap.add_argument("--as-of", required=True, type=float, help="trace second at which the slice ends")
    ap.add_argument("--window", type=float, default=3600, help="seconds of history to keep (default 3600)")
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args(argv)
    with (args.trace_dir / "pai_machine_spec.csv").open(newline="", encoding="utf-8") as f:
        specs = read_specs(csv.reader(f))
    affected, *peers = _resolve([args.affected, *args.peers], specs)
    with (args.trace_dir / "pai_machine_metric.csv").open(newline="", encoding="utf-8") as f:
        samples, skipped = read_samples(csv.reader(f), specs, {affected, *peers}, args.as_of, args.window)
    fixture = build_fixture(specs, samples, skipped, affected, peers, args.as_of, args.window)
    args.out.write_text(json.dumps(fixture, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {args.out}: {len(fixture['metrics'])} metric samples on {len(fixture['hosts'])} hosts")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

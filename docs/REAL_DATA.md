# Real data: a replayed slice of Alibaba's public GPU cluster trace

Three of FabricOps' four scenarios use fabricated (synthetic) data. The fourth, **Real GPU trace (Alibaba 2020)**,
replays one hour of real, historical data for four machines from a public trace. It is labelled *real data*
everywhere: on the fixture, the incident, every host and every evidence record, in the model's prompt and in each
report's limitations. The app refuses a fixture whose labels disagree (`tests/test_real_data.py`).

## The source

- **Dataset:** [cluster-trace-gpu-v2020](https://github.com/alibaba/clusterdata/tree/master/cluster-trace-gpu-v2020),
  published by Alibaba Group: about 6,500 GPUs on about 1,800 machines of its PAI machine-learning platform, over
  roughly two months in 2020.
- **License:** [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The fixture carries the credit, the
  license and the full list of changes (`source` in `backend/data/fixtures/s4_real_gpu_trace.json`). The UI shows
  them when the scenario is chosen, and the About page credits the dataset.
- **Paper:** Qizhen Weng et al., *MLaaS in the Wild: Workload Analysis and Scheduling in Large-Scale Heterogeneous
  GPU Clusters*, NSDI 2022.
- **Files used:** `pai_machine_metric` (machine metrics per job instance) and `pai_machine_spec` (GPU model, GPU
  count, CPU cores, memory). They were downloaded from the dataset's official address on 2026-12-04 and matched the
  SHA-256 checksums published in its README. Only the 28 KB slice is in this repository; the 437 MB source CSV is not.

Newer traces in the same repository were considered: the 2023 and 2025 traces hold scheduling data, not usage, and
the 2026 trace (hourly GPU usage per pod) is about 352 GB.

## What the slice shows

In the hour before the slice ends, machine `t4-198908d1` (a T4 server with 2 GPUs and 96 CPU cores) averaged 94%
CPU and a 1-minute load average of about 451, while its GPUs averaged 8% utilisation. Three other T4 machines over
the same hour averaged 17 to 26% CPU, load averages of 18 to 29, and 19 to 37% GPU utilisation. It was found by
scanning the whole trace for a machine whose CPU use stood out above its same-type peers while its GPU use stood out
below them.

**Nobody knows why it happened.** The trace has no logs, no incident report and no record of causes. A CPU-bound
input pipeline starving the GPUs is one explanation the numbers fit, and the investigation is expected to say so
only as a hypothesis, with what is missing. The evaluation notes for this scenario
(`backend/data/evals/s4_real_gpu_trace.expected.json`) therefore list behaviour that must or must not happen, not a
correct answer.

## How the trace was converted

`backend/app/importers/alibaba_gpu_2020.py` does the conversion and records each change in the fixture:

| Trace | FabricOps | Why |
|---|---|---|
| A row's machine averages over one job instance's lifetime | One sample per metric, timed at the instance's end | The trace has no instant readings. Only instances that lasted at most an hour are kept, so each average covers recent time |
| `machine_gpu` (summed over the machine's GPUs, up to 787 on 8-GPU machines) | `gpu_utilization` = `machine_gpu` / GPU count, percent | Comparable across machines with different GPU counts |
| `machine_cpu`, `machine_load_1`, `machine_num_worker` | `cpu_utilization` (percent), `load_average_1m`, `co_located_workers` | Renamed, rounded to two decimals |
| Network and I/O-wait columns | Not imported | The trace does not state their units |
| Times: seconds with a hidden offset (dates are fake, time of day in UTC+8 is kept) | Seconds after 1970-01-01T00:00:00Z | So the trace's numbers stay recoverable. **The 1970 dates are not real dates**; only intervals and time of day mean anything |
| `pai_machine_spec` (no time) | A configuration record dated at the slice's end | The investigation reads configuration the same way for every scenario |

A short page of notes on what the trace's columns mean (`backend/data/docs/ds-ali-2020_v1.0.md`, document
`DS-ALI-2020`) is in the document corpus, labelled as notes on a real dataset, so the model can cite how a metric was
measured.

## Rebuilding or choosing another slice

1. Download `pai_machine_metric.tar.gz` (198 MB) and `pai_machine_spec.tar.gz` (32 KB) from the links in the
   dataset's README, into a folder outside the repository, and check them against its published SHA-256 sums.
2. Extract them (`tar -xzf ...`), then from `backend/`:

```powershell
.venv\Scripts\python -m app.importers.alibaba_gpu_2020 --trace-dir <folder> --affected 198908d1 --peers 01cb9295 1df159a8 fa81e4f2 --as-of 2370636 --out data/fixtures/s4_real_gpu_trace.json
```

Machine IDs may be given as unique prefixes. The importer refuses a slice it cannot build honestly (an unknown
machine, a machine without GPUs, or a machine with no usable samples), and it never writes a fixture the app would
reject. The slice's last reading on every host must be within the 15-minute freshness limit of `--as-of`, or the
investigation will (correctly) abstain.

## Limits of this data

- **Averages, not readings.** Each value is a machine's average while one job ran on it, and several jobs overlap
  on a machine, so their averages overlap too.
- **No logs or configuration history.** The investigation can only compare metrics across machines.
- **Historical.** Nothing can be tested on these machines now; a proposed next step can only be a suggestion about
  what one would check.
- **One slice.** It shows that the pipeline works on real data and that the model stays within the evidence. It is
  not a measure of accuracy on real incidents.

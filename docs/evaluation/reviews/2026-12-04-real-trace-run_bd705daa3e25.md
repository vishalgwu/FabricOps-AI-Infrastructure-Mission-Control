# Claim-support review: real GPU trace, run `run_bd705daa3e25`

| | |
|---|---|
| Date | 2026-12-04 |
| Run | `run_bd705daa3e25` on the live deployment (incident `inc_524233de4d95`, scenario *Real GPU trace (Alibaba 2020)*) |
| Model | `gpt-4.1-2025-04-14`, prompt `investigator-v3` |
| Run outcome | Complete in 7.7 s; next step read-only, no approval needed |
| Reviewer | **Claude (an AI assistant), at the author's request.** The rubric asks for a person; until the author re-checks these ratings, treat them as a second opinion, not an independent human review |
| Method | [CLAIM_SUPPORT_RUBRIC.md](../CLAIM_SUPPORT_RUBRIC.md). Every cited record was read as stored through the API (all 6 raw samples of each metric, not only the latest value), and every cited passage was opened. Only cited evidence was used, as the rubric says |

## Result

**10 claims: 8 Supported, 2 Partly supported, 0 Unsupported, 0 Not checkable.** One run on one real-data slice: a
spot check, not an accuracy rate.

## The evidence, as stored

Each metric record holds 6 samples from the hour before the slice ends. "Mean" is the mean of those 6 samples
(computed by the reviewer); the model was given the samples, not the mean.

| Host | Metric | Samples (min to max) | Mean | Evidence ID |
|---|---|---|---|---|
| t4-198908d1 (affected) | cpu_utilization % | 94.03 to 94.42 | 94.20 | ev_2155af0b5f57 |
| t4-198908d1 | load_average_1m | 450.04 to 451.98 | 451.09 | ev_23c614f72c4c |
| t4-198908d1 | gpu_utilization % | 7.71 to 9.29 | 8.32 | ev_010d7819810c |
| t4-198908d1 | co_located_workers | 9.26 to 9.43 | 9.37 | ev_4eb8b529f727 |
| t4-198908d1 | configuration (pai_machine_spec) | T4, 2 GPUs, 96 cores, 512 GB | | ev_19798a2c2c67 |
| t4-01cb9295 | cpu / load / gpu / workers | 23.75–26.92 / 24.29–27.43 / 17.55–18.90 / 2.45–2.56 | 26.05 / 26.58 / 18.59 / 2.52 | ev_cb5803ead797, ev_d220ec3efb2f, ev_44b21d8a8468, ev_508b382110c5 |
| t4-1df159a8 | cpu / load / gpu / workers | 16.64–18.24 / 17.05–18.74 / 34.20–36.17 / 4.79–4.93 | 17.55 / 18.00 / 35.24 / 4.87 | ev_1cdbe30abad1, ev_dfba1341b32c, ev_2973540c2537, ev_57db5b1a61e1 |
| t4-fa81e4f2 | cpu / load / gpu / workers | 23.04–24.75 / 28.44–29.04 / 35.83–38.08 / 5.86–6.10 | 23.84 / 28.71 / 36.94 / 5.98 | ev_80f9bfbc7951, ev_15fff9f2f36b, ev_048098a3526c, ev_04b629164b39 |

## Ratings

| # | Claim (shortened) | Cited | Rating | Why |
|---|---|---|---|---|
| O1 | t4-198908d1 averaged 94.2% CPU, load about 451, GPU about 8.3% "over the reported period" | its cpu, load, gpu records | **S** | The means of the cited samples are 94.20, 451.09 and 8.32. Right host, right units, and "averaged" matches what was done. |
| O2 | t4-198908d1 ran about 9.3 co-located workers; peers ranged from 2.5 to 6 | its workers record and all three peers' | **S** | Affected 9.26–9.43 (mean 9.37); peers 2.45–6.10, means 2.52, 4.87, 5.98. Every host it names is cited. |
| O3 | Peers, "all using T4 GPUs", had much lower CPU (17–26%), load (17–29) and higher GPU (18–37%) | 9 peer records (cpu, load, gpu for each) | **P** | The three ranges match the peers' means (CPU 17.55–26.05, load 18.00–28.71, GPU 18.59–36.94), and the raw samples are within a point of them. But **"all using T4 GPUs" is not in any cited record**: configuration was read only for the affected host. It is true (the hosts' names and the incident description say T4), but it does not come from the cited evidence. |
| O4 | t4-198908d1 has 96 CPU cores and 2 T4 GPUs | its configuration record | **S** | `cpu_cores: 96`, `gpu_count: 2`, `gpu_type: T4`. |
| H1 | High CPU and low GPU "may indicate that most jobs running were CPU-bound (for example, blocked on data input/preprocessing)"; medium confidence | affected cpu, gpu, load, workers; passage *what the trace cannot tell you* | **S** | The cited records fit, it is worded as a possibility, and its uncertainty says the trace has no profiling or job configuration. Notes: (1) it leaves out an equally consistent explanation, that the jobs on that machine simply needed little GPU, rather than being starved of it; (2) "most jobs" is more specific than anything shown; (3) its "counterevidence" is uncertainty only, with no record that argues against it. None of these reaches overreach, so S, but it is the weakest S here. |
| H2 | Many co-located workers "may have led to CPU oversubscription ... starving GPU workloads of CPU resources"; medium confidence | affected load, workers, configuration; passage *metric meanings and units* | **P** | Oversubscription itself is shown: a load average of about 451 on 96 cores means roughly 4.7 runnable tasks per core, and the passage says load can far exceed cores when the CPU is overloaded. **The link to the worker count is weak, and the counterevidence is mislabelled.** The affected host had about 1.6 times as many workers as the busiest peer (9.4 against 6.0) but about 16 times its load (451 against 29), so worker count alone does not explain the load. That is the evidence against the hypothesis, and it was not given. Instead the "counterevidence" field says the peers' lower worker counts "support" it. The fit is partial and the counterevidence is missing, so P. |
| D1 | Passage *how the machine metrics were measured* (in the report's citations) | DS-ALI-2020:1.0:how-the-machine-metrics-were-measured:0 | **S** | It says each value is an average over a job instance's lifetime; the report's limitation "averaged metrics may conceal short-lived spikes" rests on exactly that. |
| D2 | Passage *metric meanings and units*, cited for H2 | DS-ALI-2020:1.0:metric-meanings-and-units:0 | **S** | It says load can be far above the number of cores when the CPU is overloaded, which is what H2 uses it for. |
| D3 | Passage *what the trace cannot tell you*, cited for H1 | DS-ALI-2020:1.0:what-the-trace-cannot-tell-you:0 | **S** | It says high CPU with low GPU is consistent with CPU-bound input pipelines, and that the trace cannot confirm why. See the caveat below. |
| M | Missing evidence: job configuration, job logs, allocation policy, profiling | (none needed) | **S** | All four are absent from the stored evidence: the only configuration is the machine spec, and there are no log records. |

Not rated as claims, but checked: the four limitations are all true of the data. The proposed next step (read
memory, disk and network metrics for t4-198908d1) is read-only and targets only the affected host. It cannot be done
inside FabricOps, though: the slice has no such metrics, and the trace's network column was left out because its unit
is not stated.

## What this review shows, and what it does not

- **The facts were accurate.** All four observations match the cited records' numbers, hosts and units. The one
  problem (O3) is a true detail that was not in the cited evidence.
- **The explanations were honestly framed but thin on counterevidence.** Both hypotheses say "may" and list what is
  unknown. Neither names a record that argues against it, and H2 misses a clear one in its own cited data.
- **Caveat: H1 repeats the project's own notes.** The data-notes passage written for this scenario mentions CPU-bound
  input pipelines, and the model's first hypothesis is close to that sentence. Citing it is correct, but it means H1 is
  partly the notes' suggestion, not an inference the model made from the numbers alone.
- **What would improve the next answer:** ask the model, for each hypothesis, to name the strongest record against it
  (here, the worker-to-load ratio across peers). Read configuration for peer hosts too, so claims about them can be
  cited. Neither change has been made.
- One run, one slice, 10 claims, reviewed by an AI. This is not an accuracy rate.

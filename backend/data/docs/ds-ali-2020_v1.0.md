# Data notes DS-ALI-2020: Alibaba GPU cluster trace (2020)

> REAL-DATA NOTES: written for FabricOps from the public README of Alibaba's cluster-trace-gpu-v2020 (CC BY 4.0, https://github.com/alibaba/clusterdata/tree/master/cluster-trace-gpu-v2020). It describes what the trace's columns mean; it is not a runbook and contains no diagnosis.

## What the trace is

A public trace of Alibaba's PAI machine-learning platform: about 6,500 GPUs on about 1,800 machines over roughly two months in 2020, running training and inference jobs from many users. FabricOps replays a one-hour slice of it for a few machines.

## How the machine metrics were measured

Each record in pai_machine_metric belongs to one job instance on one machine. Its machine-level values are the machine's averages over that instance's lifetime, so a reading is an average over minutes, not an instant sample. Several instances run on a machine at once, so their averages overlap. A reading's time is the instance's end time.

## Metric meanings and units

gpu_utilization is GPU utilisation in percent, averaged over the machine's GPUs (the trace sums it over GPUs; FabricOps divides by the GPU count). cpu_utilization is overall CPU use in percent. load_average_1m is the machine's 1-minute load average: the number of runnable tasks, so it can be far above the number of cores when the CPU is overloaded. co_located_workers is the average number of job instances sharing the machine.

## What the trace cannot tell you

The trace has no logs, no job configuration in this slice, no incident reports and no record of causes. Dates are hidden by an undisclosed time offset; only intervals and time of day mean anything. A pattern such as high CPU load with low GPU utilisation is consistent with jobs whose input pipelines are CPU-bound, but the trace alone cannot confirm why it happened.

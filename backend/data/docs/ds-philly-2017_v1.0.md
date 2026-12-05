# Data notes DS-PHILLY-2017: Microsoft Philly GPU cluster trace (2017)

> REAL-DATA NOTES: written for FabricOps from the public README of Microsoft's philly-traces (CC BY 4.0, https://github.com/msr-fiddle/philly-traces). It describes what the trace's files mean and how FabricOps converts them; it is not a runbook and contains no diagnosis.

## What the trace is

A public trace of deep-learning training jobs on Microsoft's internal Philly GPU clusters, for jobs submitted between August and December 2017: about 117,000 jobs from many users. It was published with the paper "Analysis of Large-Scale Multi-Tenant GPU Clusters for DNN Training Workloads" (USENIX ATC 2019). FabricOps replays one hour of it for a few machines.

## How the utilisation metrics were measured

The trace records each GPU's utilisation once a minute, as reported by nvidia-smi, and each server's CPU utilisation once a minute. FabricOps averages them into 5-minute buckets, so each value is a 5-minute average timed at the end of its bucket. gpu_utilization is the mean over all of the machine's GPUs, in percent; a machine with one busy GPU and one idle GPU shows about 50. cpu_utilization is the whole server's CPU use, in percent. The number of GPUs is the number that report readings; the trace's machine list states some machines' GPU counts wrongly, so it is not used for that.

## What the job records mean

The trace has no log lines. It has a job log: for each job, its final status and each scheduling attempt (when it started and ended, on which machine, and which GPUs it was given). FabricOps turns that into log records on each machine: an attempt started, an attempt ended, or an attempt was already running when the slice begins. A job's final status is one of Pass, Killed or Failed. An attempt that ends and is followed by another attempt of the same job means the job was scheduled again; the trace does not record why an attempt ended. User and job IDs are anonymised hashes; the same hash on two machines is the same user or job.

## What the trace cannot tell you

The trace has no error messages, exit codes, stack traces, job configuration, input data or incident reports, and no record of what caused any job to fail or any GPU to be idle. A GPU being allocated to a job does not mean the job was using it. Free-memory readings were not imported because they exclude the operating system's page cache. Readings marked NA in the trace are not offline events: on many machines they appear for months. Dates and times are real (Pacific time, converted to UTC), but nothing can be checked on these machines today.

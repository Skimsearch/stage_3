# Controlled node failures

`kill-local-node.ps1` simulates the loss of one physical cluster node by
forcefully terminating all SkimSearch worker JVMs running on the current
computer.

It must be executed locally on every physical node selected for the fault.

## Run ID format

Fault experiment run IDs must follow the campaign convention:

DESIGN-SCENARIO-nN-rRR

Examples:

- `A-fault1-n3-r01`
- `A-fault2-n4-r01`
- `B-fault3-n4-r01`

Where:

- `A` or `B` identifies the design.
- `fault1`, `fault2` or `fault3` identifies the failure scenario.
- `nN` is the number of active cluster nodes before the failure.
- `rRR` is the repetition number.

Using this format is required so that
`scripts/report/aggregate_results.py` can include the run automatically.

## One-node failure

Run on one selected node:

```powershell
.\scripts\faults\kill-local-node.ps1 `
  -RunId A-fault1-n3-r01 `
  -Label fault-1node
```

## Two-node concurrent failure
Choose a future UTC timestamp and execute the same command on both selected
nodes before that time:

```powershell
.\scripts\faults\kill-local-node.ps1 `
  -RunId A-fault2-n4-r01 `
  -AtUtc "2026-12-02T11:30:00Z" `
  -Label fault-2nodes
```

Both machines wait for the same UTC instant before terminating their local
workers.

Before the experiment, verify that the participating machines have
synchronized UTC clocks.

## Three-node concurrent failure
Use the same procedure on three physical nodes:

```powershell
.\scripts\faults\kill-local-node.ps1 `
  -RunId B-fault3-n4-r01 `
  -AtUtc "2026-12-02T12:15:00Z" `
  -Label fault-3nodes
```

Only perform multi-node faults when the deployed topology makes the experiment
meaningful.

## Evidence
Each node writes:
results/<RunId>/fault-marks.csv

with:
ts_ms,node,label,worker_id,pid

The fault timestamp can be aligned with:
- Search requests;
- gateway logs;
- propagation measurements;
- recovery events;
- worker logs.
## Important
This script intentionally performs a forced process termination.

It must only be used on SkimSearch laboratory workers involved in the
controlled experiment.

The PowerShell failure script must be validated on the Windows laboratory
machines before the final campaign.
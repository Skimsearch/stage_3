# Controlled node failures

`kill-local-node.ps1` simulates the loss of one physical cluster node by
forcefully terminating all SkimSearch worker JVMs running on the current
computer.

It must be executed locally on every physical node selected for the fault.

## One-node failure

Run on one selected node:

.\scripts\faults\kill-local-node.ps1 `
  -RunId A-fault1-run01 `
  -Label fault-1node

## Two-node concurrent failure

Choose a future UTC timestamp and execute the command on both selected nodes
before that time:

.\scripts\faults\kill-local-node.ps1 `
  -RunId A-fault2-run01 `
  -AtUtc "2026-12-02T11:30:00Z" `
  -Label fault-2nodes

Both machines wait for the same UTC instant before terminating their local
workers.

## Three-node concurrent failure

Use the same procedure on three physical nodes:

.\scripts\faults\kill-local-node.ps1 `
  -RunId B-fault3-run01 `
  -AtUtc "2026-12-02T12:15:00Z" `
  -Label fault-3nodes

Only perform multi-node faults when the deployed topology makes the experiment
meaningful.

## Evidence

Each node writes:

results/<RunId>/fault-marks.csv

with:

ts_ms,node,label,worker_id,pid

The fault timestamp can be aligned with Search requests, gateway logs,
propagation measurements and recovery events.

## Important

This script intentionally performs a forced process termination. It must only
be used on the SkimSearch laboratory workers involved in the experiment.
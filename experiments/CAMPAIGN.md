# Stage 3 Experiment Campaign

> **Plan written before the laboratory sessions.** Not everything below was run: there were two
> repetitions of the n3 baseline and fault1 runs and one of n4, n5, fault2, freshness and ingest;
> no three-node failure and no `fault3` runs. The runs actually made, and the report table each
> one supports, are listed in the main [README](../README.md#results).

## Objective

Compare Design A and Design B under equivalent workloads, scaling conditions and
controlled failures while measuring performance, availability, freshness,
indexing throughput and data integrity.

## Fixed inputs

Both designs must use:

- the same document corpus;
- the same tokenizer and filtering rules;
- the same experiments/queries.txt;
- the same logical expected Search results;
- the same request concurrency;
- the same warm-up duration;
- the same measurement duration;
- the same timeout;
- comparable node and resource budgets.

Expected Search results are generated once from a verified fixed corpus and are
reused for both designs.

## Run ID convention

Use:

DESIGN-SCENARIO-nN-rRR

Examples:

A-baseline-n2-r01
B-baseline-n2-r01
A-fault1-n3-r01
B-fault2-n4-r02

Where:

- DESIGN = A or B
- SCENARIO = baseline, fault1, fault2, fault3 or freshness (the separate
  freshness and indexing run, e.g. A-freshness-n2-r01)
- N = number of active cluster nodes before the fault
- RR = repetition number

## Scaling configurations

Run at least three comparable cluster configurations.

Use the same configurations for Design A and Design B.

Record the physical node-to-worker placement for every run.

## Repetitions

Run each comparable baseline configuration at least three times.

Restore a comparable clean baseline before paired A/B measurements.

## Clock discipline

Experiment timestamps may come from different physical machines.

For freshness measurements, the preferred configuration is to run the load
generator on the same physical machine whose Indexing timestamps are used.

When the request generator and Indexer run on different machines, measure and
record:

request-generator clock - indexer clock

in milliseconds at the start of the session.

Pass this value to the freshness tool with:

--clock-offset-ms

The offset is recorded in freshness-summary.json.

Before coordinated two-node or three-node fault experiments, verify that all
participating machines have synchronized UTC clocks.

The synchronization or measured clock offset must be recorded as part of the
experiment metadata.

## Baseline procedure

Performance and correctness measurements must use a stable corpus.

### Performance run

1. Start all cluster nodes.
2. Confirm Hazelcast membership.
3. Confirm required service replicas.
4. Confirm Search readiness through the gateway.
5. Confirm the fixed corpus is completely indexed.
6. Generate or verify the fixed expected Search results.
7. Do not publish additional books or index versions during the measured load window.
8. Verify clock synchronization or record the clock offset.
9. Start resource monitoring.
10. Start Search load generation.
11. Complete the warm-up period.
12. Record the measurement window.
13. Run integrity checks.
14. Stop the run.
15. Preserve all raw logs and measurements.

The performance run is used for:

- correct queries/s;
- requests/s;
- mean, p95 and maximum Search latency;
- errors and timeouts;
- resource consumption;
- integrity under a fixed logical corpus.

### Freshness and indexing run

Freshness and indexing throughput are measured in a separate run, or outside
the performance measurement window.

1. Start from a known indexed baseline.
2. Start Search requests so version visibility can be observed.
3. Add or make ready the controlled set of documents for the experiment.
4. Record index-build-finished.
5. Record index-candidate-announced.
6. Record index-version-published.
7. Continue Search traffic until all replicas have converged on the new version.
8. Measure indexing throughput.
9. Measure candidate-announced -> visibility.
10. Measure published -> visibility.
11. Measure full replica convergence.
12. Preserve the Indexing, Search and gateway logs.

Correct queries/s from this run must not be compared against the fixed expected
results once the logical corpus has changed.

## Search workload

Use:

python3 scripts/load/load_generator.py

with:

- fixed experiments/queries.txt;
- fixed expected search-results.json;
- 2 second timeout;
- no client-side retries;
- gateway URL as target;
- configurable concurrency;
- separate warm-up and measurement periods.

The same workload configuration must be used for paired Design A and Design B
runs.

## Expected Search results

Generate the fixed logical reference with:

python3 scripts/expected/generate_expected.py

The reference must contain:

- total matching documents;
- ordered top result book IDs.

The same expected-results file must be used for both designs.

Do not generate one expected file from Design A and another from Design B.

## Freshness

Use:

python3 scripts/freshness/measure_freshness.py

Freshness is reported using two intervals.

### Candidate announced to visible

Primary freshness metric:

index-candidate-announced
to
first successful Search response with X-Index-Version >= candidate version

This interval includes the time required for Search instances to obtain or load
the new candidate.

This is particularly important for Design A because Search may need to copy and
verify the SQLite index before publication.

### Published to visible

Secondary propagation metric:

index-version-published
to
first successful Search response with X-Index-Version >= published version

This shows how quickly an already-published version becomes visible in actual
Search traffic.

Because publication may happen only after Search instances have loaded the
candidate, this metric can legitimately be close to zero.

It must not be used alone as the overall freshness comparison.

### Search observation point

Use the X-Index-Version response header as the observation point.

Do not use served-version-changed for freshness measurement because that event
may be emitted on the next refresh cycle and can appear approximately one
second late.

### Clock offset

When the load generator and Indexer use different physical clocks, provide:

--clock-offset-ms OFFSET

where:

OFFSET = request-generator clock - indexer clock

The preferred configuration is still to run both measurement sources on the
same machine whenever possible.

## Indexing throughput

Use:

python3 scripts/indexing/measure_indexing.py

The tool reads:

event=index-build-finished

from Indexing stdout logs.

The following values are collected:

- number of builds;
- books built;
- total build time;
- lock waiting time;
- overall books per second;
- mean per-build books per second.

The generated indexing-summary.json is consumed by the campaign aggregator.

Indexing throughput must be compared separately from Search throughput.

## One-node failure

1. Restore the baseline topology.
2. Start the normal workload.
3. Wait until the measurement window is active.
4. Inject a forced failure on one physical node.
5. Keep the workload running.
6. Measure:
   - failed requests;
   - timeouts;
   - gateway retries;
   - latency increase;
   - readiness and routing changes;
   - task takeover;
   - recovery time;
   - freshness;
   - integrity after recovery.
7. Restore the failed node before the next experiment.

## Two-node failure

Repeat the one-node procedure using the same future UTC timestamp on two
physical nodes with:

scripts/faults/kill-local-node.ps1

Only run this experiment when the deployed topology makes the result meaningful.

## Three-node failure

Repeat the same procedure with three physical nodes when the available topology
permits it.

Record clearly when availability becomes impossible because the remaining
topology cannot satisfy the required service replicas or Hazelcast
backup/cluster conditions.

## Integrity

Before and after controlled failures:

1. Check the datalake with:

   scripts/integrity/check_datalake.py

2. Validate Search logical results against the common expected-results file.

3. When both designs are simultaneously available, reconcile them with:

   scripts/integrity/reconcile_search_results.py

The reconciliation compares:

- total result count;
- exact ordered book IDs.

Temporary unavailability must be distinguished from permanent data loss or
logical divergence.

## Evidence to preserve

For every run keep under:

results/<RunId>/

the available evidence:

- requests.csv
- summary.json
- freshness.csv
- freshness-summary.json
- indexing-summary.json
- integrity-before.json
- integrity-after.json
- reconciliation.json when applicable
- fault-marks.csv
- gateway logs
- Worker stdout logs
- Worker stderr logs
- resource measurements
- propagation probe output
- node/task placement evidence
- clock synchronization or offset information

Do not overwrite previous runs.

## Final aggregation

After the campaign run:

python3 scripts/report/aggregate_results.py \
  --results results \
  --out results/campaign

The aggregator produces:

- campaign-summary.csv
- campaign-summary.md
- correct-qps.svg
- p95-latency.svg
- announced-freshness.svg
- published-freshness.svg
- indexing-rate.svg

These outputs provide comparable Design A / Design B tables and figures for the
report.

## Video evidence

The video should show at least:

1. the physical distributed deployment;
2. service discovery and Search readiness;
3. a successful Search through the gateway;
4. load generation;
5. indexing activity;
6. a controlled node failure;
7. continued routing or observable outage/recovery;
8. task takeover where applicable;
9. freshness evidence;
10. integrity verification;
11. comparison of Design A and Design B results.

## Methodological notes

Correctness comparisons are valid only when both designs use the same fixed
logical corpus.

Runtime index version numbers do not have to be identical between designs.

Index version numbers are diagnostic metadata; logical result equivalence is the
correctness criterion.

The event contract and gateway/log formats must not be changed during the
campaign without notifying the team and updating the measurement tools.
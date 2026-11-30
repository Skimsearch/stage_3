# Stage 3 Experiment Campaign

## Objective

Compare Design A and Design B under equivalent workloads, scaling conditions and
controlled failures while measuring performance, availability, freshness and
data integrity.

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
- comparable node/resource budgets.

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
- SCENARIO = baseline, fault1, fault2 or fault3
- N = number of active cluster nodes before the fault
- RR = repetition number

## Scaling configurations

Run at least three comparable cluster configurations.

Use the same configurations for A and B.

The exact node counts depend on the laboratory machines available. Record the
physical node-to-worker placement for every run.

## Repetitions

Run each comparable baseline configuration at least three times.

Restore a comparable clean baseline before paired A/B measurements.

## Baseline procedure

1. Start all cluster nodes.
2. Confirm Hazelcast membership.
3. Confirm required service replicas.
4. Confirm Search readiness through the gateway.
5. Confirm the fixed corpus is indexed.
6. Generate or verify expected Search results.
7. Start resource monitoring.
8. Start Search load generation.
9. Record the warm-up period.
10. Record the measurement window.
11. Measure freshness when a new index version is published.
12. Run integrity checks.
13. Stop the run.
14. Preserve all raw logs and measurements.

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
   - readiness/routing changes;
   - task takeover;
   - recovery time;
   - freshness;
   - integrity after recovery.
7. Restore the failed node before the next experiment.

## Two-node failure

Repeat the one-node procedure but use the same future UTC timestamp on two
physical nodes with scripts/faults/kill-local-node.ps1.

Only run this experiment when the topology can produce a meaningful result.

## Three-node failure

Repeat with three physical nodes when the available topology permits it.

Record clearly if service availability becomes impossible because the remaining
topology cannot satisfy the required replicas or Hazelcast quorum/backup
conditions.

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

## Freshness

Use:

python3 scripts/freshness/measure_freshness.py

Freshness is measured from:

index-version-published

to the first successful Search response whose:

X-Index-Version >= published version

Do not use served-version-changed as the measurement endpoint.

## Integrity

Before and after controlled failures:

1. Check the datalake:
   scripts/integrity/check_datalake.py

2. Validate Search logical results against the common expected results.

3. When both designs are simultaneously available, reconcile them with:
   scripts/integrity/reconcile_search_results.py

Distinguish temporary unavailability from permanent data loss.

## Evidence to preserve

For every run keep under results/<RunId>/:

- requests.csv
- summary.json
- freshness.csv
- freshness-summary.json
- integrity-before.json
- integrity-after.json
- reconciliation.json when applicable
- fault-marks.csv
- gateway logs
- Worker stdout/stderr logs
- resource measurements
- propagation probe output
- node/task placement evidence

Do not overwrite previous runs.

## Final aggregation

After the campaign run:

python3 scripts/report/aggregate_results.py \
  --results results \
  --out results/campaign

This produces the common tables and graphs used in the report.

## Video evidence

The video should show at least:

1. the physical/distributed deployment;
2. service discovery and Search readiness;
3. a successful Search through the gateway;
4. load generation;
5. a controlled node failure;
6. continued routing or observable outage/recovery;
7. task takeover where applicable;
8. freshness evidence;
9. integrity verification;
10. comparison of Design A and Design B results.
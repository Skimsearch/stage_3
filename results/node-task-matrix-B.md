# Node-by-task matrix, design B (lab 2026-12-07)

Output of `scripts/report/node_task_matrix.py logs/<RunId>` run on each lab computer right after
each run (one row per worker and run). Of the worker logs it reads (`worker-*.log`, `stdout-*.log`),
only those of PC-1424 (w1, and seed1 in the ingest runs) were kept, from the local copy made by
`lab-save.ps1`; the other computers' logs were not committed (`*.log` is ignored and `lab-save.ps1`
did not force-add them) and were deleted with the lab clones. The search column is backed by the
`backend` column of `results/<RunId>/requests.csv` (the worker that answered each request, from the
`X-Backend-Id` header): in `B-roles1-n5-r01`, w1 5077, w2 5066, w3 5070, w4 2729 and w5 4880 successful
requests. The gateway logs of the B-roles runs are empty (0 bytes). Run summaries are in
`results/<RunId>/summary.json`.

Roles per run (same `worker.jar`, only `-Roles` / `WORKER_ROLES` changes):

| Run | crawl | index | search |
|---|---|---|---|
| B-roles1-n5-r01 | w1–w5 | w1–w5 | w1–w5 |
| B-roles1-n5-r02 | w3, w4, w5 | w1–w5 | w1–w5 |
| B-roles1-n5-r03 | w3 | w1–w5 | w1–w5 (no load) |
| B-roles1-n5-r04 | w4 | w1–w5 | w1–w5 (no load) |

## Combined matrix (first evidence of each task)

| Worker | Computer | Ingestion | Indexing | Search |
|---|---|---|---|---|
| w1 | PC-1424 | ✓ r01: `ingest-84` @ 16:18:00.632Z (3 tasks) | ✓ r01: `index-w1-1796660280650-3` @ 16:18:02.190Z | ✓ r01: `req=485d826e571fe1ddf7d177f3d28b42c6` @ 16:18:26.503Z  |
| w2 | PC-1415 | ✓ r01: `ingest-98` @ 16:18:00.592Z (2 tasks) | ✓ r01: `index-w2-1796660280596-2` @ 16:18:01.722Z | ✓ r01: `req=c975389b-206e-46c1-8b35-30d44652b3f4` @ 16:19:23.677Z  |
| w3 | PC-1426 | ✓ r03: `ingest-98` @ 16:35:19.302Z (4 tasks) | ✓ r01: `index-w2-1796660280584-1` @ 16:18:00.858Z | ✓ r01: `req=7227e486-9567-4f5e-a3b0-731df4f32c72` @ 16:19:23.454Z  |
| w4 | PC-1416 | ✓ r04: `ingest-84` @ 16:38:29.594Z (5 tasks) | ✓ r01: `index-w1-1796660280624-1` @ 16:18:00.815Z | ✓ r01: `req=e413e201-3aa9-48ed-bee7-91712844855a` @ 16:19:23.685Z  |
| w5 | PC-1427 | ✓ r02: `ingest-84` @ 16:27:04.701Z (5 tasks) | ✓ r01: `index-w1-1796660280638-2` @ 16:18:01.147Z | ✓ r01: `req=1471078f-b5e8-48ed-a8d7-b491d6acc399` @ 16:19:23.446Z  |

All timestamps are UTC on 2026-12-07. Every worker executed at least one ingestion, one indexing
and one search operation on its own computer.

Ingestion tasks found each book already stored (`ALREADY_READY`): the fixed corpus is unpacked on
every worker, because without a shared folder a book downloaded by one computer would only exist
there. Each such task takes about 1 ms, so the first crawler to poll takes all of them; runs r02–r04
give the crawl role to the remaining workers one at a time.

In r01, w4 was stopped and restarted on purpose during the load to record Hazelcast rebalancing
(`logs-PC-1424/placement.csv`); the 1,878 errors and 38 timeouts of that run fall around those two
moments. r02 (no node stopped) had 0 errors.

# Skimsearch — Stage 3

A distributed search engine for books from Project Gutenberg. One worker program can crawl, index and search; several workers run on different computers behind a gateway, and two index architectures are compared under load and under node failures.

- **Report:** submitted through the virtual campus (PDF).
- **Demonstration video:** https://youtu.be/-xRacIhZXfM (unlisted on YouTube).

## Architecture

Every node runs the same `worker.jar`. Its roles are chosen by configuration (`WORKER_ROLES`), without source changes:

| Role | What it does |
|---|---|
| `crawl` | Downloads a book from Project Gutenberg into the datalake (`batch/{start}-{end}/{id}.header.txt` and `.body.txt`) and then queues it for indexing |
| `index` | Builds the next immutable index version from the previous one plus new books, and publishes it in two steps (candidate, then published) |
| `search` | Answers `GET /search` and `GET /books/{id}` from the published index version |

Workers coordinate through a **Hazelcast** cluster (`skimsearch`): task queues with leases and a reaper that requeues the tasks of a crashed worker, the index version keys, and a lock so that only one index version is built at a time.

### The two designs

| | Design A — local index copies | Design B — distributed in-memory index |
|---|---|---|
| Index | Immutable SQLite file `index-v{N}.db` + manifest (size, SHA-256) | Hazelcast maps `postings-v{N}` and `books-v{N}` |
| Where it lives | A complete copy on every search node (downloaded and verified) | Partitioned over the RAM of all members, 1 backup per partition |
| Query | Reads the local file | Reads local and remote partitions |
| Selected with | `INDEX_DESIGN=A` | `INDEX_DESIGN=B` |

In both designs a new version becomes visible in two steps: Indexing announces a *candidate*, search nodes load it, and Indexing raises the *published* version once enough nodes have it. A search node that has no published version answers `503` on `/health/ready`, so the gateway does not route to it.

### Data flow

```text
                     Client
                       |  GET /search, /books/{id}
                       v
          Gateway: Nginx :8080  <-- Consul Template <-- Consul (health checks)
                       |
          +------------+------------+
          v            v            v
       search       search       search          (workers w2..w5)
          ^            ^            ^
          |  A: copy of index-vN.db | B: Hazelcast partitions
          +------------+------------+
                       |
              index  <-- datalake <-- crawl      (worker w1)
```

The gateway, Consul and Consul Template are supporting infrastructure, not workers. Their configuration is in `deploy/gateway/` (see `deploy/gateway/README.md`). The settings that `lab-node.ps1` applies for each design are documented in `deploy/design-a.env` and `deploy/design-b.env`. `deploy/README.md` has more detailed diagrams of both designs and a reference deployment with shared storage, which is not the laboratory setup.

## Requirements

| Tool | Version used | Where |
|---|---|---|
| Java | 17 or later (lab: Java 26) | every node |
| Apache Maven | 3.x | where you build |
| Python | 3.x (lab: 3.14) | load generator, measurement scripts, index copy in design A |
| PowerShell | Windows PowerShell 5.1 | all scripts |
| Hazelcast | 5.5.0 (embedded in `worker.jar`) | — |
| Consul, Consul Template, Nginx | Consul 1.20.1 (seen in the lab videos), Consul Template 0.39.1 (tested locally; the lab version was not recorded), Nginx 1.26.3 | gateway computer only |

Network: every computer must reach the others on ports 5701 (Hazelcast) and 7003 (Search), and the gateway on 8080 (Nginx) and 8500 (Consul). In design A the search nodes also reach `w1` on 8000 (index files over HTTP), and in the freshness and ingest runs the second crawler `seed1` uses Hazelcast port 5702 on `w1`'s computer.

## Build and test

From the repository root:

```powershell
mvn clean package          # builds all modules and runs the tests
.\scripts\build.ps1        # same, without tests: produces worker\target\worker.jar
```

Modules: `common` (contracts shared by indexing and search), `crawl`, `index`, `search` and `worker` (the program that runs the roles).

## Public API

| Route (gateway :8080) | Description |
|---|---|
| `GET /search?q={term}` | Full-text search. Optional: `author`, `language`, `year`, `offset`, `limit` (default 20) |
| `GET /books/{id}` | Metadata of one book |

The gateway forwards the same path to a search node on port 7003 (no path translation). Each response carries `X-Backend-Id` (the worker that answered) and `X-Index-Version`. `/health/ready` and `/health/live` are only used by Consul and are **not** exposed by the gateway.

Example:

```powershell
curl.exe -i "http://<gateway-ip>:8080/search?q=whale"
```

## Deploying in the laboratory

The scripts in `scripts/lab/` start each node with the right configuration. A run is identified by a **run ID** `<A|B>-<scenario>-n<N>-r<RR>`: the letter selects the design, `n3` uses workers `w1..w3`, `n4` adds `w4`, `n5` adds `w5`. By default `w1` has the roles `crawl,index` and the others `search`.

**1. On every computer** (once):

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force
mvn clean package
.\scripts\lab\lab-setup.ps1 -DatalakeZip experiments\corpus\skimsearch-corpus-stage1-fallback.zip
copy scripts\lab\lab-ips.example.json scripts\lab\lab-ips.json   # then write the real IPs
.\scripts\lab\lab-check.ps1
```

`lab-ips.json` lists the gateway and `w1`..`w5` (it is not committed).

**2. On the gateway computer**, with Consul, Consul Template and Nginx on the `PATH` of every window. The order matters: Consul Template exits (code 14) if Nginx is not running, and Nginx does not start without its `logs` and `temp` folders.

```powershell
# window 1
consul agent -dev -bind <gateway-ip> -client 0.0.0.0 -ui

# window 2, from deploy\gateway
New-Item -ItemType Directory -Force logs, temp
consul-template -config consul-template.hcl -once   # writes the upstream file; the nginx reload error is expected here
nginx -p . -c nginx.conf

# window 3, from deploy\gateway
consul-template -config consul-template.hcl
```

`consul agent -server` failed on the lab accounts ("Access is denied"), so the lab used `-dev`. Start Nginx only once (two Nginx masters left one serving an empty upstream in the lab), and keep Nginx on the `PATH` of the Consul Template window: Consul Template reloads Nginx whenever the set of ready search nodes changes. Before each load, check that `curl.exe -i "http://<gateway-ip>:8080/search?q=whale"` returns `200` with an `X-Backend-Id`.

**3. Start the workers** — `w1` first, then the others — with the same run ID on every computer:

```powershell
# Design A, three workers
.\scripts\lab\lab-node.ps1 -Node w1 -Run A-baseline-n3-r01     # on w1's computer
.\scripts\lab\lab-node.ps1 -Node w2 -Run A-baseline-n3-r01     # on w2's computer
.\scripts\lab\lab-node.ps1 -Node w3 -Run A-baseline-n3-r01     # on w3's computer

# Design B: the same commands with a B- run ID
.\scripts\lab\lab-node.ps1 -Node w1 -Run B-baseline-n3-r01

# Other roles for a node (design B), e.g. a worker that crawls, indexes and searches
.\scripts\lab\lab-node.ps1 -Node w2 -Run B-roles1-n5-r01 -Roles crawl,index,search -IndexBatchSize 1
```

In design A, `w1` also serves its index folder over HTTP (port 8000) and each search node copies the published versions with `scripts/lab/sync_index_http.py`, because the laboratory had no shared network folder. Search nodes print `READY` when they can serve.

**4. Stop and save** a run on every computer:

```powershell
.\scripts\lab\lab-node-stop.ps1
.\scripts\lab\lab-save.ps1 -RunId <RunId> -UsbPath "$HOME\Downloads\skimsearch-results"
```

`lab-save.ps1` copies the logs to `results/<RunId>/` and pushes them to the branch `lab-results-<date>`. Save one computer at a time to avoid rejected pushes. `.gitignore` ignores `*.log` except under `results/`, so the worker and gateway logs are pushed too. `lab-save.ps1` copies the gateway log of the run (`deploy/gateway/logs/gateway-<RunId>.log`) and never overwrites a saved log with a smaller one. Both fixes came after the laboratory sessions, which is why some logs are missing (see below).

## Running the experiments

All commands from the repository root.

**Dataset.** `experiments/corpus/skimsearch-corpus-stage1-fallback.zip` contains books 84, 98, 1342, 1661, 2701 and 11 in the datalake layout (`datalake/batch/0-999/{id}.header.txt` and `.body.txt`), taken from our Stage 1 download of Project Gutenberg (public domain). `lab-setup.ps1 -DatalakeZip` unpacks it into `data/datalake`. The same books can be obtained again by seeding their IDs to a worker with the `crawl` role (e.g. `-Corpus "84,98,1342,1661,2701"`), but Gutenberg's current files differ by a few bytes, so the expected results apply to the zip. Queries: `experiments/queries-stage1-fallback.txt`; expected results: `experiments/expected/search-results-stage1-fallback.json`.

The ingest runs download from Gutenberg into an empty datalake: `w1` the five corpus books, then `seed1` these 20 books during the load: `11,16,35,36,46,55,74,76,113,120,174,219,345,1080,1260,1400,1952,2542,4300,5200`.

| Step | Command |
|---|---|
| Load (on the gateway computer) | `python scripts/load/load_generator.py --url http://<gateway>:8080 --queries experiments/queries-stage1-fallback.txt --expected experiments/expected/search-results-stage1-fallback.json --concurrency 10 --warmup 10 --duration 60 --run-id <RunId>` |
| Resource monitor | `.\scripts\monitor-node.ps1 -RunId <RunId>` (started by `lab-node.ps1` on workers) |
| Kill a node | `.\scripts\faults\kill-local-node.ps1 -RunId <RunId> -Label fault-1node` (on the node to kill) |
| Add a book during a run | `.\scripts\lab\lab-node.ps1 -Node seed1 -Run <RunId> -FreshBooks "11"` (on w1's computer) |
| Datalake integrity | `python scripts/integrity/check_datalake.py --datalake data/datalake --output results/<RunId>/integrity-before.json` |
| Indexing rate | `python scripts/indexing/measure_indexing.py --index-log logs/<RunId>/stdout-w1.log --out results/<RunId>/indexing-summary.json` |
| Ingestion rate | `python scripts/ingestion/measure_ingestion.py --log logs/<RunId>/stdout-w1.log --log logs/<RunId>/stdout-seed1.log --datalake data/datalake-runs/<RunId> --out results/<RunId>/ingestion-summary.json` |
| Freshness | `python scripts/freshness/measure_freshness.py --requests results/<RunId>/requests.csv --index-log logs/<RunId>/stdout-w1.log --out results/<RunId>` |
| Hazelcast placement (B) | `.\scripts\placement.ps1 -Addresses "<w1-ip>:5701" -Watch -DurationSec 90 -RunId <RunId>` |
| Node-by-task matrix | `python scripts/report/node_task_matrix.py results/<RunId> [results/<RunId2> ...]` |
| Discovery propagation (JDK only, no build) | `java scripts/search/PropagationProbe.java --gateway http://<gateway>:8080 --consul http://<gateway>:8500 --run-id <RunId> --query whale --rate 20 --out results`; type marks such as `kill w2` or `start w2` in its console and `end` to finish |

Scenarios: `baseline` (healthy cluster), `fault1` (one search node killed during the load), `fault2` (two search nodes killed at nearly the same time: 0.2 s apart in A, 2.8 s apart in B), `freshness` (one book added during the load), `ingest` (empty datalake, 20 books downloaded during the load, one node killed), `propagation` (a node leaves, restarts and is killed), `roles` (workers with combined roles).

## Results

Raw results are in `results/<RunId>/`: `summary.json` and `requests.csv` from the load generator, the gateway log, `logs-PC-*/` (resource use and, where kept, worker logs) and the summaries of the measurement scripts. The runs used in the report:

| Report table | Runs |
|---|---|
| Search throughput and scaling | `A/B-baseline-n3-r01`, `r02`; `A/B-baseline-n4-r01`; `A/B-baseline-n5-r01` |
| Indexing | the baseline and fault1 runs; `A/B-ingest-n3-r01` |
| Ingestion | `A-ingest-n3-r01`, `B-ingest-n3-r01` |
| Freshness | `A-freshness-n3-r02`, `B-freshness-n3-r01` |
| Resource use | `A/B-baseline-n5-r01` |
| Node failures | `A/B-fault1-n3-r01`, `r02`; `A/B-fault2-n5-r01`; `A/B-ingest-n3-r01`; `B-roles1-n5-r01` |
| Hazelcast placement | `B-roles1-n5-r01` (`logs-PC-1424/placement.csv`) |
| Node-by-task matrix | `B-roles1-n5-r01` to `r04`; `results/node-task-matrix-B.md` |
| Discovery propagation | `A-propagation-n3-r02`, `B-propagation-n3-r01` |
| Task takeover (one computer, before the lab) | `resultados-worker.md` (`scripts/run-failover-experiment.ps1`) |

Other evidence: `results/lab-check/` holds the output of `lab-check.ps1` on the laboratory computers (IP addresses and installed tools, taken before the setup).

Not used: `A-propagation-n3-r01` (wrong probe URL, every request 404) and `A-freshness-n3-r01` (the book was added before the load). Loads that failed because of the gateway were discarded and are not in the repository. An earlier take of `B-propagation-n3-r01` (15:31 UTC) was repeated and overwritten: after w2 left, 305 of 1,586 requests failed; its requests are still in the gateway log of that run.

**Missing logs.** The gateway logs of `A/B-baseline-n4-r01`, `A/B-baseline-n5-r01`, `A/B-fault2-n5-r01`, `A-ingest-n3-r01` and `B-roles1-n5-r01`/`r02` are empty (0 bytes): the gateway log was rotated correctly, but `lab-save.ps1` ran after the rotation and copied the new, empty `gateway.log` over the good copy in `results/<RunId>/`. For those runs the backend that answered every request is in the `backend` column of `requests.csv`, which is the search evidence of the node-by-task matrix. Of the 7 December worker logs only those of `w1` and `seed1` (`logs-PC-1424/`) were kept.

## Known limits

- The laboratory had no shared network folder, so each worker has a local datalake (the corpus is unpacked on every worker) and design A copies the index over HTTP. In design A only `w1` indexes.
- The corpus is small (five books; 25 in the ingest runs).
- Design B keeps one backup per partition: after losing one member it keeps the whole index, but there is an outage until the backups are promoted (4–13 s; 9,132 failed requests in `B-fault1-n3-r02`). Losing two members at once loses part of the index (`B-fault2-n5-r01`).
- Throughput with 3 or more search nodes is limited by the load client (10 threads).

## Repository structure

```text
common/           Contracts shared by indexing and search (manifest, Hazelcast names, reader)
crawl/            Crawling role (Gutenberg download, datalake)
index/            Indexing role (designs A and B, publication, version cleanup)
search/           Search role (HTTP API, readers for A and B, Consul registration)
worker/           Worker program: roles, task queue, leases, reaper
deploy/           Deployment guide, gateway configuration (Nginx, Consul Template), design-a.env, design-b.env
docs/             Design B contract
experiments/      Queries, expected results, campaign plan, corpus (queries.txt is only for doc-count-series.ps1, not used in the runs)
scripts/lab/      Lab scripts: setup, check, start/stop nodes, save results, index copy
scripts/dev/      Development utility (PublishVersion.java: publishes an index version by hand)
scripts/          Load, faults, integrity, measurement and report scripts
results/          Raw results of every run, by run ID
```

# Deployment Guide — SkimSearch Stage 3

> **Reference deployment.** This guide describes the general deployment with a shared network
> folder (NFS/SMB) for the datalake and the design A index files. The laboratory had no shared
> folder: there, each worker had a local datalake, design A copied the index over HTTP, every
> worker used ports 5701 and 7003 on its own computer, and the nodes were started with
> `scripts/lab/lab-node.ps1`. That laboratory deployment, used for every reported result, is in
> the main [README](../README.md#deploying-in-the-laboratory). The configuration of each design
> in the laboratory is in [`design-a.env`](design-a.env) and [`design-b.env`](design-b.env).

Distributed ingestion, indexing, and search system executed via a **single binary (`worker.jar`)** that dynamically activates roles by configuration and coordinates tasks, leases, and index version metadata across a **Hazelcast (`skimsearch`)** cluster.

---

## 1. Architecture and Deployment Decisions

* **Single worker binary (`worker`):** Each node runs `worker/target/worker.jar` configured with its identity (`WORKER_ID`) and roles (`WORKER_ROLES`: `crawl`, `index`, `search`, or comma-separated combinations).
* **Coordination and fault tolerance (Hazelcast):**
  * **Work queues:** `tasks-pending-ingest` and `tasks-pending-index` (`IQueue`), consumed atomically (`poll()`) according to each worker's active roles.
  * **Crash recovery (*Leases* + *Reaper*):** `tasks-inflight` map paired with `task-leases` with TTL (`LEASE_TTL_MS`), periodic renewal (`LEASE_RENEW_MS`), and a *reaper* thread across nodes (`REAPER_INTERVAL_MS`) that requeues orphaned tasks without relying on clock synchronization across machines.
  * **Indexing mutual exclusion:** `HazelcastBuildLock` serializes index version builds and publication.
  * **Batching (`BatchingTaskSink`):** Groups ready books into batches of size `INDEX_BATCH_SIZE` or every `INDEX_BATCH_FLUSH_MS` ms before enqueueing `index` tasks, avoiding full SQLite index builds per individual book.
* **Storage and Designs:**
  * **Design A:** Documents in `DATALAKE_DIR` (shared folder) and immutable versioned SQLite indexes in `SHARED_INDEX_DIR`. Each `search` node copies the published version to its `LOCAL_DIR` before returning `200` on `GET /health/ready`.
  * **Design B:** Documents in `DATALAKE_DIR` and an inverted index distributed across Hazelcast cluster RAM (`IMap`), eliminating per-node `.db` file copying.
* **Routing and service discovery (`deploy/gateway/`):** Consul discovers healthy instances via `GET /health/ready`, `consul-template` regenerates the Nginx *upstream*, and Nginx automatically retries on `503` responses (`proxy_next_upstream error timeout http_503`).

---

## 2. Deployment Diagrams

### 2.1. Design A — Versioned SQLite Index on Shared Storage + Local Replica on Search

```mermaid
flowchart TB
    Client([HTTP Client]) -->|GET /search, /books/id| Nginx

    subgraph GatewayNode["Gateway Node"]
        Nginx["Nginx Reverse Proxy<br/>(proxy_next_upstream http_503)"]
        ConsulSrv["Consul Server + consul-template<br/>(Health check: GET /health/ready)"]
        ConsulSrv -.->|Updates upstream| Nginx
    end

    subgraph Cluster["SkimSearch Distributed Cluster (Lab Network / TCP-IP)"]
        subgraph Node1["Worker Node 1 (WORKER_ID=w1 | ROLES=crawl,index | INDEX_DESIGN=A)"]
            W1Loop["WorkerLoop + Reaper"]
            Crawl1["Ingestion Role<br/>(BatchingTaskSink)"]
            Index1["Indexing Role<br/>(IndexBuilders: design A,<br/>one SQLite file per version)"]
            Clean1["VersionCleanup<br/>(deletes index-vN.db older than N-1)"]
            HZ1["Hazelcast Member (:5701)"]
            W1Loop --> Crawl1
            W1Loop --> Index1
        end

        subgraph Node2["Worker Node 2 (WORKER_ID=w2 | ROLES=search | INDEX_DESIGN=A)"]
            Search2["Search Role (:7003)<br/>(SQLite reader on a local copy)"]
            Local2[("LOCAL_DIR<br/>Active SQLite copy")]
            HZ2["Hazelcast Member (:5702)"]
            Search2 --> Local2
        end

        subgraph Node3["Worker Node 3 (WORKER_ID=w3 | ROLES=search | INDEX_DESIGN=A)"]
            Search3["Search Role (:7004)<br/>(SQLite reader on a local copy)"]
            Local3[("LOCAL_DIR<br/>Active SQLite copy")]
            HZ3["Hazelcast Member (:5703)"]
            Search3 --> Local3
        end

        HZ1 <-->|"Cluster 'skimsearch'<br/>Queues: tasks-pending-ingest, tasks-pending-index<br/>Maps: tasks-data, tasks-inflight, task-leases (TTL), tasks-done, tasks-failed<br/>index-meta, index-versions, search-loaded, index-locks"| HZ2
        HZ2 <--> HZ3
        HZ1 <--> HZ3
    end

    subgraph SharedStorage["Shared Network Storage (NFS / SMB / MinIO)"]
        Datalake[("DATALAKE_DIR<br/>Complete books")]
        SharedIdx[("SHARED_INDEX_DIR<br/>index-v1.db, index-v2.db...<br/>published-version.txt")]
    end

    Nginx -->|HTTP Load Balancing| Search2
    Nginx -->|HTTP Load Balancing| Search3
    Search2 -.->|Registration + /health/ready| ConsulSrv
    Search3 -.->|Registration + /health/ready| ConsulSrv

    Crawl1 -->|Writes books| Datalake
    Index1 -->|Reads books| Datalake
    Index1 -->|Publishes new .db version| SharedIdx
    Clean1 -->|Deletes old versions| SharedIdx
    SharedIdx -.->|Downloads published version| Local2
    SharedIdx -.->|Downloads published version| Local3
```

### 2.2. Design B — Distributed Inverted Index in Hazelcast RAM

```mermaid
flowchart TB
    Client([HTTP Client]) -->|GET /search, /books/id| Nginx

    subgraph GatewayNode["Gateway Node"]
        Nginx["Nginx Reverse Proxy<br/>(proxy_next_upstream http_503)"]
        ConsulSrv["Consul Server + consul-template<br/>(Health check: GET /health/ready)"]
        ConsulSrv -.->|Updates upstream| Nginx
    end

    subgraph Cluster["SkimSearch Distributed Cluster (Hazelcast Shared RAM)"]
        subgraph Node1["Worker Node 1 (WORKER_ID=w1 | ROLES=crawl,index | INDEX_DESIGN=B)"]
            Crawl1["Ingestion Role<br/>(BatchingTaskSink)"]
            Index1["Indexing Role<br/>(IndexBuilders: design B,<br/>writes postings-vN and books-vN)"]
            Clean1["VersionCleanup<br/>(destroys the maps of versions older than N-1)"]
            HZ1["Hazelcast Member (:5701)<br/>Index RAM partitions + 1 backup"]
        end

        subgraph Node2["Worker Node 2 (WORKER_ID=w2 | ROLES=search | INDEX_DESIGN=B)"]
            Search2["Search Role (:7003)<br/>(HazelcastIndexReader, pinned version)"]
            HZ2["Hazelcast Member (:5702)<br/>Index RAM partitions + 1 backup"]
        end

        subgraph Node3["Worker Node 3 (WORKER_ID=w3 | ROLES=search | INDEX_DESIGN=B)"]
            Search3["Search Role (:7004)<br/>(HazelcastIndexReader, pinned version)"]
            HZ3["Hazelcast Member (:5703)<br/>Index RAM partitions + 1 backup"]
        end

        HZ1 <-->|"Partitions + 1 backup<br/>postings-v{N} (term to int[] pairs), books-v{N} (bookId to JSON)<br/>index-meta, index-versions, search-loaded<br/>Task queues and leases"| HZ2
        HZ2 <--> HZ3
        HZ1 <--> HZ3
    end

    Datalake[("DATALAKE_DIR<br/>Shared document folder")]
    Marker[("SHARED_INDEX_DIR/design-b<br/>published-version.txt")]

    Nginx --> Search2
    Nginx --> Search3
    Search2 -.->|Registration + /health/ready| ConsulSrv
    Search3 -.->|Registration + /health/ready| ConsulSrv

    Crawl1 -->|Saves documents| Datalake
    Index1 -->|Reads documents| Datalake
    Index1 -->|Writes postings and books| HZ1
    Index1 -->|Keeps the published number<br/>(survives a full restart)| Marker
    Clean1 -->|Destroys old maps| HZ1
    Search2 -->|Reads maps of one version| HZ2
    Search3 -->|Reads maps of one version| HZ3
```

---

## 3. Prerequisites

* **Java 17+** and **Maven 3.8+**.
* **Network:** Open ports across lab machines:
  * `5701+`: Internal Hazelcast cluster communication (`portAutoIncrement=false`).
  * `7003+`: HTTP API for each `search` instance.
  * `80` / `8080`: Public Nginx port on the *gateway* node.
  * `8500`: Consul HTTP API on the *gateway* node.
* **Shared storage:** Network folder mounted on all nodes running `crawl`, `index`, or `search` (Design A).

---

## 4. Build

From the repository root:

```powershell
# Windows (PowerShell)
.\scripts\build.ps1
```

```bash
# Linux / macOS
mvn clean package -DskipTests
```

Produces the self-contained executable JAR at `worker/target/worker.jar`.

---

## 5. Environment Variables

| Variable | Required | Default | Description |
| :--- | :---: | :--- | :--- |
| `RUN_ID` | Yes (tests) | `local-dev` | Run identifier: `<design>-<service>-<n>nodes-runNN` (e.g., `A-worker-2nodes-run01`). |
| `WORKER_ID` | Yes | Random | Unique process identifier (e.g., `w1`, `w2`). |
| `WORKER_ROLES` | Yes | `search` | Comma-separated active roles: `crawl`, `index`, `search`. |
| `HZ_CLUSTER_NAME` | No | `skimsearch` | Hazelcast cluster name. |
| `HZ_PORT` | Yes | `5701` | Hazelcast TCP port on this process (must be unique per IP). |
| `HZ_PUBLIC_ADDRESS` | Multi-PC | *(empty)* | `IP:port` reachable by other PCs (e.g., `192.168.1.11:5701`). |
| `HZ_MEMBERS` | Yes | `127.0.0.1` | Comma-separated list of TCP-IP cluster members. |
| `DATALAKE_DIR` | Yes (`crawl`/`index`) | `data/datalake` | Path to shared datalake directory. |
| `SHARED_INDEX_DIR` | Yes (`index`/`search` A) | `data/shared-index` | Path to shared index versions directory. |
| `LOCAL_DIR` | Yes (`search` A) | `data/local/<id>` | Local directory where `search` copies its active SQLite index. |
| `SEARCH_PORT` | Yes (`search`) | `7003` | HTTP port for the Search service. |
| `SEARCH_THREADS` | No | `50` | Search HTTP server worker threads (script default; the code default is 250). |
| `CONSUL_URL` | With gateway | *(empty)* | Consul agent URL (e.g., `http://192.168.1.10:8500`). |
| `SEARCH_ADVERTISE_HOST` | With gateway | `127.0.0.1` | Host/IP advertised by Search to Consul. |
| `LEASE_TTL_MS` | No | `6000` | Lease time-to-live (ms) for a claimed task. |
| `LEASE_RENEW_MS` | No | `2000` | Lease renewal interval (ms) while a task is running. |
| `REAPER_INTERVAL_MS` | No | `1000` | Interval (ms) at which the *reaper* checks for expired leases. |
| `TASK_MAX_ATTEMPTS` | No | `3` | Maximum attempts before moving a task to `tasks-failed`. |
| `INDEX_BATCH_SIZE` | No | `5` | Number of ready books grouped before creating an `index` task. |
| `INDEX_BATCH_FLUSH_MS` | No | `3000` | Max wait time (ms) before flushing a partial `index` batch. |
| `SEED_BOOKS` | No | *(empty)* | Optional list of initial book IDs to enqueue as `ingest` tasks on startup. |
| `INDEX_DESIGN` | No | `A` | Index design to use. Allowed values: `A` or `B`. **Must be the same across all workers.** |
| `RETENTION_INTERVAL_SECONDS` | No | `30` | Every how many seconds a worker with the `index` role deletes the index versions that are no longer needed (design A: files; design B: maps). `0` disables it. |


---

## 6. Deployment on Several Machines with Shared Storage (reference; not the laboratory setup)

### Step A — Gateway Node (Consul + Nginx)
On the machine acting as gateway, follow [`deploy/gateway/README.md`](gateway/README.md) to start Consul Server, `consul-template`, and Nginx.

### Step B — Worker Nodes (Example with 3 PCs on `192.168.1.x`)

* **PC 1 (`192.168.1.11`) — Roles `crawl,index`:**
  ```bash
  export RUN_ID="A-e2e-3nodes-run01"
  export WORKER_ID="w1"
  export WORKER_ROLES="crawl,index"
  export HZ_PORT=5701
  export HZ_PUBLIC_ADDRESS="192.168.1.11:5701"
  export HZ_MEMBERS="192.168.1.11:5701,192.168.1.12:5701,192.168.1.13:5701"
  export DATALAKE_DIR="/mnt/shared/datalake"
  export SHARED_INDEX_DIR="/mnt/shared/indexes"
  java -jar worker/target/worker.jar
  ```

* **PC 2 (`192.168.1.12`) — Role `search`:**
  ```bash
  export RUN_ID="A-e2e-3nodes-run01"
  export WORKER_ID="w2"
  export WORKER_ROLES="search"
  export HZ_PORT=5701
  export HZ_PUBLIC_ADDRESS="192.168.1.12:5701"
  export HZ_MEMBERS="192.168.1.11:5701,192.168.1.12:5701,192.168.1.13:5701"
  export SEARCH_PORT=7003
  export SEARCH_ADVERTISE_HOST="192.168.1.12"
  export CONSUL_URL="http://192.168.1.10:8500"
  export SHARED_INDEX_DIR="/mnt/shared/indexes"
  export LOCAL_DIR="/tmp/skimsearch-w2"
  java -jar worker/target/worker.jar
  ```

* **PC 3 (`192.168.1.13`) — Role `search`:**
  Same as PC 2 with `WORKER_ID="w3"`, `HZ_PUBLIC_ADDRESS="192.168.1.13:5701"`, `SEARCH_ADVERTISE_HOST="192.168.1.13"`, and `LOCAL_DIR="/tmp/skimsearch-w3"`.

---

## 7. Helper Scripts and Fault-Tolerance Analysis

### Lifecycle management (Windows PowerShell)
* **Start a worker in background:**
  ```powershell
  .\scripts\start-worker.ps1 -WorkerId w1 -Roles "crawl,index" -RunId A-worker-2nodes-run01 -HzPort 5701 -Background
  ```
* **Graceful stop or forced crash (`-Force`):**
  ```powershell
  .\scripts\stop-worker.ps1 -WorkerId w2 -RunId A-worker-2nodes-run01 -Force
  ```
* **Automated *failover* experiment:**
  ```powershell
  .\scripts\run-failover-experiment.ps1 -RunId A-worker-2nodes-run04 -LeaseTtlMs 4000 -LeaseRenewMs 1500 -ReaperIntervalMs 500
  ```

### Logs and metrics extraction
Each process writes structured events (`ts=<Instant> event=<name> workerId=<id> ...`) to `logs/<RUN_ID>/worker-<WORKER_ID>.log`.

To generate the **worker × task matrix** and compute **failover reclaim times** after a run:

```bash
java scripts/worker/AnalyzeWorkerLogs.java A-worker-2nodes-run04
```

### Old index versions (cleanup)
A worker with the `index` role runs `VersionCleanup` in the background (`RETENTION_INTERVAL_SECONDS`).
It keeps the published version N, the version just below it and every candidate above it, and deletes
the rest: in design A the files index-vN.db and index-vN.manifest.json, in design B the maps `postings-vN` and `books-vN`
(otherwise they stay in the RAM of the cluster for ever). Only one member cleans at a time. Each
deletion is logged as `event=version-deleted`.

### Where the data lives and how the cluster rebalances
`PlacementTool` joins the cluster as a client (it owns no partitions) and asks every member for the
entries it owns and the entries it keeps as backup. The workers must run a `worker.jar` that contains it.

```powershell
# Snapshot: partitions per member, entries and MB owned / as backup
.\scripts\placement.ps1 -Addresses 192.168.1.10:5701,192.168.1.11:5701

# Rebalance measurement: leave it running, then start or stop a worker
.\scripts\placement.ps1 -Addresses 192.168.1.10:5701 -Watch -RunId B-worker-3nodes-run01
```

With `-Watch`, when the number of members changes it prints `event=membership-change` and later
`event=rebalance-done` with `partitionsBalancedMs` (every member owns its share of the partitions and
the primary entries are complete again) and `backupsRestoredMs` (the backups are complete again, so the
cluster is safe). Both are counted from the first sample that saw the change, so they carry an error of
about one sampling interval (`-IntervalMs`, 500 by default). The samples go to `logs/<RunId>/placement.csv`.

### CPU, memory and network per node
Run on every lab computer, with the same RunId as the workers:

```powershell
.\scripts\monitor-node.ps1 -RunId B-worker-3nodes-run01
```

It writes `logs/<RunId>/resources-<COMPUTERNAME>.csv` (machine CPU, memory used, network KB/s, and the CPU
and memory of the worker JVMs). Traffic between two workers on the same computer goes through loopback and
is not counted in the network columns.

### Tests
`mvn -pl worker -am test` runs the tests of the task queue (claim, retries, lease expiry and reaper),
the batching of index tasks, the configuration and the version cleanup.

Worker events appear in both worker-<id>.log and stdout-<id>.log. Parse worker events (task-*, version-deleted...) from worker-<id>.log, and only Search events (access log, index-loaded, served-version-changed...) from stdout-<id>.log.
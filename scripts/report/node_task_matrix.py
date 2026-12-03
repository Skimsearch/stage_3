#!/usr/bin/env python3
"""
Node-by-task matrix: which worker executed an ingestion, an indexing and a search operation,
with one identifier of each as evidence, and the computer it ran on.

Inputs are the folders that lab-save.ps1 writes (results/<RunId>/), one or more:
  - logs-<COMPUTER>/worker-<wN>.log   task-completed events (type=ingest / type=index, taskId)
  - logs-<COMPUTER>/stdout-<wN>.log   search requests served (path=/search, status=200, req=)
  - gateway-<COMPUTER>.log            backend that answered each public request (backend=, req=)

A plain logs/<RunId> folder of one machine also works (computer = this folder's name), which is
enough for a quick check in the lab of the workers on that machine.

Usage:
  python scripts/report/node_task_matrix.py results/B-roles1-n5-r01
  python scripts/report/node_task_matrix.py results/B-roles1-n5-r01 results/B-roles1-n5-r02 --out results/node-task-matrix-B.md
"""
import argparse
import re
import socket
import sys
from collections import defaultdict
from pathlib import Path

KV = re.compile(r'(\w+)=("[^"]*"|\S+)')
WORKER_LOG = re.compile(r'^worker-(.+)\.log$')
STDOUT_LOG = re.compile(r'^stdout-(.+)\.log$')
TASKS = ("ingest", "index", "search")


def fields(line):
    return {k: v.strip('"') for k, v in KV.findall(line)}


def computer_of(log_file: Path, run_dir: Path) -> str:
    parent = log_file.parent
    if parent.name.startswith("logs-"):
        return parent.name[len("logs-"):]
    return parent.name if parent != run_dir else socket.gethostname()


class Matrix:
    def __init__(self):
        self.count = defaultdict(int)          # (worker, task) -> operations
        self.example = {}                      # (worker, task) -> "run: id @ ts"
        self.hosts = defaultdict(set)          # worker -> computers

    def add(self, worker, task, run, ident, ts, host=None):
        self.count[(worker, task)] += 1
        self.example.setdefault((worker, task), f"{run}: {ident} @ {ts}")
        if host:
            self.hosts[worker].add(host)

    def workers(self):
        return sorted({w for w, _ in self.count} | set(self.hosts))


def read_run(run_dir: Path, m: Matrix):
    run = run_dir.name
    gateway_seen = False
    for f in sorted(run_dir.rglob("*.log")):
        name = f.name
        w = WORKER_LOG.match(name)
        if w:
            worker = w.group(1)
            host = computer_of(f, run_dir)
            m.hosts[worker].add(host)
            for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
                if "event=task-completed" not in line:
                    continue
                kv = fields(line)
                if kv.get("type") in ("ingest", "index"):
                    m.add(kv.get("workerId", worker), kv["type"], run, kv.get("taskId", "?"), kv.get("ts", "?"), host)
        elif name.startswith("gateway-"):
            gateway_seen = True
            for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
                kv = fields(line)
                backend = kv.get("backend", "-")
                if kv.get("status") == "200" and backend not in ("", "-") and "/search" in kv.get("uri", ""):
                    m.add(backend, "search", run, "req=" + kv.get("req", "?"), kv.get("ts", "?"))
    if not gateway_seen:
        # no gateway log here (quick check on one machine): count the searches each worker answered
        for f in sorted(run_dir.rglob("stdout-*.log")):
            s = STDOUT_LOG.match(f.name)
            if not s:
                continue
            worker = s.group(1)
            for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
                if "path=/search" in line and "status=200" in line:
                    kv = fields(line)
                    m.add(kv.get("worker", worker), "search", run, "req=" + kv.get("req", "?"),
                          kv.get("ts", "?"), computer_of(f, run_dir))


def render(m: Matrix, runs):
    out = [f"# Node-by-task matrix ({', '.join(runs)})", "",
           "| Worker | Computer | Ingestion | Indexing | Search |",
           "|---|---|---|---|---|"]
    for w in m.workers():
        cells = []
        for t in TASKS:
            n = m.count.get((w, t), 0)
            cells.append(f"✓ {n} ({m.example[(w, t)]})" if n else "✗")
        out.append(f"| {w} | {', '.join(sorted(m.hosts.get(w, set()))) or '?'} | " + " | ".join(cells) + " |")
    missing = [f"{w}:{t}" for w in m.workers() for t in TASKS if not m.count.get((w, t))]
    out += ["", "Missing: " + (", ".join(missing) if missing else "none — every worker executed all three tasks")]
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("runs", nargs="+", help="results/<RunId> folders (or logs/<RunId>)")
    ap.add_argument("--out", help="also write the table to this Markdown file")
    args = ap.parse_args()
    m = Matrix()
    names = []
    for r in args.runs:
        d = Path(r)
        if not d.is_dir():
            sys.exit(f"not a folder: {d}")
        read_run(d, m)
        names.append(d.name)
    text = render(m, names)
    sys.stdout.write(text)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
Ingestion throughput from the worker logs of one run.

A book counts as ingested when its crawl task logs `crawl-completed ... result=DOWNLOADED`
(the header and body are already in the datalake at that point). Books that were already
stored (`result=ALREADY_READY`) are reported apart and never counted as downloads.

Two throughputs, per worker and over all logs:
  books_per_second       = downloaded books / (last DOWNLOADED - first ingest claim): wall clock,
                           includes any idle time (e.g. between w1's corpus and seed1's books);
  books_per_busy_second  = downloaded books / sum over books of (DOWNLOADED - its claim): the
                           time actually spent downloading and storing; the figure to report.
With --datalake, also MB/s from the size of the downloaded bodies.

Usage (run IDs with scenario "ingest", where w1 and seed1 start from an empty datalake):
  python scripts/ingestion/measure_ingestion.py --log logs/A-ingest-n3-r01/stdout-w1.log \
      --log logs/A-ingest-n3-r01/stdout-seed1.log \
      --datalake data/datalake-runs/A-ingest-n3-r01 --out results/A-ingest-n3-r01/ingestion-summary.json
"""
import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

KV = re.compile(r'(\w+)=("[^"]*"|\S+)')


def fields(line):
    return {k: v.strip('"') for k, v in KV.findall(line)}


def parse_ts(ts):
    # 2026-12-03T15:58:21.792287800Z -> keep microseconds
    m = re.match(r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d+))?Z', ts)
    if not m:
        raise ValueError(f"bad timestamp {ts}")
    base = datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    frac = (m.group(2) or "0")[:6].ljust(6, "0")
    return base.timestamp() + int(frac) / 1e6


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def body_bytes(datalake, book_id):
    if not datalake:
        return None
    hits = list(Path(datalake).rglob(f"{book_id}.body.txt"))
    return hits[0].stat().st_size if hits else None


def summarise(claims, done, datalake, busy=None):
    """claims: list of ts; done: list of (ts, bookId); busy: seconds spent on those downloads."""
    if not claims or not done:
        return {"books_downloaded": len(done)}
    start, end = min(claims), max(t for t, _ in done)
    span = max(end - start, 1e-9)
    out = {
        "books_downloaded": len(done),
        "first_claim_utc": iso(start),
        "last_download_utc": iso(end),
        "elapsed_s": round(span, 3),
        "books_per_second": round(len(done) / span, 3),
    }
    if busy:
        out["busy_s"] = round(busy, 3)
        out["books_per_busy_second"] = round(len(done) / busy, 3)
    sizes = [body_bytes(datalake, b) for _, b in done]
    if datalake and all(s is not None for s in sizes):
        mb = sum(sizes) / 1e6
        out["megabytes_downloaded"] = round(mb, 3)
        out["megabytes_per_second"] = round(mb / span, 3)           # wall clock, includes idle time
        if busy:
            out["megabytes_per_busy_second"] = round(mb / busy, 3)  # the figure to report
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--log", action="append", required=True, help="stdout-<worker>.log (repeat for each crawler)")
    ap.add_argument("--datalake", help="the run's datalake folder, to add MB/s")
    ap.add_argument("--out", help="write the summary JSON here")
    args = ap.parse_args()

    claims, done, already, workers = [], [], [], {}
    open_claims = {}                      # (worker, bookId) -> ts of its latest ingest claim
    busy = {}                             # worker -> seconds between claim and DOWNLOADED
    for path in args.log:
        for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
            if "event=task-claimed" in line and "type=ingest" in line:
                kv = fields(line)
                t = parse_ts(kv["ts"])
                claims.append(t)
                w = kv.get("workerId", "?")
                workers.setdefault(w, ([], []))[0].append(t)
                open_claims[(w, kv.get("taskId", "").replace("ingest-", ""))] = t
            elif "event=crawl-completed" in line:
                kv = fields(line)
                t, book = parse_ts(kv["ts"]), kv.get("bookId", "?")
                if kv.get("result") == "DOWNLOADED":
                    w = kv.get("workerId", "?")
                    done.append((t, book))
                    workers.setdefault(w, ([], []))[1].append((t, book))
                    if (w, book) in open_claims:
                        busy[w] = busy.get(w, 0.0) + t - open_claims.pop((w, book))
                else:
                    already.append(book)

    summary = {"per_worker": {w: summarise(c, d, args.datalake, busy.get(w))
                              for w, (c, d) in sorted(workers.items())},
               "all_logs_including_idle_gaps": summarise(claims, done, args.datalake, sum(busy.values())),
               "books_already_ready": len(already)}
    text = json.dumps(summary, indent=2)
    print(text)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    if not done:
        print("No DOWNLOADED books: was the datalake empty (run ID with scenario 'ingest')?")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3

import argparse
import json
import re
from pathlib import Path


BUILD_RE = re.compile(
    r"event=index-build-finished "
    r"version=(\d+) "
    r"requested=(\d+) "
    r"books=(\d+) "
    r"rebuild=(true|false) "
    r"buildMs=([\d.]+) "
    r"lockWaitMs=([\d.]+) "
    r"booksPerSecond=([\d.]+)"
)


def read_events(paths):
    events = []

    for log_path in paths:
        path = Path(log_path)

        if not path.exists():
            continue

        with path.open(
            "r",
            encoding="utf-8",
            errors="replace"
        ) as f:

            for line in f:
                match = BUILD_RE.search(line)

                if not match:
                    continue

                events.append({
                    "version": int(match.group(1)),
                    "requested": int(match.group(2)),
                    "books": int(match.group(3)),
                    "rebuild":
                        match.group(4) == "true",
                    "build_ms":
                        float(match.group(5)),
                    "lock_wait_ms":
                        float(match.group(6)),
                    "books_per_second":
                        float(match.group(7)),
                })

    return events


def build_summary(events):

    if not events:
        return {
            "builds": 0,
            "rebuild_builds": 0,
            "indexing_books_per_second_excluding_rebuilds": None,
            "books_built": 0,
            "total_build_ms": 0,
            "total_lock_wait_ms": 0,
            "indexing_books_per_second": None,
            "mean_build_books_per_second": None,
        }

    total_books = sum(
        event["books"]
        for event in events
    )

    total_build_ms = sum(
        event["build_ms"]
        for event in events
    )

    total_lock_wait_ms = sum(
        event["lock_wait_ms"]
        for event in events
    )

    overall_rate = (
        total_books / (total_build_ms / 1000.0)
        if total_build_ms > 0
        else 0
    )

    mean_rate = (
        sum(
            event["books_per_second"]
            for event in events
        )
        / len(events)
    )

    normal = [
        event
        for event in events
        if not event["rebuild"]
    ]

    normal_books = sum(event["books"] for event in normal)
    normal_ms = sum(event["build_ms"] for event in normal)

    # A full rebuild of design B after a Hazelcast restart rebuilds every book;
    # it is reported apart so it does not change the normal indexing rate.
    normal_rate = (
        round(normal_books / (normal_ms / 1000.0), 3)
        if normal_ms > 0
        else None
    )

    return {
        "rebuild_builds": len(events) - len(normal),
        "indexing_books_per_second_excluding_rebuilds":
            normal_rate,
        "builds": len(events),
        "books_built": total_books,
        "total_build_ms":
            round(total_build_ms, 3),
        "total_lock_wait_ms":
            round(total_lock_wait_ms, 3),
        "indexing_books_per_second":
            round(overall_rate, 3),
        "mean_build_books_per_second":
            round(mean_rate, 3),
    }


def main():

    parser = argparse.ArgumentParser(
        description=(
            "Measure SkimSearch indexing throughput "
            "from index-build-finished events"
        )
    )

    parser.add_argument(
        "--index-log",
        action="append",
        required=True,
        help=(
            "Indexer stdout log. "
            "May be specified multiple times."
        )
    )

    parser.add_argument(
        "--out",
        required=True,
        help="Output JSON file"
    )

    args = parser.parse_args()

    events = read_events(
        args.index_log
    )

    summary = build_summary(events)

    output = Path(args.out)

    output.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    output.write_text(
        json.dumps(
            {
                **summary,
                "events": events,
            },
            indent=2
        ),
        encoding="utf-8"
    )

    print(
        json.dumps(
            summary,
            indent=2
        )
    )


if __name__ == "__main__":
    main()
#!/usr/bin/env python3

import argparse
import csv
import json
import re
from datetime import datetime
from pathlib import Path


PUBLISHED_RE = re.compile(
    r"ts=(\S+).*event=index-version-published version=(\d+)"
)


def iso_to_ms(value):
    value = value.replace("Z", "+00:00")
    return int(datetime.fromisoformat(value).timestamp() * 1000)


def read_published_versions(log_paths):
    published = {}

    for log_path in log_paths:
        path = Path(log_path)

        if not path.exists():
            continue

        with path.open("r", encoding="utf-8", errors="replace") as f:
            for line in f:
                match = PUBLISHED_RE.search(line)

                if not match:
                    continue

                ts_ms = iso_to_ms(match.group(1))
                version = int(match.group(2))

                # If the same publication is present in more than one log,
                # keep the earliest timestamp.
                if version not in published:
                    published[version] = ts_ms
                else:
                    published[version] = min(
                        published[version],
                        ts_ms
                    )

    return published


def read_requests(csv_path):
    requests = []

    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)

        for row in reader:
            version_raw = row.get("index_version", "").strip()

            try:
                version = int(version_raw)
            except ValueError:
                continue

            try:
                ts_ms = int(row["ts_ms"])
            except (ValueError, KeyError):
                continue

            try:
                status = int(row.get("status", "0"))
            except ValueError:
                status = 0

            if status < 200 or status >= 300:
                continue

            requests.append({
                "ts_ms": ts_ms,
                "version": version,
                "backend": row.get("backend", ""),
                "request_id": row.get("request_id", ""),
            })

    requests.sort(key=lambda r: r["ts_ms"])

    return requests


def measure(published, requests):
    rows = []

    for version in sorted(published):
        published_ms = published[version]

        first_visible = None

        for request in requests:
            if (
                request["ts_ms"] >= published_ms
                and request["version"] >= version
            ):
                first_visible = request
                break

        if first_visible is None:
            rows.append({
                "version": version,
                "published_ms": published_ms,
                "first_visible_ms": "",
                "freshness_ms": "",
                "backend": "",
                "request_id": "",
                "observed": False,
            })
            continue

        rows.append({
            "version": version,
            "published_ms": published_ms,
            "first_visible_ms": first_visible["ts_ms"],
            "freshness_ms":
                first_visible["ts_ms"] - published_ms,
            "backend": first_visible["backend"],
            "request_id": first_visible["request_id"],
            "observed": True,
        })

    return rows


def write_csv(path, rows):
    fields = [
        "version",
        "published_ms",
        "first_visible_ms",
        "freshness_ms",
        "backend",
        "request_id",
        "observed",
    ]

    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=fields
        )

        writer.writeheader()
        writer.writerows(rows)


def build_summary(rows):
    values = [
        int(row["freshness_ms"])
        for row in rows
        if row["observed"]
    ]

    if not values:
        return {
            "versions_published": len(rows),
            "versions_observed": 0,
            "mean_freshness_ms": None,
            "min_freshness_ms": None,
            "max_freshness_ms": None,
        }

    return {
        "versions_published": len(rows),
        "versions_observed": len(values),
        "mean_freshness_ms":
            round(sum(values) / len(values), 3),
        "min_freshness_ms": min(values),
        "max_freshness_ms": max(values),
    }


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Measure SkimSearch index freshness using "
            "index publication logs and X-Index-Version responses"
        )
    )

    parser.add_argument(
        "--requests",
        required=True,
        help="requests.csv produced by the load generator"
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
        help="Output directory"
    )

    args = parser.parse_args()

    published = read_published_versions(
        args.index_log
    )

    requests = read_requests(
        args.requests
    )

    rows = measure(
        published,
        requests
    )

    output_dir = Path(args.out)
    output_dir.mkdir(
        parents=True,
        exist_ok=True
    )

    csv_path = output_dir / "freshness.csv"
    summary_path = output_dir / "freshness-summary.json"

    write_csv(
        csv_path,
        rows
    )

    summary = build_summary(rows)

    with summary_path.open(
        "w",
        encoding="utf-8"
    ) as f:
        json.dump(
            summary,
            f,
            indent=2
        )

    print(json.dumps(summary, indent=2))
    print(f"Freshness CSV: {csv_path}")
    print(f"Summary: {summary_path}")


if __name__ == "__main__":
    main()
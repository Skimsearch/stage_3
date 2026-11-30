#!/usr/bin/env python3

import argparse
import csv
import json
import re
from datetime import datetime
from pathlib import Path


CANDIDATE_RE = re.compile(
    r"ts=(\S+).*event=index-candidate-announced version=(\d+)"
)

PUBLISHED_RE = re.compile(
    r"ts=(\S+).*event=index-version-published version=(\d+)"
)


def iso_to_ms(value):
    value = value.replace("Z", "+00:00")
    return int(datetime.fromisoformat(value).timestamp() * 1000)


def read_version_events(log_paths):
    candidates = {}
    published = {}

    for log_path in log_paths:
        path = Path(log_path)

        if not path.exists():
            continue

        with path.open(
            "r",
            encoding="utf-8",
            errors="replace"
        ) as f:

            for line in f:

                candidate_match = CANDIDATE_RE.search(line)

                if candidate_match:
                    ts_ms = iso_to_ms(candidate_match.group(1))
                    version = int(candidate_match.group(2))

                    candidates[version] = min(
                        candidates.get(version, ts_ms),
                        ts_ms
                    )

                published_match = PUBLISHED_RE.search(line)

                if published_match:
                    ts_ms = iso_to_ms(published_match.group(1))
                    version = int(published_match.group(2))

                    published[version] = min(
                        published.get(version, ts_ms),
                        ts_ms
                    )

    return candidates, published


def read_requests(csv_path, clock_offset_ms):
    requests = []

    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)

        for row in reader:
            version_raw = row.get(
                "index_version",
                ""
            ).strip()

            try:
                version = int(version_raw)
            except ValueError:
                continue

            try:
                request_ts_ms = int(row["ts_ms"])
            except (ValueError, KeyError):
                continue

            try:
                status = int(row.get("status", "0"))
            except ValueError:
                status = 0

            if status < 200 or status >= 300:
                continue

            # clock_offset_ms is defined as:
            # request-generator clock - indexer clock.
            #
            # Subtracting it places request timestamps on the
            # indexer's clock.
            corrected_ts_ms = (
                request_ts_ms - clock_offset_ms
            )

            requests.append({
                "ts_ms": corrected_ts_ms,
                "version": version,
                "backend": row.get("backend", ""),
                "request_id": row.get("request_id", ""),
            })

    requests.sort(
        key=lambda r: r["ts_ms"]
    )

    return requests


def first_visible_request(version, start_ms, requests):

    if start_ms is None:
        return None

    for request in requests:
        if (
            request["ts_ms"] >= start_ms
            and request["version"] >= version
        ):
            return request

    return None


def measure(candidates, published, requests):
    versions = sorted(
        set(candidates) | set(published)
    )

    rows = []

    for version in versions:

        candidate_ms = candidates.get(version)
        published_ms = published.get(version)

        start_ms = (
            candidate_ms
            if candidate_ms is not None
            else published_ms
        )

        first_visible = first_visible_request(
            version,
            start_ms,
            requests
        )

        if first_visible is None:
            rows.append({
                "version": version,
                "candidate_announced_ms":
                    candidate_ms if candidate_ms is not None else "",
                "published_ms":
                    published_ms if published_ms is not None else "",
                "first_visible_ms": "",
                "announced_to_visible_ms": "",
                "published_to_visible_ms": "",
                "backend": "",
                "request_id": "",
                "observed": False,
            })

            continue

        visible_ms = first_visible["ts_ms"]

        announced_to_visible = (
            visible_ms - candidate_ms
            if candidate_ms is not None
            else ""
        )

        published_to_visible = (
            visible_ms - published_ms
            if published_ms is not None
            else ""
        )

        rows.append({
            "version": version,
            "candidate_announced_ms":
                candidate_ms if candidate_ms is not None else "",
            "published_ms":
                published_ms if published_ms is not None else "",
            "first_visible_ms": visible_ms,
            "announced_to_visible_ms":
                announced_to_visible,
            "published_to_visible_ms":
                published_to_visible,
            "backend": first_visible["backend"],
            "request_id": first_visible["request_id"],
            "observed": True,
        })

    return rows


def write_csv(path, rows):
    fields = [
        "version",
        "candidate_announced_ms",
        "published_ms",
        "first_visible_ms",
        "announced_to_visible_ms",
        "published_to_visible_ms",
        "backend",
        "request_id",
        "observed",
    ]

    with open(
        path,
        "w",
        encoding="utf-8",
        newline=""
    ) as f:

        writer = csv.DictWriter(
            f,
            fieldnames=fields
        )

        writer.writeheader()
        writer.writerows(rows)


def metric_values(rows, field):
    return [
        int(row[field])
        for row in rows
        if (
            row["observed"]
            and row[field] != ""
        )
    ]


def metric_summary(values, prefix):
    if not values:
        return {
            f"mean_{prefix}_ms": None,
            f"min_{prefix}_ms": None,
            f"max_{prefix}_ms": None,
        }

    return {
        f"mean_{prefix}_ms":
            round(sum(values) / len(values), 3),
        f"min_{prefix}_ms": min(values),
        f"max_{prefix}_ms": max(values),
    }


def build_summary(rows, clock_offset_ms):

    announced = metric_values(
        rows,
        "announced_to_visible_ms"
    )

    published = metric_values(
        rows,
        "published_to_visible_ms"
    )

    summary = {
        "versions_seen": len(rows),
        "versions_observed": sum(
            1 for row in rows
            if row["observed"]
        ),
        "clock_offset_ms":
            clock_offset_ms,
    }

    summary.update(
        metric_summary(
            announced,
            "announced_to_visible"
        )
    )

    summary.update(
        metric_summary(
            published,
            "published_to_visible"
        )
    )

    return summary


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Measure SkimSearch freshness from candidate "
            "announcement and publication to actual "
            "X-Index-Version visibility"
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

    parser.add_argument(
        "--clock-offset-ms",
        type=int,
        default=0,
        help=(
            "request-generator clock minus indexer clock, "
            "in milliseconds. Use 0 when both run on the "
            "same machine."
        )
    )

    args = parser.parse_args()

    candidates, published = read_version_events(
        args.index_log
    )

    requests = read_requests(
        args.requests,
        args.clock_offset_ms
    )

    rows = measure(
        candidates,
        published,
        requests
    )

    output_dir = Path(args.out)

    output_dir.mkdir(
        parents=True,
        exist_ok=True
    )

    csv_path = (
        output_dir / "freshness.csv"
    )

    summary_path = (
        output_dir / "freshness-summary.json"
    )

    write_csv(
        csv_path,
        rows
    )

    summary = build_summary(
        rows,
        args.clock_offset_ms
    )

    with summary_path.open(
        "w",
        encoding="utf-8"
    ) as f:

        json.dump(
            summary,
            f,
            indent=2
        )

    print(
        json.dumps(
            summary,
            indent=2
        )
    )

    print(f"Freshness CSV: {csv_path}")
    print(f"Summary: {summary_path}")


if __name__ == "__main__":
    main()
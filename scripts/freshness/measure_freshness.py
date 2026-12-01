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
                    ts_ms = iso_to_ms(
                        candidate_match.group(1)
                    )

                    version = int(
                        candidate_match.group(2)
                    )

                    candidates[version] = min(
                        candidates.get(version, ts_ms),
                        ts_ms
                    )

                published_match = PUBLISHED_RE.search(line)

                if published_match:
                    ts_ms = iso_to_ms(
                        published_match.group(1)
                    )

                    version = int(
                        published_match.group(2)
                    )

                    published[version] = min(
                        published.get(version, ts_ms),
                        ts_ms
                    )

    return candidates, published


def read_requests(csv_path, clock_offset_ms):
    requests = []

    with open(
        csv_path,
        "r",
        encoding="utf-8"
    ) as f:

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
                request_ts_ms = int(
                    row["ts_ms"]
                )
            except (ValueError, KeyError):
                continue

            try:
                status = int(
                    row.get("status", "0")
                )
            except ValueError:
                status = 0

            if status < 200 or status >= 300:
                continue

            # clock_offset_ms =
            # request-generator clock - indexer clock
            #
            # Subtracting the offset places request
            # timestamps on the indexer's clock.
            corrected_ts_ms = (
                request_ts_ms - clock_offset_ms
            )

            requests.append({
                "ts_ms": corrected_ts_ms,
                "version": version,
                "backend":
                    row.get("backend", ""),
                "request_id":
                    row.get("request_id", ""),
            })

    requests.sort(
        key=lambda request: request["ts_ms"]
    )

    return requests


def first_visible_request(
    version,
    start_ms,
    requests
):
    if start_ms is None:
        return None

    for request in requests:
        if (
            request["ts_ms"] >= start_ms
            and request["version"] >= version
        ):
            return request

    return None


def convergence_for_version(
    version,
    start_ms,
    requests
):
    """
    Return:

    - last observed stale response after start_ms
    - first fresh response observed after that stale response

    If no stale response is observed after start_ms,
    the first fresh response is treated as convergence.

    This is workload-observed convergence, not proof that
    every replica changed version at exactly that instant.
    """

    if start_ms is None:
        return None, None

    relevant = [
        request
        for request in requests
        if request["ts_ms"] >= start_ms
    ]

    if not relevant:
        return None, None

    stale = [
        request
        for request in relevant
        if request["version"] < version
    ]

    if not stale:
        first_fresh = next(
            (
                request
                for request in relevant
                if request["version"] >= version
            ),
            None
        )

        return None, first_fresh

    last_stale = stale[-1]

    converged = next(
        (
            request
            for request in relevant
            if (
                request["ts_ms"]
                > last_stale["ts_ms"]
                and request["version"] >= version
            )
        ),
        None
    )

    return last_stale, converged

def measure(candidates, published, requests):
    versions = sorted(
        set(candidates) | set(published)
    )

    rows = []

    # We cannot measure freshness for an event that happened
    # before the request observation window started.
    #
    # Otherwise the delay between the event and the first request
    # would incorrectly be counted as freshness.
    observation_start_ms = (
        requests[0]["ts_ms"]
        if requests
        else None
    )

    for version in versions:
        candidate_ms = candidates.get(version)
        published_ms = published.get(version)

        candidate_observable = (
            candidate_ms is not None
            and observation_start_ms is not None
            and candidate_ms >= observation_start_ms
        )

        published_observable = (
            published_ms is not None
            and observation_start_ms is not None
            and published_ms >= observation_start_ms
        )

        first_after_announced = None

        if candidate_observable:
            first_after_announced = (
                first_visible_request(
                    version,
                    candidate_ms,
                    requests
                )
            )

        first_after_published = None

        if published_observable:
            first_after_published = (
                first_visible_request(
                    version,
                    published_ms,
                    requests
                )
            )

        last_stale_after_announced = None
        converged_after_announced = None

        if candidate_observable:
            (
                last_stale_after_announced,
                converged_after_announced
            ) = convergence_for_version(
                version,
                candidate_ms,
                requests
            )

        last_stale_after_published = None
        converged_after_published = None

        if published_observable:
            (
                last_stale_after_published,
                converged_after_published
            ) = convergence_for_version(
                version,
                published_ms,
                requests
            )

        announced_to_visible = ""

        if (
            candidate_observable
            and first_after_announced is not None
        ):
            announced_to_visible = (
                first_after_announced["ts_ms"]
                - candidate_ms
            )

        published_to_visible = ""

        if (
            published_observable
            and first_after_published is not None
        ):
            published_to_visible = (
                first_after_published["ts_ms"]
                - published_ms
            )

        announced_to_converged = ""

        if (
            candidate_observable
            and converged_after_announced is not None
        ):
            announced_to_converged = (
                converged_after_announced["ts_ms"]
                - candidate_ms
            )

        published_to_converged = ""

        if (
            published_observable
            and converged_after_published is not None
        ):
            published_to_converged = (
                converged_after_published["ts_ms"]
                - published_ms
            )

        observed = (
            first_after_announced is not None
            or first_after_published is not None
        )

        backend = ""
        request_id = ""

        if first_after_announced is not None:
            backend = first_after_announced["backend"]
            request_id = (
                first_after_announced["request_id"]
            )

        elif first_after_published is not None:
            backend = first_after_published["backend"]
            request_id = (
                first_after_published["request_id"]
            )

        rows.append({
            "version": version,

            "candidate_announced_ms":
                candidate_ms
                if candidate_ms is not None
                else "",

            "published_ms":
                published_ms
                if published_ms is not None
                else "",

            "candidate_observable":
                candidate_observable,

            "published_observable":
                published_observable,

            "first_visible_after_announced_ms":
                first_after_announced["ts_ms"]
                if first_after_announced is not None
                else "",

            "first_visible_after_published_ms":
                first_after_published["ts_ms"]
                if first_after_published is not None
                else "",

            "last_stale_after_announced_ms":
                last_stale_after_announced["ts_ms"]
                if last_stale_after_announced is not None
                else "",

            "converged_after_announced_ms":
                converged_after_announced["ts_ms"]
                if converged_after_announced is not None
                else "",

            "last_stale_after_published_ms":
                last_stale_after_published["ts_ms"]
                if last_stale_after_published is not None
                else "",

            "converged_after_published_ms":
                converged_after_published["ts_ms"]
                if converged_after_published is not None
                else "",

            "announced_to_visible_ms":
                announced_to_visible,

            "published_to_visible_ms":
                published_to_visible,

            "announced_to_converged_ms":
                announced_to_converged,

            "published_to_converged_ms":
                published_to_converged,

            "backend": backend,
            "request_id": request_id,
            "observed": observed,
        })

    return rows


def write_csv(path, rows):
    fields = [
        "version",
        "candidate_announced_ms",
        "published_ms",
        "candidate_observable",
        "published_observable",
        "first_visible_after_announced_ms",
        "first_visible_after_published_ms",
        "last_stale_after_announced_ms",
        "converged_after_announced_ms",
        "last_stale_after_published_ms",
        "converged_after_published_ms",
        "announced_to_visible_ms",
        "published_to_visible_ms",
        "announced_to_converged_ms",
        "published_to_converged_ms",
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
            round(
                sum(values) / len(values),
                3
            ),

        f"min_{prefix}_ms":
            min(values),

        f"max_{prefix}_ms":
            max(values),
    }


def build_summary(rows, clock_offset_ms):
    announced_visible = metric_values(
        rows,
        "announced_to_visible_ms"
    )

    published_visible = metric_values(
        rows,
        "published_to_visible_ms"
    )

    announced_converged = metric_values(
        rows,
        "announced_to_converged_ms"
    )

    published_converged = metric_values(
        rows,
        "published_to_converged_ms"
    )

    summary = {
        "versions_seen": len(rows),

        "versions_observed": sum(
            1
            for row in rows
            if row["observed"]
        ),

        "clock_offset_ms":
            clock_offset_ms,
    }

    summary.update(
        metric_summary(
            announced_visible,
            "announced_to_visible"
        )
    )

    summary.update(
        metric_summary(
            published_visible,
            "published_to_visible"
        )
    )

    summary.update(
        metric_summary(
            announced_converged,
            "announced_to_converged"
        )
    )

    summary.update(
        metric_summary(
            published_converged,
            "published_to_converged"
        )
    )

    return summary


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Measure SkimSearch freshness and observed "
            "replica convergence from candidate "
            "announcement/publication to actual "
            "X-Index-Version responses"
        )
    )

    parser.add_argument(
        "--requests",
        required=True,
        help=(
            "requests.csv produced by "
            "the load generator"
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
        help="Output directory"
    )

    parser.add_argument(
        "--clock-offset-ms",
        type=int,
        default=0,
        help=(
            "request-generator clock minus "
            "indexer clock, in milliseconds. "
            "Use 0 when both run on the "
            "same machine."
        )
    )

    args = parser.parse_args()

    candidates, published = (
        read_version_events(
            args.index_log
        )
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
        output_dir
        / "freshness-summary.json"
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

    print(
        f"Freshness CSV: {csv_path}"
    )

    print(
        f"Summary: {summary_path}"
    )


if __name__ == "__main__":
    main()
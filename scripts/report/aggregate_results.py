#!/usr/bin/env python3

import argparse
import csv
import json
import re
from pathlib import Path


RUN_RE = re.compile(
    r"^(?P<design>[AB])-"
    r"(?P<scenario>baseline|fault1|fault2|fault3|freshness)-"
    r"n(?P<nodes>\d+)-"
    r"r(?P<repetition>\d+)$"
)


def read_json(path):
    if not path.exists():
        return {}

    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def discover_runs(root):
    rows = []

    if not root.exists():
        return rows

    for run_dir in sorted(root.iterdir()):
        if not run_dir.is_dir():
            continue

        match = RUN_RE.match(run_dir.name)

        if not match:
            print(
                f"WARNING: skipping results directory with "
                f"invalid run ID: {run_dir.name}"
            )
            continue

        load = read_json(
            run_dir / "summary.json"
        )

        freshness = read_json(
            run_dir / "freshness-summary.json"
        )

        indexing = read_json(
            run_dir / "indexing-summary.json"
        )

        integrity = read_json(
            run_dir / "integrity-after.json"
        )

        reconciliation = read_json(
            run_dir / "reconciliation.json"
        )

        row = {
            "run_id": run_dir.name,
            "design": match.group("design"),
            "scenario": match.group("scenario"),
            "nodes": int(match.group("nodes")),
            "repetition": int(match.group("repetition")),

            "correct_qps":
                load.get("correct_queries_per_second"),

            "requests_per_second":
                load.get("requests_per_second"),

            "mean_latency_ms":
                load.get("mean_latency_ms"),

            "p95_latency_ms":
                load.get("p95_latency_ms"),

            "max_latency_ms":
                load.get("max_latency_ms"),

            "errors":
                load.get("errors"),

            "timeouts":
                load.get("timeouts"),

            "mean_announced_to_visible_ms":
                freshness.get(
                    "mean_announced_to_visible_ms"
                ),

            "max_announced_to_visible_ms":
                freshness.get(
                    "max_announced_to_visible_ms"
                ),

            "mean_published_to_visible_ms":
                freshness.get(
                    "mean_published_to_visible_ms"
                ),

            "max_published_to_visible_ms":
                freshness.get(
                    "max_published_to_visible_ms"
                ),

            "mean_announced_to_converged_ms":
                freshness.get(
                    "mean_announced_to_converged_ms"
                ),

            "max_announced_to_converged_ms":
                freshness.get(
                    "max_announced_to_converged_ms"
                ),

            "mean_published_to_converged_ms":
                freshness.get(
                    "mean_published_to_converged_ms"
                ),

            "clock_offset_ms":
                freshness.get("clock_offset_ms"),

            "indexing_books_per_second":
                indexing.get(
                    "indexing_books_per_second"
                ),

            "indexing_books_per_second_no_rebuild":
                indexing.get(
                    "indexing_books_per_second_excluding_rebuilds"
                ),

            "indexing_rebuild_builds":
                indexing.get("rebuild_builds"),

            "indexing_books_built":
                indexing.get("books_built"),

            "indexing_build_ms":
                indexing.get("total_build_ms"),

            "indexing_lock_wait_ms":
                indexing.get("total_lock_wait_ms"),

            "datalake_integrity_ok":
                integrity.get("integrity_ok"),

            "ab_equivalent":
                reconciliation.get("equivalent"),
        }

        rows.append(row)

    return rows


def write_csv_file(path, rows):
    if not rows:
        return

    with path.open(
        "w",
        encoding="utf-8",
        newline=""
    ) as f:

        writer = csv.DictWriter(
            f,
            fieldnames=list(rows[0].keys())
        )

        writer.writeheader()
        writer.writerows(rows)


def fmt(value):
    if value is None:
        return "-"

    if isinstance(value, float):
        return f"{value:.3f}"

    return str(value)


def write_markdown(path, rows):
    columns = [
        "run_id",
        "design",
        "scenario",
        "nodes",
        "correct_qps",
        "p95_latency_ms",
        "errors",
        "timeouts",
        "indexing_books_per_second",
        "mean_announced_to_visible_ms",
        "mean_published_to_visible_ms",
        "mean_announced_to_converged_ms",
        "datalake_integrity_ok",
        "ab_equivalent",
    ]

    with path.open(
        "w",
        encoding="utf-8"
    ) as f:

        f.write(
            "| " + " | ".join(columns) + " |\n"
        )

        f.write(
            "| " + " | ".join(
                ["---"] * len(columns)
            ) + " |\n"
        )

        for row in rows:
            f.write(
                "| "
                + " | ".join(
                    fmt(row.get(column))
                    for column in columns
                )
                + " |\n"
            )


def svg_bar_chart(rows, field, title, output):
    values = [
        (
            row["run_id"],
            float(row[field])
        )
        for row in rows
        if row.get(field) is not None
    ]

    if not values:
        return

    width = max(
        800,
        100 + len(values) * 90
    )

    height = 500

    left = 70
    right = 30
    top = 60
    bottom = 150

    chart_width = width - left - right
    chart_height = height - top - bottom

    maximum = max(
        value
        for _, value in values
    )

    if maximum <= 0:
        maximum = 1

    bar_width = (
        chart_width / len(values) * 0.65
    )

    spacing = (
        chart_width / len(values)
    )

    parts = [
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" '
            f'width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}">'
        ),

        (
            '<rect width="100%" '
            'height="100%" fill="white"/>'
        ),

        (
            f'<text x="{width / 2}" y="30" '
            f'text-anchor="middle" '
            f'font-family="sans-serif" '
            f'font-size="20">'
            f'{title}</text>'
        ),

        (
            f'<line x1="{left}" y1="{top}" '
            f'x2="{left}" '
            f'y2="{top + chart_height}" '
            f'stroke="black"/>'
        ),

        (
            f'<line x1="{left}" '
            f'y1="{top + chart_height}" '
            f'x2="{left + chart_width}" '
            f'y2="{top + chart_height}" '
            f'stroke="black"/>'
        ),
    ]

    for i, (label, value) in enumerate(values):

        x = (
            left
            + i * spacing
            + (spacing - bar_width) / 2
        )

        bar_height = (
            value / maximum
            * chart_height
        )

        y = (
            top
            + chart_height
            - bar_height
        )

        parts.append(
            f'<rect x="{x:.2f}" '
            f'y="{y:.2f}" '
            f'width="{bar_width:.2f}" '
            f'height="{bar_height:.2f}" '
            f'fill="steelblue"/>'
        )

        parts.append(
            f'<text '
            f'x="{x + bar_width / 2:.2f}" '
            f'y="{y - 5:.2f}" '
            f'text-anchor="middle" '
            f'font-family="sans-serif" '
            f'font-size="11">'
            f'{value:.2f}</text>'
        )

        tx = x + bar_width / 2
        ty = top + chart_height + 15

        parts.append(
            f'<text x="{tx:.2f}" '
            f'y="{ty:.2f}" '
            f'transform="rotate(55 '
            f'{tx:.2f} {ty:.2f})" '
            f'text-anchor="start" '
            f'font-family="sans-serif" '
            f'font-size="10">'
            f'{label}</text>'
        )

    parts.append("</svg>")

    output.write_text(
        "\n".join(parts),
        encoding="utf-8"
    )


def main():

    parser = argparse.ArgumentParser(
        description=(
            "Aggregate SkimSearch experiment results"
        )
    )

    parser.add_argument(
        "--results",
        default="results",
        help="Results root directory"
    )

    parser.add_argument(
        "--out",
        default="results/campaign",
        help="Campaign report output directory"
    )

    args = parser.parse_args()

    root = Path(args.results)

    rows = discover_runs(root)

    if not rows:
        raise SystemExit(
            "No experiment runs found. "
            "Expected run IDs such as "
            "A-baseline-n2-r01."
        )

    out = Path(args.out)

    out.mkdir(
        parents=True,
        exist_ok=True
    )

    write_csv_file(
        out / "campaign-summary.csv",
        rows
    )

    write_markdown(
        out / "campaign-summary.md",
        rows
    )

    svg_bar_chart(
        rows,
        "correct_qps",
        "Correct queries per second",
        out / "correct-qps.svg"
    )

    svg_bar_chart(
        rows,
        "p95_latency_ms",
        "Search p95 latency (ms)",
        out / "p95-latency.svg"
    )

    svg_bar_chart(
        rows,
        "mean_announced_to_visible_ms",
        "Candidate announced to visible (ms)",
        out / "announced-freshness.svg"
    )

    svg_bar_chart(
        rows,
        "mean_published_to_visible_ms",
        "Published to visible (ms)",
        out / "published-freshness.svg"
    )

    svg_bar_chart(
        rows,
        "mean_announced_to_converged_ms",
        "Candidate announced to converged (ms)",
        out / "announced-converged.svg"
    )

    svg_bar_chart(
        rows,
        "indexing_books_per_second",
        "Indexing throughput (books/s)",
        out / "indexing-rate.svg"
    )

    print(
        f"Runs aggregated: {len(rows)}"
    )

    print(
        f"Output directory: {out}"
    )


if __name__ == "__main__":
    main()
#!/usr/bin/env python3

import argparse
import json
import urllib.parse
import urllib.request
from pathlib import Path


def load_queries(path):
    queries = []

    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()

            if not line or line.startswith("#"):
                continue

            queries.append(line)

    if not queries:
        raise ValueError("Query file contains no usable queries")

    return queries


def fetch_result(base_url, query, limit, timeout):
    params = urllib.parse.urlencode({
        "q": query,
        "limit": limit,
    })

    url = f"{base_url.rstrip('/')}/search?{params}"

    request = urllib.request.Request(
        url,
        method="GET",
        headers={
            "Accept": "application/json",
        },
    )

    with urllib.request.urlopen(
        request,
        timeout=timeout
    ) as response:

        body = response.read().decode("utf-8")
        payload = json.loads(body)

        backend = response.headers.get(
            "X-Backend-Id", ""
        )

        version = response.headers.get(
            "X-Index-Version", ""
        )

    results = payload.get("results", [])

    ordered_ids = []

    for item in results:
        if "bookId" in item:
            ordered_ids.append(int(item["bookId"]))
        elif "book_id" in item:
            ordered_ids.append(int(item["book_id"]))
        else:
            raise ValueError(
                f"Result without bookId for query {query!r}"
            )

    return {
        "total": int(
            payload.get("total", len(ordered_ids))
        ),
        "top": ordered_ids,
        "backend": backend,
        "index_version": version,
    }


def compare_query(query, a, b):
    same_total = a["total"] == b["total"]
    same_order = a["top"] == b["top"]

    return {
        "query": query,
        "same_total": same_total,
        "same_order": same_order,
        "equivalent": same_total and same_order,
        "design_a": a,
        "design_b": b,
    }


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Reconcile logical Search integrity "
            "between SkimSearch designs A and B"
        )
    )

    parser.add_argument(
        "--design-a",
        required=True,
        help="Design A gateway/Search base URL"
    )

    parser.add_argument(
        "--design-b",
        required=True,
        help="Design B gateway/Search base URL"
    )

    parser.add_argument(
        "--queries",
        required=True,
        help="Query workload file"
    )

    parser.add_argument(
        "--out",
        required=True,
        help="Output JSON report"
    )

    parser.add_argument(
        "--limit",
        type=int,
        default=100
    )

    parser.add_argument(
        "--timeout",
        type=float,
        default=2.0
    )

    args = parser.parse_args()

    queries = load_queries(args.queries)

    comparisons = []

    for query in queries:
        print(f"Checking: {query}")

        result_a = fetch_result(
            args.design_a,
            query,
            args.limit,
            args.timeout
        )

        result_b = fetch_result(
            args.design_b,
            query,
            args.limit,
            args.timeout
        )

        comparisons.append(
            compare_query(
                query,
                result_a,
                result_b
            )
        )

    equivalent = all(
        item["equivalent"]
        for item in comparisons
    )

    report = {
        "queries_checked": len(comparisons),
        "equivalent": equivalent,
        "comparisons": comparisons,
    }

    output = Path(args.out)

    output.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    output.write_text(
        json.dumps(
            report,
            indent=2
        ),
        encoding="utf-8"
    )

    print()
    print(
        f"Equivalent: {equivalent}"
    )
    print(
        f"Report written to: {output}"
    )

    if not equivalent:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
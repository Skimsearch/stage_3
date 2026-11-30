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


def request_query(base_url, query, limit, timeout):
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

        if response.status != 200:
            raise RuntimeError(
                f"Search returned HTTP {response.status} "
                f"for query {query!r}"
            )

        payload = json.loads(
            response.read().decode("utf-8")
        )

    results = payload.get("results", [])
    total = int(payload.get("total", len(results)))

    ordered_ids = []

    for result in results:
        if "bookId" in result:
            ordered_ids.append(
                int(result["bookId"])
            )
        elif "book_id" in result:
            ordered_ids.append(
                int(result["book_id"])
            )
        else:
            raise ValueError(
                f"Search result has no bookId for query {query!r}"
            )

    return {
        "total": total,
        "top": ordered_ids,
    }


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Generate logical expected Search results "
            "from a reference SkimSearch deployment"
        )
    )

    parser.add_argument(
        "--url",
        required=True,
        help="Reference Search or gateway base URL"
    )

    parser.add_argument(
        "--queries",
        required=True,
        help="Query workload file"
    )

    parser.add_argument(
        "--out",
        required=True,
        help="Output JSON file"
    )

    parser.add_argument(
        "--limit",
        type=int,
        default=100,
        help="Maximum number of ordered book IDs to store"
    )

    parser.add_argument(
        "--timeout",
        type=float,
        default=2.0
    )

    args = parser.parse_args()

    if args.limit < 1 or args.limit > 100:
        raise ValueError(
            "limit must be between 1 and 100"
        )

    queries = load_queries(args.queries)

    expected = {}

    for query in queries:
        print(f"Querying: {query}")

        expected[query] = request_query(
            args.url,
            query,
            args.limit,
            args.timeout
        )

    output = Path(args.out)

    output.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    output.write_text(
        json.dumps(
            expected,
            indent=2,
            sort_keys=True
        ),
        encoding="utf-8"
    )

    print()
    print(f"Expected results written to: {output}")


if __name__ == "__main__":
    main()
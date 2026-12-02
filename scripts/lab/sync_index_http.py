"""
Lab workaround for design A when no Windows share can be created (no admin rights).

On the indexer machine (PC1), serve the shared index folder over HTTP:
    python -m http.server 8000 --directory data/shared-index-A

On every Search machine, keep a local copy of that folder up to date and use the local folder as
-SharedIndexDir of the worker:
    python sync_index_http.py --url http://10.22.146.115:8000 --dir data/shared-index-A-copy

For each new version it downloads index-v<N>.db first and the manifest last, each through a
temporary file and a rename, so the worker never sees a manifest whose file is not complete
(the same guarantee as the shared folder). Old versions are not deleted here.
"""
import argparse
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

MANIFEST = re.compile(r'href="(index-v(\d+)\.manifest\.json)"')


def fetch(url, timeout=30):
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return response.read()


def download(url, target: Path):
    tmp = target.with_name(target.name + ".part")
    tmp.write_bytes(fetch(url, timeout=120))
    os.replace(tmp, target)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True, help="http://<indexer-ip>:8000")
    parser.add_argument("--dir", required=True, help="local folder used as -SharedIndexDir")
    parser.add_argument("--interval", type=float, default=0.5, help="seconds between polls")
    args = parser.parse_args()

    base = args.url.rstrip("/")
    local = Path(args.dir)
    local.mkdir(parents=True, exist_ok=True)
    print(f"syncing {base} -> {local.resolve()} every {args.interval}s (Ctrl+C to stop)", flush=True)

    while True:
        try:
            listing = fetch(base + "/", timeout=5).decode("utf-8", "replace")
            for name, version in sorted(MANIFEST.findall(listing), key=lambda m: int(m[1])):
                if (local / name).exists():
                    continue
                db = f"index-v{version}.db"
                started = time.time()
                download(f"{base}/{db}", local / db)          # file first
                download(f"{base}/{name}", local / name)      # manifest last
                print(f"ts_ms={int(time.time() * 1000)} event=version-synced version={version} "
                      f"bytes={(local / db).stat().st_size} ms={int((time.time() - started) * 1000)}", flush=True)
        except KeyboardInterrupt:
            raise
        except Exception as error:  # indexer not up yet, network hiccup: retry on the next poll
            print(f"ts_ms={int(time.time() * 1000)} event=sync-retry error={error!r}", file=sys.stderr, flush=True)
        time.sleep(args.interval)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass

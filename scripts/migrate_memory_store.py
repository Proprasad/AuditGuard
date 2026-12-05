"""
Copy long-term memory from the legacy SQL tables into the LangGraph store (audit area 5). Idempotent.

    python scripts/migrate_memory_store.py           # once per store file; later runs report `already_migrated`
    python scripts/migrate_memory_store.py --force   # copy again; keys the store already holds are never overwritten

The legacy rows are read, never changed. The durable store also runs this automatically when first opened.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.memory.backend import durable_store, memory_db_path  # noqa: E402
from src.memory.migration import migrate_legacy_rows  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--force", action="store_true", help="copy again even when the marker is present")
    args = ap.parse_args()
    store, _ = durable_store()
    result = migrate_legacy_rows(store, force=args.force)
    print(json.dumps({"store": str(memory_db_path()), **result}, indent=1))  # noqa: T201


if __name__ == "__main__":
    main()

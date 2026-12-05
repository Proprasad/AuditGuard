"""
Ingest the regulatory corpus into Qdrant for compliance-kb's dense arm (idempotent; RAG review D7).

    python scripts/ingest_corpus.py                  # QDRANT_URL from the environment, default 127.0.0.1:6334
    python scripts/ingest_corpus.py --url http://qdrant:6333

Re-running creates no duplicates (points are keyed by passage_id) and updates changed passages in place; points for
passages removed from the corpus are deleted. The collection name is content-addressed (corpus + vector config), so
compliance-kb only ever reads vectors that match its own index.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config import get_policy  # noqa: E402
from src.mcp_servers.compliance_kb import get_regulatory_index  # noqa: E402
from src.mcp_servers.vector_store import ingest  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=os.getenv("QDRANT_URL", "http://127.0.0.1:6334"))
    args = parser.parse_args()
    from qdrant_client import QdrantClient

    result = ingest(QdrantClient(url=args.url, timeout=30), get_regulatory_index(),
                    get_policy().retrieval.qdrant_collection_prefix)
    sys.stdout.write(json.dumps(result, indent=1) + "\n")


if __name__ == "__main__":
    main()

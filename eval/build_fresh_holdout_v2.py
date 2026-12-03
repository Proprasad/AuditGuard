"""
Fresh, untouched Golden v2 evaluation split (`python -m eval.build_fresh_holdout_v2`).

The 2026-11-30 tuning used every labeled case, so `held_out`, `challenge` and `coverage_expansion` no longer measure
generalisation (see `docs/preregistration.md`). This split is generated afterwards with an unused seed and is never
read by tuning, `src/` or `data/`:

  * `eval/golden_v2/fresh_holdout/CASE-V2-0501.json` .. `CASE-V2-0620.json` (120 cases)
  * the same family/variant schedule as `held_out` (all 7 held-out-only variants), new random content
  * structural fingerprints are unique across this split and every existing labeled case

Limits: the IBM-inspired topologies embedded in 33 of the adopted 210 cases came from generator code that is not in
the repository, so this split contains none of them.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import random
from typing import Any

from data.generator_v2.build import _schedule_held_out_specs, _write_split_dir, compute_directory_sha256
from data.generator_v2.families import generate_v2_case
from data.generator_v2.labels import assert_kyc_purity_bounds, assert_unique_fingerprints

FRESH_SEED = 20261130
FRESH_DIR = Path("eval/golden_v2/fresh_holdout")
FIRST_INDEX = 501
SPLIT_NAME = "fresh_holdout"
EXISTING_DIRS = (
    Path("data/golden_v2/dev"),
    Path("eval/golden_v2/held_out"),
    Path("eval/golden_v2/challenge"),
    Path("eval/golden_v2/coverage_expansion"),
)


def _load_dir(directory: Path) -> list[dict[str, Any]]:
    return [json.loads(fp.read_text(encoding="utf-8")) for fp in sorted(directory.glob("CASE-V2-*.json"))]


def _assert_disjoint(fresh: list[dict[str, Any]], existing: list[dict[str, Any]]) -> None:
    """No shared case, alert or transaction ID with any existing labeled case."""
    for key in ("case_id", "alert_id"):
        clash = {str(c[key]) for c in fresh} & {str(c[key]) for c in existing}
        if clash:
            raise AssertionError(f"fresh_holdout {key} overlaps existing cases: {sorted(clash)[:5]}")
    old_tx = {str(t["tx_id"]) for c in existing for t in c.get("transactions", [])}
    new_tx = {str(t["tx_id"]) for c in fresh for t in c.get("transactions", [])}
    if old_tx & new_tx:
        raise AssertionError(f"fresh_holdout transaction IDs overlap existing cases: {sorted(old_tx & new_tx)[:5]}")


def build_fresh_holdout(seed: int = FRESH_SEED, out_dir: Path = FRESH_DIR) -> dict[str, Any]:
    if "data" in out_dir.resolve().parts and "eval" not in out_dir.resolve().parts:
        raise ValueError(f"Refusing to write an evaluation split inside runtime data/: {out_dir}")
    rng = random.Random(seed)
    specs = _schedule_held_out_specs(rng)
    cases = []
    for idx, spec in enumerate(specs, start=FIRST_INDEX):
        case = generate_v2_case(rng, spec, idx, seed * 100_000 + idx, "held_out", force_adversarial=False)
        case["split"] = SPLIT_NAME
        case["is_held_out"] = True
        cases.append(case)
    existing = [c for d in EXISTING_DIRS for c in _load_dir(d)]
    assert_unique_fingerprints([*existing, *cases])
    _assert_disjoint(cases, existing)
    purities = assert_kyc_purity_bounds(cases)
    _write_split_dir(out_dir, cases)
    golds: dict[str, int] = {}
    for c in cases:
        golds[str(c["gold_disposition"])] = golds.get(str(c["gold_disposition"]), 0) + 1
    return {
        "split": SPLIT_NAME,
        "seed": seed,
        "directory": out_dir.as_posix(),
        "n_cases": len(cases),
        "gold_dispositions": dict(sorted(golds.items())),
        "single_kyc_purities": purities,
        "output_sha256": compute_directory_sha256(out_dir),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the fresh, untouched golden_v2 evaluation split")
    parser.add_argument("--seed", type=int, default=FRESH_SEED)
    args = parser.parse_args()
    print(json.dumps(build_fresh_holdout(seed=args.seed), indent=2))  # noqa: T201


if __name__ == "__main__":
    main()

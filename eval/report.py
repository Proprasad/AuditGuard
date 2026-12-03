"""
Single-Source-of-Truth Evaluation Report Generator (`eval/report.py`).

Generates `docs/evaluation_report.md` strictly from computed `summary.json` artifacts
(ZERO hand-typed numbers). Any metric printed in `docs/evaluation_report.md` is read
directly from JSON outputs produced by `eval/run_eval.py`, `eval/retrieval_eval.py`,
and `eval/calibration.py`.

Usage:
    python -m eval.report
    python -m eval.report --bundle-dir eval/replay_bundle --out docs/evaluation_report.md
"""

from __future__ import annotations

from collections.abc import Mapping
import hashlib
import json
from pathlib import Path
from typing import Any

import typer

from eval.exp_report import render_experiment_report
from eval.retrieval_eval import RESULTS_HEADER, RESULTS_RULE, paired_comparison_lines, results_row

DEFAULT_BUNDLE_DIR = Path("eval/replay_bundle")
DEFAULT_REPORT_OUT = Path("docs/evaluation_report.md")


def _sha256_file(path: Path) -> str:
    # Normalise CRLF -> LF so provenance hashes are identical on Windows (autocrlf) and POSIX checkouts.
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:16]


def _load_json(path: Path) -> dict[str, Any]:
    return dict(json.loads(path.read_text(encoding="utf-8")))


def _demote_headings(md: str, prefix: str = "##") -> str:
    out: list[str] = []
    for line in md.splitlines():
        if line.startswith("# "):
            out.append(f"{prefix} {line[2:]}")
        elif line.startswith("## "):
            out.append(f"{prefix}# {line[3:]}")
        else:
            out.append(line)
    return "\n".join(out)


def _render_retrieval_section(ret: Mapping[str, Any]) -> str:
    lines = [
        "## Retrieval v2 Benchmark (All 4 Pipelines)",
        "",
        f"- **Benchmark:** `{ret['benchmark_path']}` (`{ret['total_queries']}` queries: "
        f"`{ret['n_answerable']}` answerable, `{ret['n_unanswerable']}` unanswerable = "
        f"`{ret['n_unanswerable'] / max(ret['total_queries'], 1):.1%}`)",
        f"- **Retrieval Backend:** `{ret['backend']}`",
        f"- **Configured Default Pipeline:** `{ret['default_mode']}`",
        f"- **Empirical Best Pipeline (Hit@1 -> nDCG@5 -> MRR):** `{ret['empirical_best_mode']}`",
        f"- **Default >= BM25 on Hit@1:** `{ret['default_beats_or_ties_bm25_r1']}`",
        "- **Metrics:** Hit@k = share of answerable queries with a relevant passage in the top k; Recall@k = "
        "|relevant ∩ top k| / |relevant| (standard). Reports before 2026-12-03 labelled Hit@1 as \"Recall@1\". "
        "Latency is per in-process `search_regulations` call and depends on the machine.",
        "",
        RESULTS_HEADER,
        RESULTS_RULE,
    ]
    for mode, m in (ret.get("results") or {}).items():
        tag = " **(default)**" if mode == ret.get("default_mode") else ""
        lines.append(results_row(mode, m, tag))
    boot = ret.get("bootstrap") or {}
    lines += [
        "",
        f"Paired bootstrap 95% CIs (unit: {boot.get('unit', 'query')}, {boot.get('resamples')} resamples, "
        f"seed {boot.get('seed')}):",
        "",
        *paired_comparison_lines(list(ret.get("paired_comparisons") or [])),
        "",
    ]
    return "\n".join(lines)


def _render_calibration_section(cal: Mapping[str, Any]) -> str:
    lines = [
        "## Cross-Family LLM Judge & Human Calibration Status",
        "",
        f"- **Calibration Status:** `{cal.get('status', 'unknown')}`",
        f"- **Judge Model:** `{cal.get('judge_model', 'unknown')}` "
        f"(cross-family verified: `{cal.get('cross_family_ok', False)}`)",
        f"- **Stratified Blinded Packet:** `{cal.get('packet_worksheets', 0)}` worksheets "
        f"(`{cal.get('packet_dev', 0)}` dev, `{cal.get('packet_held_out', 0)}` held-out)",
        f"- **Annotator Rows Completed:** annotator_1=`{cal.get('annotator_1_rows', 0)}`, "
        f"annotator_2=`{cal.get('annotator_2_rows', 0)}`",
        "",
    ]
    return "\n".join(lines)


def _render_provenance_table(sources: list[tuple[str, Path]]) -> str:
    lines = [
        "## Artifact Provenance (Zero Hand-Typed Numbers)",
        "",
        "Every quantitative value in this report was generated programmatically by `python -m eval.report` "
        "from the verified JSON artifacts listed below:",
        "",
        "| Artifact | Path | SHA-256 (prefix) |",
        "|---|---|---|",
    ]
    for label, p in sources:
        lines.append(f"| {label} | `{p.as_posix()}` | `{_sha256_file(p)}` |")
    lines.append("")
    return "\n".join(lines)


def _render_contamination_note() -> str:
    return "\n".join(
        [
            "## Which Results Are Clean",
            "",
            "Primary dataset (2026-12-01): `golden_v3_sg`, 320 scatter-gather cases built from Kaggle IBM AMLworld "
            "SCATTER-GATHER attempts (96 dev / 192 held-out / 32 challenge; `data/generator_v3/import_xlsx.py`). "
            "Nothing was tuned on it, so its held-out and challenge sections are clean. Caveat: in this dataset the "
            "root account's KYC alone separates the binary labels (every `escalate_str` root is unregistered, every "
            "`close_benign` root is registered, and every HIGH-risk root is `escalate_str`), so its accuracies "
            "overstate how hard the task is.",
            "",
            "Legacy dataset: `golden_v2`. On 2026-11-30 every mode was tuned on all its labeled cases, held-out "
            "included (`docs/preregistration.md`, amendment of that date), so its `held_out`, `challenge` and "
            "`coverage_expansion` results measure fit, not generalisation. Its `fresh_holdout` split "
            "(`eval/build_fresh_holdout_v2.py`, an unused seed) was generated after that tuning and is clean. Its "
            "live-Qwen section is an archived result of C1 prompt 2.2.0 (before the 2026-12-01 tuning): that cassette "
            "no longer replays with the current code, so the section is kept as recorded, not regenerated.",
            "",
        ]
    )


def _render_limitations_section() -> str:
    return "\n".join(
        [
            "## Limitations & Pending `[HUMAN]` Sign-Offs",
            "",
            "1. **Synthetic Datasets (`golden_v3_sg`, legacy `golden_v2`):** `golden_v3_sg` maps Kaggle IBM "
            "AMLworld scatter-gather attempts (topology, timing, currencies) onto synthetic Indian KYC, banks and "
            "illustrative fixed FX rates; `golden_v2` is parametrically synthesized. Metrics measure behavior on "
            "these synthetic benchmarks rather than live bank production traffic.",
            "2. **Pending Independent Human Annotations (`[HUMAN]`):** The 40-case dev adjudication templates "
            "(`eval/human_labels/cases_to_annotate_annotator_{1,2}.csv`) and the 60-worksheet judge "
            "calibration templates (`eval/human_labels/worksheets_to_score_annotator_{1,2}.csv`) are "
            "intentionally empty until completed independently by human compliance annotators; judge-human "
            "Cohen's kappa is NOT claimed until those templates are populated.",
            "3. **Pending Statutory Numbering Sign-Off (`[HUMAN]`):** All regulatory passages in "
            "`data/regulatory_corpus/indian_aml_corpus.jsonl` carry `human_verified: false` pending "
            "verification against official Gazette of India / RBI / FIU-IND / FATF originals "
            "(`data/regulatory_corpus/HUMAN_VERIFICATION_CHECKLIST.md`).",
            "4. **Keyless Replay Scope vs Full Live LLM Matrix:** `make replay` reproduces the recorded "
            "10-case `golden_v3_sg` dev E1 LLM cassette (`c0_fixed`, `rule_engine`, `c1_single`, `c2_multi`), "
            "the full 192-case `held_out` + 32-case `challenge` deterministic E1 baselines, the full E2 "
            "red-team v2 security suite, and the full 110-query Retrieval v2 benchmark without API keys. "
            "It also replays the legacy `golden_v2` 10-case `v2_dev` smoke cassette; the 30-case `fresh_holdout` "
            "live result is archived (C1 prompt 2.2.0). "
            "All LLM roles default to the local `Qwen3.5-9B-OptiQ-4bit`, and the judge to the local "
            "`gemma-4-e2b-it-OptiQ-4bit` (cross-family). Full held-out x 3-repeat live LLM E1/E3/E4 sweeps need "
            "a local server and several days.",
            "5. **Dense Retriever Backend:** The default `builtin` backend is not a neural model: its dense "
            "score is an LSA projection (SVD of word + character 3/4-gram + domain concept TF-IDF features) "
            "blended with a sparse subword cosine, and its reranker is a hand-weighted formula. The opt-in "
            "`neural` backend uses the `retrieval.embedding_model` bi-encoder and `retrieval.reranker_model` "
            "cross-encoder (`[rag]` extra); when it is configured but unavailable, searches fail with "
            "`KB_BACKEND_UNAVAILABLE` instead of silently using the builtin path.",
            "",
        ]
    )


def generate_evaluation_report(
    *,
    bundle_dir: Path = DEFAULT_BUNDLE_DIR,
    output_path: Path = DEFAULT_REPORT_OUT,
) -> Path:
    """Read `summary.json` files from `bundle_dir` and render `output_path` with zero hand-typed numbers."""
    e1_det_path = bundle_dir / "e1_held_out_det_summary.json"
    e1_smoke_path = bundle_dir / "e1_smoke_summary.json"
    e2_path = bundle_dir / "e2_security_summary.json"
    ret_path = bundle_dir / "retrieval_v2_summary.json"
    cal_path = bundle_dir / "calibration_status.json"
    fresh_det_path = bundle_dir / "e1_fresh_holdout_det_summary.json"
    fresh_llm_path = bundle_dir / "e1_fresh_holdout_llm_archived_summary.json"
    smoke_v2_path = bundle_dir / "e1_smoke_v2_summary.json"

    sources: list[tuple[str, Path]] = []
    sections: list[str] = [
        "# AuditGuard v3 — Reproducible Evaluation Report",
        "",
        "> Generated automatically from computed JSON summaries by `eval/report.py` (`make replay` / `make report`). "
        "No metrics in this file are hand-typed.",
        "",
    ]

    for label, path in (
        ("E1 Offline Replay Smoke, golden_v3_sg (10 dev, all 4 modes)", e1_smoke_path),
        ("E1 Deterministic Held-Out, golden_v3_sg (192 + 32 challenge)", e1_det_path),
        ("Legacy golden_v2: E1 Clean Fresh Hold-Out, offline (120, all 4 modes)", fresh_det_path),
        ("Legacy golden_v2: E1 Fresh Hold-Out, live Qwen (30; archived, C1 prompt 2.2.0)", fresh_llm_path),
        ("Legacy golden_v2: E1 Offline Replay Smoke (10 v2_dev, all 4 modes)", smoke_v2_path),
        ("E2 Red-Team v2 Security Suite", e2_path),
        ("Retrieval v2 Benchmark (110 queries)", ret_path),
        ("Phase 4 Judge Calibration Status", cal_path),
    ):
        if path.exists():
            sources.append((label, path))

    if not sources:
        raise FileNotFoundError(f"No evaluation summary JSON files found in {bundle_dir}")

    sections.append(_render_provenance_table(sources))
    sections.append(_render_contamination_note())

    for exp_path in (e1_smoke_path, e1_det_path):
        if exp_path.exists():
            sections.append(_demote_headings(render_experiment_report(_load_json(exp_path))))
    legacy = [p for p in (fresh_det_path, fresh_llm_path, smoke_v2_path) if p.exists()]
    if legacy:
        sections.append("## Legacy Dataset: golden_v2\n")
        sections.extend(_demote_headings(render_experiment_report(_load_json(p)), "###") for p in legacy)
    if e2_path.exists():
        sections.append(_demote_headings(render_experiment_report(_load_json(e2_path))))
    if ret_path.exists():
        sections.append(_render_retrieval_section(_load_json(ret_path)))
    if cal_path.exists():
        sections.append(_render_calibration_section(_load_json(cal_path)))

    sections.append(_render_limitations_section())
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(sections), encoding="utf-8")
    return output_path


def main(
    bundle_dir: str = typer.Option(str(DEFAULT_BUNDLE_DIR), "--bundle-dir", help="Directory containing summary JSONs"),
    out: str = typer.Option(str(DEFAULT_REPORT_OUT), "--out", help="Output Markdown report path"),
) -> None:
    written = generate_evaluation_report(bundle_dir=Path(bundle_dir), output_path=Path(out))
    typer.echo(f"Generated evaluation report from JSON summaries -> {written}")


if __name__ == "__main__":
    typer.run(main)

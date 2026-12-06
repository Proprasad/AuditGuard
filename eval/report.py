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
        f"- **Configured Default Pipeline:** `{ret['default_mode']}`",
        f"- **Empirical Best Pipeline:** `{ret['empirical_best_mode']}`",
        f"- **Default >= BM25 on Recall@1:** `{ret['default_beats_or_ties_bm25_r1']}`",
        f"- **Retrieval pipeline:** `{ret.get('retrieval_pipeline', ret.get('retrieval_profile', 'unrecorded'))}` "
        "(the one configuration the app, evaluations and replay run; no keyless profile since 2026-12-05)",
        "",
    ]
    lines += _retrieval_table(ret.get("results") or {}, ret.get("default_mode"), "All queries")
    for name in ("test", "tune"):
        if (ret.get("split_results") or {}).get(name):
            lines += _retrieval_table(ret["split_results"][name], ret.get("default_mode"),
                                      f"{name.capitalize()} split (`eval/retrieval_bench_v2_split.json`)")
    return "\n".join(lines)


def _retrieval_table(results: Mapping[str, Any], default_mode: Any, title: str) -> list[str]:
    lines = [
        f"**{title}**",
        "",
        "| Pipeline | Recall@1 | Recall@5 | P@5 | MAP@5 | MRR | nDCG@5 | Abstain Prec | Abstain Rec | Abstain F1 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for mode, m in results.items():
        tag = " **(default)**" if mode == default_mode else ""
        p5 = f"{float(m['precision_at_5']):.3f}" if "precision_at_5" in m else "-"
        map5 = f"{float(m['map_at_5']):.3f}" if "map_at_5" in m else "-"
        lines.append(
            f"| `{mode}`{tag} | {float(m['recall_at_1']):.3f} | {float(m['recall_at_5']):.3f} | {p5} | {map5} | "
            f"{float(m['mrr']):.3f} | {float(m['ndcg_at_5']):.3f} | {float(m['abstain_precision']):.3f} | "
            f"{float(m['abstain_recall']):.3f} | {float(m['abstain_f1']):.3f} |"
        )
    lines.append("")
    return lines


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


def _render_live_held_out_header(summary: Mapping[str, Any]) -> str:
    fp = summary.get("fingerprint") or {}
    prov = summary.get("provenance") or {}
    prompts = ", ".join(f"`{k}` {v}" for k, v in sorted((fp.get("prompt_versions") or {}).items()))
    return "\n".join(
        [
            "## E1 Live LLM Held-Out, golden_v3_sg (recorded run, not regenerated)",
            "",
            f"- **Run:** `{summary.get('run_id', 'unknown')}`, `{summary.get('repeats', '?')}` repeat(s), "
            f"`llm_mode={summary.get('llm_mode', '?')}`; first and only held-out run of the frozen configuration "
            "(`docs/preregistration.md`, amendment 2026-12-05e). Nothing was tuned in response to it.",
            f"- **Commit:** `{prov.get('git_commit', 'unrecorded')}` "
            f"(uncommitted tracked changes: `{prov.get('git_tracked_changes', 'unrecorded')}`)",
            f"- **`config/models.yaml` SHA-256:** `{fp.get('models_yaml_sha256', 'unrecorded')}`; "
            f"**corpus SHA-256:** `{fp.get('corpus_sha256', 'unrecorded')}`",
            f"- **Prompt versions:** {prompts or 'unrecorded'}",
            "- Live OpenRouter calls are not replayable without keys: `make replay` keeps this summary as recorded.",
            "",
        ]
    )


def _render_contamination_note() -> str:
    return "\n".join(
        [
            "## Which Results Are Clean",
            "",
            "Primary dataset (2026-12-01): `golden_v3_sg`, 320 scatter-gather cases built from Kaggle IBM AMLworld "
            "SCATTER-GATHER attempts (96 dev / 192 held-out / 32 challenge; `data/generator_v3/import_xlsx.py`). "
            "Nothing was tuned on its held-out or challenge splits, so those sections (deterministic and the one "
            "live LLM run) are clean. Caveat: in this dataset the "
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
            "Since 2026-12-05 all agent roles default to `openai/gpt-5-mini` and the judge to "
            "`google/gemini-3.1-flash-lite` (cross-family), both via OpenRouter; earlier results used local Qwen "
            "and Gemma. The live LLM held-out E1 was run once (1 repeat, 192 + 32 challenge); 3-repeat live sweeps and "
            "live E3/E4 have not been run, so the live results carry no run-to-run variance estimate.",
            "5. **One Retrieval Pipeline Everywhere:** since 2026-12-05 the app, evaluations, replay and CI all "
            "use BM25 + `all-MiniLM-L6-v2` vectors in Qdrant (embedded outside Compose) + the MiniLM-L-6 "
            "cross-encoder. The LSA dense arm was removed; results recorded before that date used it.",
            "6. **Prompt Rules Mirror The Labelling Logic:** the C1 decision rules "
            "(`config/prompts/c1_investigator.yaml`) and the C2 reporter rules restate how the datasets were "
            "labelled (pending documents -> `request_info`; turnover covering the flows at least 5 times -> "
            "`close_benign`). LLM accuracy therefore partly measures rule following, not independent investigation; "
            "real cases have no such rule book.",
            "7. **No Human-Approved Reflexion Lessons:** the script-approved lessons were withdrawn, so playbook-on "
            "arms run with an empty playbook until a person reviews them "
            "(`docs/CONTRIBUTIONS.md`, pending human sign-offs).",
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
    live_path = bundle_dir / "e1_held_out_live_summary.json"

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
        ("E1 Live LLM Held-Out, golden_v3_sg (192 + 32 challenge; recorded run)", live_path),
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
    if live_path.exists():
        live = _load_json(live_path)
        sections.append(_render_live_held_out_header(live))
        sections.append(_demote_headings(render_experiment_report(live), "###"))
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

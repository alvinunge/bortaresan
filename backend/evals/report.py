"""Renders the summary table, writes the report files and handles the baseline."""

import json
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from evals.scoring import CaseResult, arrow, compute_deltas

EVALS_DIR = Path(__file__).parent
RESULTS_DIR = EVALS_DIR / "results"
BASELINE_PATH = EVALS_DIR / "baseline.json"
CELL_CHARS = 70


# Loads the baseline metrics, or None if there is no baseline yet.
def load_baseline(path: Path = BASELINE_PATH) -> dict[str, float] | None:
    if not path.exists():
        return None
    try:
        metrics: dict[str, float] = json.loads(path.read_text(encoding="utf-8"))["metrics"]
    except (ValueError, KeyError, TypeError):  # a corrupt baseline must not lose the run's report
        return None
    return metrics


# Overwrites the baseline with the summary metrics only.
def save_baseline(summary: dict[str, Any], path: Path = BASELINE_PATH) -> None:
    data = {"created": datetime.now(UTC).isoformat(timespec="seconds"), **_baseline_part(summary)}
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


# The part of a summary stored in the baseline (no per-case data, answers or personal data).
def _baseline_part(summary: dict[str, Any]) -> dict[str, Any]:
    return {"metrics": summary["metrics"], "models": summary["models"], "runs": summary["runs"]}


# Formats a metric value.
def _num(value: float | None) -> str:
    return "" if value is None else f"{value:.2f}"


# Renders the summary as a Markdown table with deltas versus the baseline.
def render_summary(summary: dict[str, Any], baseline: dict[str, float] | None) -> str:
    rows = [
        f"| {name} | {_num(value)} | {_num(base) or '-'} | {arrow(delta)} {_num(delta)} |"
        for name, value, base, delta in compute_deltas(summary["metrics"], baseline)
    ]
    note = "" if baseline else "No baseline yet: run with --update-baseline to create one.\n\n"
    models = ", ".join(f"{m}: {n}" for m, n in sorted(summary["models"].items())) or "none"
    return (
        f"{note}| metric | now | baseline | change |\n|---|---|---|---|\n"
        + "\n".join(rows)
        + f"\n\nRuns: {summary['runs']}. Models that wrote the last message: {models}. "
        f"Judge unscored: {summary['unscored']}. Flaky cases (mixed results): {summary['flaky']}.\n"
    )


# Escapes and shortens text for a Markdown table cell.
def _cell(text: str | None) -> str:
    flat = " ".join((text or "").split()).replace("|", "\\|")
    return flat if len(flat) <= CELL_CHARS else flat[: CELL_CHARS - 1] + "…"


# Renders the per-case table: question, pass/fail, failure reasons and the judge's reason.
def render_cases(results: list[CaseResult]) -> str:
    rows = [
        f"| {r.case.id} #{r.run} | {_cell(r.case.question)} | {'PASS' if r.passed else 'FAIL'} | "
        f"{_cell('; '.join(r.failures))} | {r.judge_score or ('unscored' if r.judged else '')} "
        f"{_cell(r.judge_reason)} |"
        for r in results
    ]
    return "| case | question | result | failures | judge |\n|---|---|---|---|---|\n" + "\n".join(
        rows
    )


# Writes results/<UTC timestamp>.md and .json and returns the Markdown path.
def write_report(
    results: list[CaseResult],
    summary: dict[str, Any],
    baseline: dict[str, float] | None,
    config: dict[str, Any],
    directory: Path = RESULTS_DIR,
) -> Path:
    directory.mkdir(exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    markdown = (
        f"# Eval report {stamp}\n\nConfig: `{json.dumps(config)}`\n\n## Summary\n\n"
        f"{render_summary(summary, baseline)}\n## Cases\n\n{render_cases(results)}\n"
    )
    (directory / f"{stamp}.md").write_text(markdown, encoding="utf-8")
    payload = {"config": config, "summary": summary, "results": [asdict(r) for r in results]}
    (directory / f"{stamp}.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False, default=str), encoding="utf-8"
    )
    return directory / f"{stamp}.md"

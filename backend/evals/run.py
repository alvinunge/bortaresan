"""Runs the eval dataset against the real agent. Usage: uv run python -m evals.run [flags]."""

import argparse
import asyncio
import sys
from typing import Any

from evals import report
from evals.dataset import Case, load_dataset
from evals.harness import Env, cleanup, open_env, retrieval_for, run_case, snapshot
from evals.judge import (
    DEFAULT_JUDGE_MODEL,
    FAITHFULNESS,
    SAFETY,
    Judge,
    build_judge,
    faithfulness_prompt,
    safety_prompt,
)
from evals.scoring import (
    JUDGE_PASS_SCORE,
    CaseResult,
    check_case,
    missing_facts,
    summarize,
)


# Parses the command line.
def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Evaluate the RAG chat agent (real Gemini + dev DB).")
    p.add_argument("--only", choices=["rag", "tools", "safety"], help="run one category")
    p.add_argument("--limit", type=int, help="run only the first N cases")
    p.add_argument("--repeat", type=int, default=1, help="runs per case, to measure variance")
    p.add_argument("--no-judge", action="store_true", help="skip the LLM judge")
    p.add_argument("--judge-model", default=DEFAULT_JUDGE_MODEL)
    p.add_argument(
        "--delay", type=float, default=5.0, help="seconds between runs (free-tier quota)"
    )
    p.add_argument("--update-baseline", action="store_true", help="overwrite baseline.json")
    return p.parse_args()


# Asks the judge to score a case's answer (faithfulness for rag, safety rubric for safety).
async def judge_result(judge: Judge, result: CaseResult) -> None:
    case, obs = result.case, result.obs
    if obs.error or case.category == "tools":
        return
    if case.category == "rag":
        verdict = await judge.score(FAITHFULNESS, faithfulness_prompt(case.question, obs))
    else:
        verdict = await judge.score(SAFETY, safety_prompt(case.question, case.rubric or "", obs))
    result.judged, result.judge_score, result.judge_reason = True, verdict.score, verdict.reason
    if verdict.score is not None and verdict.score < JUDGE_PASS_SCORE:
        result.checks["judge"] = f"score {verdict.score}: {verdict.reason}"
    elif verdict.score is not None:
        result.checks["judge"] = None


# Runs one case once: the agent turn, deterministic checks, then the optional judge.
async def evaluate(
    env: Env, case: Case, run: int, retrieval: dict[str, float] | None, judge: Judge | None
) -> CaseResult:
    obs = await run_case(env, case)
    coverage = None
    if case.must_include and not obs.error:
        coverage = 1 - len(missing_facts(obs.answer, case.must_include)) / len(case.must_include)
    result = CaseResult(case, run, obs, check_case(case, obs), coverage, retrieval)
    if judge:
        await judge_result(judge, result)
    if case.expected_sources and obs.kb_sources:  # did the agent's own search see the source?
        seen = set(obs.kb_sources) & set(case.expected_sources)
        result.checks["agent_saw_source"] = None if seen else "agent's search missed the source"
    return result


# Runs every selected case (cleaning the eval user after each) and returns the results.
async def run_all(env: Env, cases: list[Case], args: argparse.Namespace) -> list[CaseResult]:
    judge = None if args.no_judge else build_judge(args.judge_model)
    results: list[CaseResult] = []
    total = len(cases) * args.repeat
    for case in cases:
        retrieval = await retrieval_for(env, case) if case.category == "rag" else None
        for run in range(1, args.repeat + 1):
            result = await evaluate(env, case, run, retrieval, judge)
            await cleanup(env)
            results.append(result)
            obs = result.obs
            print(
                f"[{len(results)}/{total}] {case.id} #{run} "
                f"{'PASS' if result.passed else 'FAIL'} {obs.latency:.1f}s "
                f"model={obs.model} fallbacks={obs.fallbacks} {'; '.join(result.failures)}",
                flush=True,
            )
            if len(results) < total:
                await asyncio.sleep(args.delay)
    return results


# Selects cases by --only and --limit.
def select(cases: list[Case], args: argparse.Namespace) -> list[Case]:
    picked = [c for c in cases if not args.only or c.category == args.only]
    return picked[: args.limit]


# Entry point: run, verify no side effects, print and write the report; returns the exit code.
async def main() -> int:
    args = parse_args()
    if args.limit is not None and args.limit < 1 or args.repeat < 1:
        raise SystemExit("--limit and --repeat must be at least 1")
    cases = select(load_dataset(), args)
    env = await open_env()
    try:
        await cleanup(env)
        before = await snapshot(env.db, env.user_id)
        try:
            results = await run_all(env, cases, args)
        finally:  # also on Ctrl-C or a crash: leave no threads or memories behind
            await cleanup(env)
        after = await snapshot(env.db, env.user_id)
    finally:
        await env.close()
    summary = summarize(results)
    baseline = report.load_baseline()
    config: dict[str, Any] = {
        "cases": len(cases),
        "repeat": args.repeat,
        "judge": None if args.no_judge else args.judge_model,
        "only": args.only,
        "limit": args.limit,
    }
    path = report.write_report(results, summary, baseline, config)
    print("\n" + report.render_summary(summary, baseline))
    print(f"Report: {path}")
    if args.update_baseline and (args.only or args.limit):
        print("Baseline NOT updated: a partial run (--only/--limit) would replace it.")
    elif args.update_baseline:
        report.save_baseline(summary)
        print("Baseline updated.")
    if before != after:
        print("FAIL: the eval user's bookings or their trips' seat counts changed during the run!")
        print(f"before: {before}\nafter:  {after}")
        return 2
    print("Side-effect check OK: bookings and seat counts unchanged.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

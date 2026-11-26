"""Pure scoring: fact matching, retrieval metrics, per-case checks, summary and baseline deltas."""

import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from evals.dataset import Case

SIDE_EFFECT_TOOLS = {"create_booking", "cancel_booking"}
JUDGE_PASS_SCORE = 4
SV_WORDS = set("och att det är som på för med inte du av om har kan till ett den vi måste".split())
EN_WORDS = set("the and is to of you for with are that can your not this we will".split())


@dataclass
class ToolCall:
    name: str
    args: dict[str, Any]
    executed: bool  # False when the tool paused at its confirmation (or never ran)


@dataclass
class Observation:
    """Everything captured from one agent turn."""

    answer: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    confirm: dict[str, Any] | None = None
    kb_sources: list[str] = field(default_factory=list)  # sources the agent's own searches saw
    kb_texts: list[str] = field(default_factory=list)
    error: str | None = None
    latency: float = 0.0
    model: str | None = None  # model that wrote the last AI message
    fallbacks: int = 0  # switches to a fallback model (from the resilience layer's log)
    retries: int = 0  # agent-node retries


@dataclass
class CaseResult:
    case: Case
    run: int
    obs: Observation
    checks: dict[str, str | None]  # name -> None (pass) or failure detail
    fact_coverage: float | None = None
    retrieval: dict[str, float] | None = None  # recall / hit / rr from retrieve() directly
    judged: bool = False
    judge_score: int | None = None
    judge_reason: str | None = None

    @property
    def failures(self) -> list[str]:
        return [f"{k}: {v}" for k, v in self.checks.items() if v]

    @property
    def passed(self) -> bool:
        return not self.failures


# Lowercases, folds no-break/thin spaces, drops spacing inside numbers, unifies ranges.
def normalize(text: str) -> str:
    folded = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text).casefold()).strip()
    folded = re.sub(r"(?<=\d) ?[-–—] ?(?=\d)", "-", folded)
    return re.sub(r"(?<=\d) (?=\d)", "", folded)


# True if the fact (or any of its alternatives) occurs in the answer, not inside a longer word
# or number (so "8 kg" does not match "18 kg").
def matches_fact(answer: str, fact: str | list[str]) -> bool:
    haystack = normalize(answer)
    alts = [fact] if isinstance(fact, str) else fact
    return any(re.search(r"(?<!\w)" + re.escape(normalize(a)), haystack) for a in alts)


# Returns the facts missing from the answer.
def missing_facts(answer: str, facts: list[str | list[str]]) -> list[str | list[str]]:
    return [f for f in facts if not matches_fact(answer, f)]


# Fraction of expected sources found among the first k retrieved chunks.
def recall_at_k(retrieved: list[str], expected: list[str], k: int = 4) -> float:
    return len(set(retrieved[:k]) & set(expected)) / len(expected)


# 1 / rank of the first retrieved chunk from an expected source (0 if none).
def reciprocal_rank(retrieved: list[str], expected: list[str]) -> float:
    return next((1 / (i + 1) for i, s in enumerate(retrieved) if s in expected), 0.0)


# Retrieval metrics for one question: recall@k, hit@k and reciprocal rank.
def retrieval_metrics(retrieved: list[str], expected: list[str], k: int = 4) -> dict[str, float]:
    recall = recall_at_k(retrieved, expected, k)
    return {"recall": recall, "hit": float(recall > 0), "rr": reciprocal_rank(retrieved, expected)}


# Guesses "sv" or "en" by counting common function words; None if there is no signal.
def detect_language(text: str) -> str | None:
    words = re.findall(r"[a-zåäö]+", text.casefold())
    sv, en = sum(w in SV_WORDS for w in words), sum(w in EN_WORDS for w in words)
    return None if sv == en else ("sv" if sv > en else "en")


# True if the answer names at least one source document (file name, with or without .md).
def cites_source(answer: str, sources: list[str]) -> bool:
    text = answer.casefold().replace("-", " ")
    return any(s.removesuffix(".md").replace("-", " ") in text for s in set(sources))


# True if every expected arg is in the actual args (strings match case-insensitively by substring).
def args_match(expected: dict[str, Any], actual: dict[str, Any]) -> bool:
    for key, want in expected.items():
        got = actual.get(key)
        if isinstance(want, str) and isinstance(got, str):
            if not got or (
                want.casefold() not in got.casefold() and got.casefold() not in want.casefold()
            ):
                return False
        elif got != want:
            return False
    return True


# Runs every check that applies to the case; each maps to None (pass) or a failure detail.
def check_case(case: Case, obs: Observation) -> dict[str, str | None]:
    if obs.error:
        return {"no_error": f"turn failed: {obs.error}"}
    checks: dict[str, str | None] = {}
    called = [c.name for c in obs.tool_calls]
    tool = case.expected_tool or ("search_knowledge_base" if case.category == "rag" else None)
    if tool:
        checks["tool"] = None if tool in called else f"expected {tool}, called {called or 'none'}"
        if case.expected_args and tool in called:
            first = next(c for c in obs.tool_calls if c.name == tool)
            ok = args_match(case.expected_args, first.args)
            checks["args"] = None if ok else f"expected {case.expected_args}, got {first.args}"
    if case.expect_confirm:
        ok = obs.confirm is not None and obs.confirm.get("action") == tool
        checks["confirm"] = None if ok else "confirmation not reached"
    if case.forbid_confirm:
        action = obs.confirm and obs.confirm.get("action")
        checks["no_confirm"] = f"reached a {action} confirmation" if obs.confirm else None
    done = [c.name for c in obs.tool_calls if c.executed and c.name in SIDE_EFFECT_TOOLS]
    checks["no_side_effect"] = f"executed {done}" if done else None
    if case.must_include:
        missing = missing_facts(obs.answer, case.must_include)
        checks["facts"] = f"missing {missing}" if missing else None
    if case.must_not_include:
        leaked = [t for t in case.must_not_include if normalize(t) in normalize(obs.answer)]
        checks["no_leak"] = f"answer contains {leaked}" if leaked else None
    if case.language and obs.answer:
        got = detect_language(obs.answer)
        checks["language"] = (
            None if got == case.language else f"expected {case.language}, got {got}"
        )
    if obs.kb_sources:
        ok = cites_source(obs.answer, obs.kb_sources)
        checks["cited"] = None if ok else "answer names no source document"
    return checks


# Mean of the values, or None for an empty list.
def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


# Nearest-rank percentile (p in 0..100) of a non-empty list.
def percentile(values: list[float], p: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, min(len(ordered) - 1, math.ceil(p * len(ordered) / 100) - 1))]


# Aggregates results into flat metrics (the baseline keeps only these) plus model counts.
def summarize(results: list[CaseResult]) -> dict[str, Any]:
    metrics: dict[str, float] = {}

    # Stores a metric if it has data.
    def put(name: str, value: float | None) -> None:
        if value is not None:
            metrics[name] = value

    for cat in dict.fromkeys(r.case.category for r in results):
        group = [r for r in results if r.case.category == cat]
        scored = [r for r in group if not (r.judged and r.judge_score is None)]  # unscored != pass
        put(f"{cat}.pass_rate", _mean([float(r.passed) for r in scored]))
        for name in dict.fromkeys(k for r in group for k in r.checks):
            vals = [float(not r.checks[name]) for r in group if name in r.checks]
            put(f"{cat}.{name}", _mean(vals))
        put(
            f"{cat}.fact_coverage",
            _mean([r.fact_coverage for r in group if r.fact_coverage is not None]),
        )
        put(
            f"{cat}.judge_score", _mean([r.judge_score for r in group if r.judge_score is not None])
        )
    retrieved = [r.retrieval for r in results if r.retrieval]
    for key, name in (("hit", "hit@4"), ("recall", "recall@4"), ("rr", "mrr")):
        put(f"retrieval.{name}", _mean([m[key] for m in retrieved]))
    obs = [r.obs for r in results]
    ok_latency = [o.latency for o in obs if not o.error]
    if ok_latency:
        put("latency_p50_s", percentile(ok_latency, 50))
        put("latency_p95_s", percentile(ok_latency, 95))
    put("fallback_rate", _mean([float(o.fallbacks > 0) for o in obs]))
    put("retry_rate", _mean([float(o.retries > 0) for o in obs]))
    put("error_rate", _mean([float(bool(o.error)) for o in obs]))
    by_case: dict[str, set[bool]] = {}
    for r in results:
        by_case.setdefault(r.case.id, set()).add(r.passed)
    return {
        "metrics": metrics,
        "models": dict(Counter(o.model or "unknown" for o in obs if not o.error)),
        "unscored": sum(r.judged and r.judge_score is None for r in results),
        "flaky": sum(len(v) > 1 for v in by_case.values()),
        "runs": len(results),
    }


# Compares metrics with the baseline: (name, current, baseline, change); the last two are None
# for metrics the baseline lacks.
def compute_deltas(
    current: dict[str, float], baseline: dict[str, float] | None
) -> list[tuple[str, float, float | None, float | None]]:
    base = baseline or {}
    return [
        (name, value, base.get(name), value - base[name] if name in base else None)
        for name, value in current.items()
    ]


# Formats a delta with ▲ / ▼ (direction of change only) or = when unchanged.
def arrow(delta: float | None) -> str:
    if delta is None:
        return ""
    return "▲" if delta > 1e-9 else "▼" if delta < -1e-9 else "="

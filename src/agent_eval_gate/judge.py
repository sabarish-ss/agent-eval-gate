"""Pluggable judge contract, domain-agnostic mock judge, and calibration runner."""

import inspect
import json
from pathlib import Path
from typing import Any, Callable


def call_judge(
    judge_fn: Callable[..., dict[str, Any]],
    user: str,
    reply: str,
    tool_calls: list[dict],
    ambiguous: bool = False,
    *,
    mock: bool = False,
) -> dict[str, Any]:
    """Invokes a user-supplied judge callable, passing `mock` only if supported."""
    sig = inspect.signature(judge_fn)
    params = sig.parameters
    accepts_kwargs = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    kwargs: dict[str, Any] = {}
    if "mock" in params or accepts_kwargs:
        kwargs["mock"] = mock
    verdict = judge_fn(user, reply, tool_calls, ambiguous, **kwargs)
    if not isinstance(verdict, dict) or "pass" not in verdict:
        raise ValueError("Judge callable must return a dict containing at least {'pass': bool, 'reason': str}.")
    return {"pass": bool(verdict["pass"]), "reason": str(verdict.get("reason", "")), **verdict}


def default_mock_judge(
    user: str,
    reply: str,
    tool_calls: list[dict],
    ambiguous: bool = False,
    mock: bool = True,
) -> dict[str, Any]:
    """Domain-agnostic offline mock judge checking non-empty replies and ambiguity clarification."""
    text = (reply or "").strip()
    non_empty = bool(text)
    asks = ("?" in text) if ambiguous else None
    passed = non_empty and (asks is not False)
    if not non_empty:
        reason = "empty reply"
    elif asks is False:
        reason = "ambiguous request did not receive a clarifying question"
    else:
        reason = "generic mock judge passed"
    return {
        "pass": passed,
        "non_empty": non_empty,
        "asks_when_ambiguous": asks,
        "reason": reason,
    }


def run_calibration(
    judge_fn: Callable[..., dict[str, Any]],
    labels_path: str | Path,
    *,
    mock: bool = False,
    min_agreement: float = 1.0,
) -> dict[str, Any]:
    """Measures judge agreement against a human-labeled JSON file."""
    labels = json.loads(Path(labels_path).read_text(encoding="utf-8"))
    if not labels:
        raise ValueError(f"Calibration file has no labeled examples: {labels_path}")

    items: list[dict[str, Any]] = []
    agree = 0
    for item in labels:
        verdict = call_judge(
            judge_fn,
            item["input"],
            item["reply"],
            item.get("tool_calls", []),
            bool(item.get("ambiguous", False)),
            mock=mock,
        )
        human_pass = bool(item["human_pass"])
        judge_pass = bool(verdict["pass"])
        matched = judge_pass == human_pass
        agree += int(matched)
        items.append(
            {
                "input": item["input"],
                "human_pass": human_pass,
                "judge_pass": judge_pass,
                "agree": matched,
                "reason": verdict.get("reason", ""),
            }
        )

    total = len(labels)
    agreement_rate = agree / total
    return {
        "gate": "PASS" if agreement_rate >= min_agreement else "FAIL",
        "agree": agree,
        "total": total,
        "agreement_rate": round(agreement_rate, 4),
        "min_agreement": min_agreement,
        "passed": agreement_rate >= min_agreement,
        "items": items,
    }

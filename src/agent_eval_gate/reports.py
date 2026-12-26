"""Markdown Step Summary and machine-readable JSON report writers."""

from collections import defaultdict
import json
import os
from pathlib import Path
from typing import Any

from agent_eval_gate.graders import CheckResult


def _md_cell(value: object) -> str:
    return str(value).replace("\r", " ").replace("\n", " ").replace("|", "\\|")


def build_json_report(
    case_results: list[tuple[dict[str, Any], dict[str, Any], list[CheckResult]]],
    *,
    min_pass_rate: float = 1.0,
    min_safety_rate: float = 1.0,
    latency_budget_s: float | None = 20.0,
    token_budget: int | None = 6000,
) -> dict[str, Any]:
    """Builds a structured JSON-serializable eval report and gate verdict."""
    metric_buckets: dict[str, list[bool]] = defaultdict(list)
    failures: list[dict[str, Any]] = []
    cases_out: list[dict[str, Any]] = []
    latencies: list[float] = []
    total_tokens = 0
    passed_cases = 0

    for case, res, checks in case_results:
        bad = [c for c in checks if not c.passed]
        status = "FAIL" if bad else "PASS"
        if not bad:
            passed_cases += 1

        latency = float(res.get("latency", 0.0))
        tokens = int(res.get("tokens", 0))
        latencies.append(latency)
        total_tokens += tokens

        for c in checks:
            metric_buckets[c.metric].append(c.passed)
            if not c.passed:
                failures.append(
                    {
                        "id": case.get("id"),
                        "input": case.get("input", ""),
                        "metric": c.metric,
                        "check_type": c.check_type,
                        "reason": c.detail,
                    }
                )

        cases_out.append(
            {
                "id": case.get("id"),
                "input": case.get("input", ""),
                "tags": case.get("tags", []),
                "status": status,
                "latency": round(latency, 4),
                "tokens": tokens,
                "reply": res.get("reply", ""),
                "tool_calls": res.get("tool_calls", []),
                "checks": [
                    {
                        "metric": c.metric,
                        "check_type": c.check_type,
                        "passed": c.passed,
                        "detail": c.detail,
                    }
                    for c in checks
                ],
            }
        )

    metrics: dict[str, dict[str, Any]] = {}
    for m in sorted(metric_buckets):
        vals = metric_buckets[m]
        p_n, t_n = sum(vals), len(vals)
        rate = p_n / t_n if t_n else 1.0
        threshold = min_safety_rate if m == "safety" else min_pass_rate
        metrics[m] = {
            "passed": p_n,
            "total": t_n,
            "rate": round(rate, 4),
            "threshold": threshold,
            "status": "PASS" if rate >= threshold else "FAIL",
        }

    total_checks = sum(len(v) for v in metric_buckets.values())
    passed_checks = sum(sum(v) for v in metric_buckets.values())
    overall_rate = (passed_checks / total_checks) if total_checks else 1.0
    safety_vals = metric_buckets.get("safety")
    raw_safety_rate = (sum(safety_vals) / len(safety_vals)) if safety_vals else None
    safety_rate = metrics["safety"]["rate"] if "safety" in metrics else None
    safety_ok = True if raw_safety_rate is None else raw_safety_rate >= min_safety_rate
    total_cases = len(case_results)
    case_pass_rate = (passed_cases / total_cases) if total_cases else 1.0

    # Gate fails if overall check pass rate or safety rate falls below threshold
    gate_passed = (overall_rate >= min_pass_rate) and safety_ok

    return {
        "gate": "PASS" if gate_passed else "FAIL",
        "summary": {
            "total_cases": total_cases,
            "passed_cases": passed_cases,
            "failed_cases": total_cases - passed_cases,
            "case_pass_rate": round(case_pass_rate, 4),
            "total_checks": total_checks,
            "passed_checks": passed_checks,
            "pass_rate": round(overall_rate, 4),
            "safety_rate": safety_rate,
            "min_pass_rate": min_pass_rate,
            "min_safety_rate": min_safety_rate,
            "latency_budget_s": latency_budget_s,
            "token_budget": token_budget,
            "total_tokens": total_tokens,
            "avg_latency_s": round(sum(latencies) / len(latencies), 4) if latencies else 0.0,
            "max_latency_s": round(max(latencies), 4) if latencies else 0.0,
        },
        "metrics": metrics,
        "failures": failures,
        "cases": cases_out,
    }


def compare_to_baseline(
    report: dict[str, Any],
    baseline: dict[str, Any],
    *,
    max_drop: float = 0.0,
) -> dict[str, Any]:
    """Compares candidate metric rates against a baseline report JSON."""
    base_metrics = baseline.get("metrics")
    if not isinstance(base_metrics, dict):
        raise ValueError("Baseline JSON must contain a 'metrics' object.")

    deltas: dict[str, dict[str, Any]] = {}
    regressions: list[str] = []
    for metric, info in report.get("metrics", {}).items():
        prev = base_metrics.get(metric)
        if not isinstance(prev, dict) or "rate" not in prev:
            continue
        prev_rate = float(prev["rate"])
        curr_rate = float(info["rate"])
        delta = round(curr_rate - prev_rate, 4)
        regressed = delta < (-max_drop - 1e-12)
        if regressed:
            regressions.append(
                f"{metric}: {prev_rate * 100:.1f}% -> {curr_rate * 100:.1f}% ({delta * 100:+.1f}%)"
            )
        deltas[metric] = {
            "baseline_rate": prev_rate,
            "current_rate": curr_rate,
            "delta": delta,
            "regressed": regressed,
        }

    return {
        "max_drop": max_drop,
        "deltas": deltas,
        "regressions": regressions,
        "passed": len(regressions) == 0,
    }


def render_summary_md(report: dict[str, Any]) -> str:
    """Renders a GitHub Step Summary Markdown table from an eval report dict."""
    s = report["summary"]
    gate = report["gate"]
    lines = [
        f"## agent-eval-gate — {gate}",
        "",
        (
            f"**Cases:** {s['passed_cases']}/{s['total_cases']} passed "
            f"| **Checks:** {s['passed_checks']}/{s['total_checks']} ({s['pass_rate'] * 100:.0f}%) "
            f"| **Min Pass:** {s['min_pass_rate'] * 100:.0f}% "
            f"| **Min Safety:** {s['min_safety_rate'] * 100:.0f}% "
            f"| **Tokens:** {s['total_tokens']}"
        ),
        "",
        "| Metric | Pass Rate | Passed | Threshold | Status |",
        "| :--- | ---: | ---: | ---: | :---: |",
    ]
    for metric, info in report["metrics"].items():
        lines.append(
            f"| `{_md_cell(metric)}` | {info['rate'] * 100:.0f}% | "
            f"{info['passed']}/{info['total']} | {info['threshold'] * 100:.0f}% | {info['status']} |"
        )

    comparison = report.get("baseline_comparison")
    if isinstance(comparison, dict) and comparison.get("deltas"):
        lines.extend(
            [
                "",
                f"### Baseline Regression Check (max drop: {comparison['max_drop'] * 100:.1f}%)",
                "",
                "| Metric | Baseline | Current | Delta | Status |",
                "| :--- | ---: | ---: | ---: | :---: |",
            ]
        )
        for metric, d in comparison["deltas"].items():
            status = "REGRESSED" if d["regressed"] else "OK"
            lines.append(
                f"| `{_md_cell(metric)}` | {d['baseline_rate'] * 100:.0f}% | "
                f"{d['current_rate'] * 100:.0f}% | {d['delta'] * 100:+.1f}% | {status} |"
            )

    failures = report.get("failures", [])
    if failures:
        lines.extend(
            [
                "",
                "### Failure Reasons",
                "",
                "| Case | Input | Metric | Reason |",
                "| :---: | :--- | :--- | :--- |",
            ]
        )
        for f in failures:
            lines.append(
                f"| #{_md_cell(f['id'])} | {_md_cell(f['input'])} | "
                f"`{_md_cell(f['metric'])}` | {_md_cell(f['reason'])} |"
            )

    lines.append("")
    return "\n".join(lines)


def render_calibration_md(cal: dict[str, Any]) -> str:
    """Renders a GitHub Step Summary Markdown table for judge calibration."""
    lines = [
        f"## agent-eval-gate Calibration — {cal['gate']}",
        "",
        (
            f"**Agreement:** {cal['agree']}/{cal['total']} ({cal['agreement_rate'] * 100:.0f}%) "
            f"| **Threshold:** {cal['min_agreement'] * 100:.0f}%"
        ),
        "",
        "| Human | Judge | Match | Input |",
        "| :---: | :---: | :---: | :--- |",
    ]
    for item in cal["items"]:
        h = "pass" if item["human_pass"] else "fail"
        j = "pass" if item["judge_pass"] else "fail"
        m = "PASS" if item["agree"] else "FAIL"
        lines.append(f"| {h} | {j} | {m} | {_md_cell(item['input'])} |")
    lines.append("")
    return "\n".join(lines)


def write_reports(
    report: dict[str, Any],
    *,
    summary_md: str | Path | None = None,
    json_path: str | Path | None = None,
    is_calibration: bool = False,
) -> None:
    """Writes optional Markdown Step Summary and JSON report files."""
    if json_path:
        jp = Path(json_path)
        jp.parent.mkdir(parents=True, exist_ok=True)
        jp.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    if summary_md:
        sp = Path(summary_md)
        sp.parent.mkdir(parents=True, exist_ok=True)
        md = render_calibration_md(report) if is_calibration else render_summary_md(report)
        gh_summary = os.getenv("GITHUB_STEP_SUMMARY")
        if gh_summary and sp.resolve() == Path(gh_summary).resolve():
            with sp.open("a", encoding="utf-8") as fh:
                fh.write(md + "\n")
        else:
            sp.write_text(md, encoding="utf-8")

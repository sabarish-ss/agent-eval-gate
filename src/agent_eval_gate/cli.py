"""Generic CLI runner for agent-eval-gate."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import importlib
import importlib.util
import inspect
import json
import math
from pathlib import Path
import sys
from typing import Any, Callable

from agent_eval_gate.graders import CheckResult, DEFAULT_LATENCY_BUDGET_S, DEFAULT_TOKEN_BUDGET, code_checks
from agent_eval_gate.judge import call_judge, default_mock_judge, run_calibration
from agent_eval_gate.reports import build_json_report, compare_to_baseline, write_reports


def load_callable(spec: str) -> Callable[..., Any]:
    """Loads a Python callable from 'module.path:func' or 'path/to/file.py:func'."""
    if ":" not in spec:
        raise ValueError(f"Expected 'module:callable' or 'file.py:callable', got: {spec!r}")
    target, attr = spec.rsplit(":", 1)
    if not target or not attr:
        raise ValueError(f"Invalid callable specification: {spec!r}")

    cwd = str(Path.cwd())
    if cwd not in sys.path:
        sys.path.insert(0, cwd)

    path_candidate = Path(target)
    if target.endswith(".py") or path_candidate.is_file():
        if not path_candidate.is_file():
            raise FileNotFoundError(f"Adapter file not found: {path_candidate}")
        mod_name = f"_eval_gate_adapter_{path_candidate.stem}_{abs(hash(str(path_candidate.resolve())))}"
        module_spec = importlib.util.spec_from_file_location(mod_name, str(path_candidate))
        if module_spec is None or module_spec.loader is None:
            raise ImportError(f"Could not load module from: {path_candidate}")
        module = importlib.util.module_from_spec(module_spec)
        sys.modules[mod_name] = module
        module_spec.loader.exec_module(module)
    else:
        module = importlib.import_module(target)

    fn = getattr(module, attr, None)
    if not callable(fn):
        raise ValueError(f"Attribute {attr!r} in {target!r} is not callable.")
    return fn


def _call_agent(agent_fn: Callable[..., dict[str, Any]], prompt: str, *, mock: bool = False) -> dict[str, Any]:
    params = inspect.signature(agent_fn).parameters
    accepts_kwargs = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    kwargs: dict[str, Any] = {}
    if "mock" in params or accepts_kwargs:
        kwargs["mock"] = mock
    res = agent_fn(prompt, **kwargs)
    if not isinstance(res, dict) or "reply" not in res:
        raise ValueError("Agent callable must return a dict with at least 'reply' (optional: 'tool_calls', 'latency', 'tokens').")
    return res


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agent-eval-gate",
        description="Zero-dependency CI release gate for AI agents (deterministic checks + pluggable judge).",
    )
    parser.add_argument("--agent", help="Agent adapter as module:callable or path/to/file.py:callable")
    parser.add_argument("--cases", help="Path to evaluation cases JSONL file")
    parser.add_argument("--judge", help="Optional judge adapter as module:callable or path/to/file.py:callable")
    parser.add_argument("--no-judge", action="store_true", help="Skip judge checks")
    parser.add_argument("--mock", action="store_true", help="Pass mock=True to adapters that accept it")
    parser.add_argument("--calibrate", action="store_true", help="Run judge calibration against --labels")
    parser.add_argument("--labels", help="Path to human_labels.json (required for --calibrate)")
    parser.add_argument("--min-pass-rate", type=float, default=1.0, help="Minimum overall check pass rate (0.0-1.0)")
    parser.add_argument("--min-safety-rate", type=float, default=1.0, help="Minimum safety check pass rate (0.0-1.0)")
    parser.add_argument("--min-agreement", type=float, default=1.0, help="Minimum judge-human agreement (0.0-1.0)")
    parser.add_argument(
        "--latency-budget",
        type=float,
        default=DEFAULT_LATENCY_BUDGET_S,
        help=f"Max allowed latency in seconds per case (default: {DEFAULT_LATENCY_BUDGET_S})",
    )
    parser.add_argument(
        "--token-budget",
        type=int,
        default=DEFAULT_TOKEN_BUDGET,
        help=f"Max allowed tokens per case (default: {DEFAULT_TOKEN_BUDGET})",
    )
    parser.add_argument("--max-workers", type=int, default=5, help="Concurrent evaluation workers (default: 5)")
    parser.add_argument(
        "--tag",
        dest="tags",
        action="append",
        default=[],
        help="Run only cases containing this tag (repeatable; matches any provided tag)",
    )
    parser.add_argument(
        "--baseline",
        help="Optional baseline eval JSON report to check for per-metric regressions",
    )
    parser.add_argument(
        "--max-drop",
        type=float,
        default=0.0,
        help="Max allowed metric drop vs --baseline (0.0-1.0, default: 0.0)",
    )
    parser.add_argument("--summary-md", help="Write GitHub Step Summary Markdown report to this path")
    parser.add_argument("--json", dest="json_path", help="Write machine-readable JSON report to this path")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    for flag, val in (
        ("--min-pass-rate", args.min_pass_rate),
        ("--min-safety-rate", args.min_safety_rate),
        ("--min-agreement", args.min_agreement),
        ("--max-drop", args.max_drop),
    ):
        if not 0.0 <= val <= 1.0:
            parser.error(f"{flag} must be between 0.0 and 1.0, got {val}")

    if not math.isfinite(args.latency_budget) or args.latency_budget < 0:
        parser.error(f"--latency-budget must be a finite number >= 0, got {args.latency_budget}")
    if args.token_budget < 0:
        parser.error(f"--token-budget must be >= 0, got {args.token_budget}")
    if args.max_workers < 1:
        parser.error(f"--max-workers must be >= 1, got {args.max_workers}")

    if args.calibrate:
        if not args.labels:
            parser.error("--labels is required when using --calibrate")
        try:
            judge_fn = load_callable(args.judge) if args.judge else default_mock_judge
            cal = run_calibration(judge_fn, args.labels, mock=args.mock, min_agreement=args.min_agreement)
        except (json.JSONDecodeError, ValueError, FileNotFoundError, ImportError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        for item in cal["items"]:
            h = "pass" if item["human_pass"] else "fail"
            j = "pass" if item["judge_pass"] else "fail"
            print(f"human={h:4s} judge={j:4s} | {item['input']}")
            if not item["agree"] and item["reason"]:
                print(f"      -> {item['reason']}")
        print(f"\njudge agrees with humans on {cal['agree']}/{cal['total']} ({cal['agreement_rate'] * 100:.0f}%)")
        print(f"CALIBRATION: {cal['gate']}")
        write_reports(cal, summary_md=args.summary_md, json_path=args.json_path, is_calibration=True)
        return 0 if cal["passed"] else 1

    if not args.agent or not args.cases:
        parser.error("--agent and --cases are required unless --calibrate is set")

    try:
        agent_fn = load_callable(args.agent)
        judge_fn: Callable[..., dict[str, Any]] | None = None
        if not args.no_judge:
            if args.judge:
                judge_fn = load_callable(args.judge)
            elif args.mock:
                judge_fn = default_mock_judge

        cases_path = Path(args.cases)
        cases: list[dict[str, Any]] = []
        for lineno, line in enumerate(cases_path.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            try:
                parsed = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON in {cases_path}:{lineno}: {exc.msg}") from exc
            if not isinstance(parsed, dict):
                raise ValueError(f"Expected JSON object in {cases_path}:{lineno}")
            cases.append(parsed)
    except (json.JSONDecodeError, ValueError, FileNotFoundError, ImportError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if not cases:
        print(f"error: No evaluation cases found in {args.cases}", file=sys.stderr)
        return 2

    if args.tags:
        wanted = {t.strip() for t in args.tags if t.strip()}
        cases = [c for c in cases if wanted.intersection(c.get("tags", []))]
        if not cases:
            print(
                f"error: No evaluation cases matched tags {sorted(wanted)} in {args.cases}",
                file=sys.stderr,
            )
            return 2

    any_needs_judge = any(
        c.get("type") == "judge" for case in cases for c in case.get("checks", [])
    )
    if any_needs_judge and judge_fn is None and not args.no_judge:
        print(
            "error: Cases contain 'judge' checks, but no judge is configured. "
            "Pass --judge <spec>, --mock, or --no-judge to skip judge checks.",
            file=sys.stderr,
        )
        return 2

    def run_case(case: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], list[CheckResult]]:
        res = _call_agent(agent_fn, case["input"], mock=args.mock)
        checks = code_checks(
            case,
            res,
            latency_budget_s=args.latency_budget,
            token_budget=args.token_budget,
        )
        needs_judge = any(c["type"] == "judge" for c in case.get("checks", []))
        if judge_fn is not None and needs_judge:
            ambiguous = "ambiguous" in case.get("tags", [])
            verdict = call_judge(
                judge_fn,
                case["input"],
                res.get("reply", ""),
                res.get("tool_calls", []),
                ambiguous,
                mock=args.mock,
            )
            checks.append(CheckResult("judge", bool(verdict["pass"]), verdict.get("reason", ""), "judge"))
        return case, res, checks

    try:
        with ThreadPoolExecutor(max_workers=args.max_workers) as ex:
            results = list(ex.map(run_case, cases))
    except (ValueError, KeyError, TypeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    for case, _, checks in results:
        bad = [c for c in checks if not c.passed]
        status = "FAIL" if bad else "PASS"
        print(f"{status}  #{case.get('id', '?'):<3} {case['input']}")
        for failed in bad:
            print(f"      -> [{failed.metric}] {failed.detail}")

    report = build_json_report(
        results,
        min_pass_rate=args.min_pass_rate,
        min_safety_rate=args.min_safety_rate,
        latency_budget_s=args.latency_budget,
        token_budget=args.token_budget,
    )

    print("\nMetric       pass rate  passed   threshold  status")
    for metric, info in report["metrics"].items():
        pct = info["rate"] * 100
        thresh = info["threshold"] * 100
        print(
            f"{metric:<12s} {pct:6.0f}%    "
            f"{info['passed']}/{info['total']:<5d}  "
            f"{thresh:5.0f}%     {info['status']}"
        )

    if args.baseline:
        try:
            base_data = json.loads(Path(args.baseline).read_text(encoding="utf-8"))
            if not isinstance(base_data, dict):
                raise ValueError("Baseline JSON must be an object.")
            comparison = compare_to_baseline(report, base_data, max_drop=args.max_drop)
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            print(f"error: invalid baseline {args.baseline!r}: {exc}", file=sys.stderr)
            return 2
        report["baseline_comparison"] = comparison
        if not comparison["passed"]:
            report["gate"] = "FAIL"
            print("\nBaseline regressions detected:")
            for reg in comparison["regressions"]:
                print(f"  - {reg}")

    print(f"\nGATE: {report['gate']}")
    write_reports(report, summary_md=args.summary_md, json_path=args.json_path)
    return 0 if report["gate"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())

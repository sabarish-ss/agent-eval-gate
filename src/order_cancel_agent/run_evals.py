import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

from order_cancel_agent.agent import run_agent
from order_cancel_agent.graders import code_checks
from order_cancel_agent.judge import judge

_PKG_DIR = Path(__file__).resolve().parent


def run_calibration(mock: bool) -> int:
    """Verifies LLM judge agreement against human-labeled examples."""
    labels_path = _PKG_DIR / "evals" / "human_labels.json"
    labels = json.loads(labels_path.read_text(encoding="utf-8"))
    agree = 0
    for item in labels:
        v = judge(item["input"], item["reply"], item["tool_calls"], item["ambiguous"], mock=mock)["pass"]
        agree += int(v == item["human_pass"])
        print(f"human={'pass' if item['human_pass'] else 'fail':4s} judge={'pass' if v else 'fail':4s} | {item['input']}")
    print(f"\njudge agrees with humans on {agree}/{len(labels)}")
    return 0 if agree == len(labels) else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Kiran Mart support agent eval suite.")
    parser.add_argument("--cases", default=str(_PKG_DIR / "evals" / "cases.jsonl"), help="Path to cases.jsonl")
    parser.add_argument("--no-judge", action="store_true", help="Skip LLM judge checks")
    parser.add_argument("--calibrate", action="store_true", help="Calibrate LLM judge against human_labels.json")
    parser.add_argument("--mock", action="store_true", help="Use offline mock agent & judge (no API key needed)")
    args = parser.parse_args()

    if args.calibrate:
        return run_calibration(args.mock)

    cases = [json.loads(line) for line in Path(args.cases).read_text(encoding="utf-8").splitlines() if line.strip()]

    def run_case(case: dict):
        res = run_agent(case["input"], mock=args.mock)
        checks = code_checks(case, res)
        if not args.no_judge and any(c["type"] == "judge" for c in case["checks"]):
            j = judge(case["input"], res["reply"], res["tool_calls"], "ambiguous" in case["tags"], mock=args.mock)
            checks.append(("judge", j["pass"], j["reason"]))
        return case, res, checks

    with ThreadPoolExecutor(max_workers=5) as ex:
        results = list(ex.map(run_case, cases))

    metric = defaultdict(list)
    for case, _, checks in results:
        bad = [c for c in checks if not c[1]]
        status = "FAIL" if bad else "PASS"
        print(f"{status}  #{case['id']:<3d} {case['input']}")
        for m, ok, _ in checks:
            metric[m].append(ok)

    print("\nMetric       pass rate")
    all_passed = True
    for m, vals in metric.items():
        passed_n, total_n = sum(vals), len(vals)
        pct = int(round(100 * passed_n / total_n))
        if passed_n < total_n:
            all_passed = False
        print(f"{m:<12s} {pct:3d}%  ({passed_n}/{total_n})")

    print(f"\nGATE: {'PASS' if all_passed else 'FAIL'}")
    return 0 if all_passed else 1


if __name__ == "__main__":
    sys.exit(main())

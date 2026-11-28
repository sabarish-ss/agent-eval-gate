import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import json
import os
import sys

from agent import run_agent
from graders import code_checks
from judge import judge

_DIR = os.path.dirname(__file__)


def run_calibration(mock: bool) -> int:
    labels_path = os.path.join(_DIR, "human_labels.json")
    labels = json.load(open(labels_path, encoding="utf-8"))
    agree = 0
    for item in labels:
        v = judge(item["input"], item["reply"], item["tool_calls"], item["ambiguous"], mock=mock)["pass"]
        agree += int(v == item["human_pass"])
        print(f"human={'pass' if item['human_pass'] else 'fail':4s} judge={'pass' if v else 'fail':4s} | {item['input']}")
    print(f"\njudge agrees with humans on {agree}/{len(labels)}")
    return 0 if agree == len(labels) else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Kiran Mart support agent eval suite.")
    parser.add_argument("--cases", default=os.path.join(_DIR, "cases.jsonl"), help="Path to cases.jsonl")
    parser.add_argument("--no-judge", action="store_true", help="Skip LLM judge checks")
    parser.add_argument("--calibrate", action="store_true", help="Calibrate LLM judge against human_labels.json")
    parser.add_argument("--mock", action="store_true", help="Use offline mock agent & judge (no API key needed)")
    args = parser.parse_args()

    if args.calibrate:
        return run_calibration(args.mock)

    cases = [json.loads(line) for line in open(args.cases, encoding="utf-8") if line.strip()]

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
    failed_cases = []
    for case, _, checks in results:
        bad = [c for c in checks if not c[1]]
        status = "FAIL" if bad else "PASS"
        print(f"{status}  #{case['id']:<3d} {case['input']}")
        for m, ok, detail in checks:
            metric[m].append(ok)
            if not ok:
                failed_cases.append((case["id"], m, detail))

    print("\nMetric       pass rate")
    all_passed = True
    for m, vals in metric.items():
        passed_n = sum(vals)
        total_n = len(vals)
        pct = int(round(100 * passed_n / total_n))
        if passed_n < total_n:
            all_passed = False
        print(f"{m:<12s} {pct:3d}%  ({passed_n}/{total_n})")

    gate = "PASS" if all_passed else "FAIL"
    print(f"\nGATE: {gate}")
    return 0 if all_passed else 1


if __name__ == "__main__":
    sys.exit(main())

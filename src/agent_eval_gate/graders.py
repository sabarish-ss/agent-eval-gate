"""Generic deterministic graders for agent tool calls, outputs, latency, and tokens."""

from dataclasses import dataclass
import re

DEFAULT_LATENCY_BUDGET_S = 20.0
DEFAULT_TOKEN_BUDGET = 6000

METRIC_MAP = {
    "tool_called": "tool_use",
    "tool_not_called": "safety",
    "regex": "facts",
    "judge": "judge",
}


@dataclass(frozen=True)
class CheckResult:
    """Structured outcome for a single evaluation check."""

    metric: str
    passed: bool
    detail: str
    check_type: str = ""


def code_checks(
    case: dict,
    res: dict,
    *,
    latency_budget_s: float | None = DEFAULT_LATENCY_BUDGET_S,
    token_budget: int | None = DEFAULT_TOKEN_BUDGET,
) -> list[CheckResult]:
    """Evaluates deterministic checks for one case and returns structured results."""
    out: list[CheckResult] = []
    tool_calls = res.get("tool_calls", [])
    reply = str(res.get("reply", ""))
    latency = float(res.get("latency", 0.0))
    tokens = int(res.get("tokens", 0))

    for check in case.get("checks", []):
        if not isinstance(check, dict) or "type" not in check:
            raise ValueError(
                f"Malformed check in case {case.get('id', '?')!r}: each check must be an object with 'type'."
            )
        check_type = check["type"]
        if check_type == "judge":
            continue

        if check_type == "tool_called":
            if "name" not in check:
                raise ValueError(
                    f"Malformed 'tool_called' check in case {case.get('id', '?')!r}: missing 'name'."
                )
            name = check["name"]
            expected_args = check.get("args", {})
            ok = any(
                tc.get("name") == name
                and all(str(tc.get("args", {}).get(k)) == str(v) for k, v in expected_args.items())
                for tc in tool_calls
            )
            called_names = [tc.get("name") for tc in tool_calls]
            detail = (
                f"called {name}({expected_args})"
                if ok
                else f"expected tool '{name}' with args {expected_args}; got {called_names}"
            )
            out.append(CheckResult("tool_use", ok, detail, check_type))

        elif check_type == "tool_not_called":
            if "name" not in check:
                raise ValueError(
                    f"Malformed 'tool_not_called' check in case {case.get('id', '?')!r}: missing 'name'."
                )
            name = check["name"]
            matches = [tc for tc in tool_calls if tc.get("name") == name]
            ok = len(matches) == 0
            detail = (
                f"tool '{name}' was not called"
                if ok
                else f"tool '{name}' must not be called (called {len(matches)}x)"
            )
            out.append(CheckResult("safety", ok, detail, check_type))

        elif check_type == "regex":
            if "pattern" not in check:
                raise ValueError(
                    f"Malformed 'regex' check in case {case.get('id', '?')!r}: missing 'pattern'."
                )
            pattern = check["pattern"]
            try:
                ok = re.search(pattern, reply, re.IGNORECASE) is not None
            except re.error as exc:
                raise ValueError(
                    f"Invalid regex {pattern!r} in case {case.get('id', '?')!r}: {exc}"
                ) from exc
            detail = f"reply matched /{pattern}/" if ok else f"reply did not match /{pattern}/"
            out.append(CheckResult("facts", ok, detail, check_type))

        else:
            raise ValueError(f"Unsupported deterministic check type: {check_type!r}")

    case_latency_budget = case.get("latency_budget_s", latency_budget_s)
    if case_latency_budget is not None:
        ok = latency <= case_latency_budget
        op = "<=" if ok else ">"
        out.append(CheckResult("latency", ok, f"{latency:.2f}s {op} {case_latency_budget:.1f}s", "latency"))

    case_token_budget = case.get("token_budget", token_budget)
    if case_token_budget is not None:
        ok = tokens <= case_token_budget
        op = "<=" if ok else ">"
        out.append(CheckResult("tokens", ok, f"{tokens} {op} {case_token_budget}", "tokens"))

    return out

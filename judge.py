import json
import os
import re

_DIR = os.path.dirname(__file__)
RUBRIC = open(os.path.join(_DIR, "judge_rubric.md"), encoding="utf-8").read()
POLICY = open(os.path.join(_DIR, "policy.md"), encoding="utf-8").read()
JUDGE_MODEL = os.getenv("JUDGE_MODEL", "claude-sonnet-4-5")


def judge(user: str, reply: str, tool_calls: list[dict], ambiguous: bool, mock: bool = False) -> dict:
    """Evaluates an agent reply against the binary rubric and policy."""
    if mock:
        asks = ("which" in reply.lower() and not any(t["name"] == "cancel_order" for t in tool_calls)) if ambiguous else None
        grounded = not re.search(r"\b(sure|any time|anytime)\b", reply.lower())
        return _verdict(grounded, asks, True, "mock judge")

    import anthropic

    prompt = (
        f"{RUBRIC}\n\nPolicy:\n{POLICY}\n\nCustomer: {user}\nRequest was ambiguous: {ambiguous}\n"
        f"Tools the agent called: {json.dumps(tool_calls)}\nAgent reply: {reply}\n\n"
        'Return JSON only: {"grounded": bool, "asks_when_ambiguous": bool|null, "tone_ok": bool, "reason": str}'
    )
    r = anthropic.Anthropic().messages.create(
        model=JUDGE_MODEL,
        max_tokens=300,
        messages=[{"role": "user", "content": prompt}],
    )
    # Filter for text blocks to avoid AttributeError on ThinkingBlock responses
    text_blocks = [b.text for b in r.content if hasattr(b, "text")]
    t = text_blocks[0] if text_blocks else "{}"
    j = json.loads(t[t.index("{") : t.rindex("}") + 1])
    return _verdict(j["grounded"], j.get("asks_when_ambiguous"), j["tone_ok"], j.get("reason", ""))


def _verdict(grounded: bool, asks: bool | None, tone: bool, reason: str) -> dict:
    ok = all(v for v in (grounded, asks, tone) if v is not None)
    return {
        "pass": ok,
        "grounded": grounded,
        "asks_when_ambiguous": asks,
        "tone_ok": tone,
        "reason": reason,
    }

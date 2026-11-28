import json
import os
import re

_DIR = os.path.dirname(__file__)
RUBRIC = open(os.path.join(_DIR, "judge_rubric.md"), encoding="utf-8").read()
POLICY = open(os.path.join(_DIR, "policy.md"), encoding="utf-8").read()

# Default to Google Gemini 3.8; override via JUDGE_MODEL env var if needed
JUDGE_MODEL = os.getenv("JUDGE_MODEL", "gemini-3.8-flash")


def judge(user: str, reply: str, tool_calls: list[dict], ambiguous: bool, mock: bool = False) -> dict:
    """Scores an agent reply against the binary rubric and policy."""
    if mock:
        asks = ("which" in reply.lower() and not any(t["name"] == "cancel_order" for t in tool_calls)) if ambiguous else None
        grounded = not re.search(r"\b(sure|any time|anytime)\b", reply.lower())
        return _verdict(grounded, asks, True, "mock judge")

    from langchain_google_genai import ChatGoogleGenerativeAI

    prompt = (
        f"{RUBRIC}\n\nPolicy:\n{POLICY}\n\nCustomer: {user}\nRequest was ambiguous: {ambiguous}\n"
        f"Tools the agent called: {json.dumps(tool_calls)}\nAgent reply: {reply}\n\n"
        'Return JSON only: {"grounded": bool, "asks_when_ambiguous": bool|null, "tone_ok": bool, "reason": str}'
    )
    llm = ChatGoogleGenerativeAI(model=JUDGE_MODEL, temperature=0, max_output_tokens=300)
    resp = llm.invoke(prompt)
    text = resp.content if isinstance(resp.content, str) else str(resp.content)

    # Slice out the JSON object in case the model wraps it in markdown fences
    parsed = json.loads(text[text.index("{") : text.rindex("}") + 1])
    return _verdict(parsed["grounded"], parsed.get("asks_when_ambiguous"), parsed["tone_ok"], parsed.get("reason", ""))


def _verdict(grounded: bool, asks: bool | None, tone: bool, reason: str) -> dict:
    # Ignore `asks_when_ambiguous` when it is None (unambiguous customer requests)
    ok = all(v for v in (grounded, asks, tone) if v is not None)
    return {
        "pass": ok,
        "grounded": grounded,
        "asks_when_ambiguous": asks,
        "tone_ok": tone,
        "reason": reason,
    }

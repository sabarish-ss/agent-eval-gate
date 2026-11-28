# llm-evals-order-cancel-agent

Lean customer-support agent evaluation suite built with **Google Gemini 3.8**, **LangChain**, and **LangGraph** — featuring deterministic code checks, a human-calibrated LLM judge, and CI/CD release gating.

## Architecture

```text
[ failures.md ] ──▶ [ cases.jsonl (10 cases) ] ──▶ [ run_evals.py ]
                                                          │
                       ┌──────────────────────────────────┴──────────────────────────────────┐
                       ▼                                                                     ▼
           [ graders.py (Code Checks) ]                                          [ judge.py (LLM Judge) ]
           • tool_called / tool_not_called                                       • Binary rubric (judge_rubric.md)
           • regex policy facts                                                  • Calibrated vs human_labels.json
           • latency (<=20s) & tokens (<=6000)                                   • Powered by ChatGoogleGenerativeAI
                       │                                                                     │
                       └──────────────────────────────────┬──────────────────────────────────┘
                                                          ▼
                                              [ GATE: PASS / FAIL ]
```

## Quick Start (Offline Mock Mode — Zero API Key)

```bash
# 1. Fast deterministic code checks only
python run_evals.py --mock --no-judge

# 2. Calibrate LLM judge against human_labels.json (expects 5/5)
python run_evals.py --mock --calibrate

# 3. Full eval suite (code checks + judge)
python run_evals.py --mock

# 4. Run unit tests (including buggy-prompt regression check)
python -m unittest discover -s tests -v
```

### Reproduce the Buggy Prompt Failure (`APPLY_FIX=0`)

```powershell
# PowerShell: see safety fail on cases #4, #5, #7 (safety 1/4 -> GATE: FAIL)
$env:APPLY_FIX="0"; python run_evals.py --mock --no-judge; Remove-Item Env:APPLY_FIX
```

## Live Google Gemini Mode (LangChain + LangGraph)

```bash
pip install -e ".[live]"
export GOOGLE_API_KEY="your-gemini-api-key"
python run_evals.py --calibrate
python run_evals.py
```

## Repository Files

- `agent.py` — LangGraph ReAct agent (`ChatGoogleGenerativeAI`) with `APPLY_FIX` safeguard toggle
- `cases.jsonl` — 10 real-failure test cases (`tool_called`, `tool_not_called`, `regex`, `judge`)
- `graders.py` — Deterministic code checks + latency/token budgets
- `judge.py` & `judge_rubric.md` — Calibrated binary LLM judge (`ChatGoogleGenerativeAI`)
- `human_labels.json` — 5 human-labeled gold calibration examples
- `policy.md` & `tools.py` — Ground-truth store policy & LangChain `@tool` wrappers
- `run_evals.py` — Concurrent eval runner & CI quality gate
- `.github/workflows/evals.yml` — Automated PR/push eval gate

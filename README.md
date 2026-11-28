# llm-evals-order-cancel-agent

**Run the eval suite right now (`< 1 min`, zero API key):**
```powershell
$env:PYTHONPATH="src"; python -m order_cancel_agent.run_evals --mock
```
Expected result: `10/10 PASS` and `GATE: PASS`.

---

## Repo Structure (`src/` Layout)

```text
├── .github/workflows/evals.yml                 # CI quality gate on every PR/push
├── requirements.txt                            # GCP Vertex AI + Gemini + LangChain + LangGraph deps
├── pyproject.toml                              # Package metadata (src/ discovery)
├── tutorial.md                                 # Step-by-step ADHD-friendly evals guide
├── tests/
│   └── test_evals.py                           # Offline unit + regression tests
└── src/
    └── order_cancel_agent/
        ├── llm.py                              # Gemini factory (GCP Vertex AI or Gemini API)
        ├── tools.py                            # Isolated Store + LangChain @tool wrappers
        ├── agent.py                            # LangGraph ReAct agent + APPLY_FIX toggle
        ├── graders.py                          # Deterministic code checks + latency/token budgets
        ├── judge.py                            # Binary LLM judge + mock mode
        ├── run_evals.py                        # Concurrent runner + CI pass/fail gate
        ├── prompts/
        │   ├── policy.md                       # Ground-truth store policy
        │   └── judge_rubric.md                 # Binary true/false/null rubric
        └── evals/
            ├── failures.md                     # 10 real production failure tickets
            ├── cases.jsonl                     # 10 structured eval cases
            └── human_labels.json               # 5 human-labeled calibration examples
```

---

## 3 Commands to Verify Everything (`~2 min`)

1. **Calibrate the LLM judge (`5/5` human agreement):**
   ```powershell
   $env:PYTHONPATH="src"; python -m order_cancel_agent.run_evals --mock --calibrate
   ```
2. **Reproduce the buggy prompt (`APPLY_FIX=0` $\to$ `GATE: FAIL`):**
   ```powershell
   $env:PYTHONPATH="src"; $env:APPLY_FIX="0"; python -m order_cancel_agent.run_evals --mock --no-judge; Remove-Item Env:APPLY_FIX
   ```
3. **Run unit tests (`5/5` OK):**
   ```powershell
   python -m unittest discover -s tests -v
   ```

---

## Run Live on Google Gemini or GCP Vertex AI (`~3 min`)

1. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```
2. **Pick your backend:**
   - **Google Gemini API:**
     ```bash
     export GOOGLE_API_KEY="your-gemini-api-key"
     ```
   - **GCP Vertex AI:**
     ```bash
     export USE_VERTEX_AI=1
     export GOOGLE_CLOUD_PROJECT="your-gcp-project-id"
     export GOOGLE_CLOUD_LOCATION="us-central1"
     ```
3. **Run live calibration & evals:**
   ```bash
   PYTHONPATH=src python -m order_cancel_agent.run_evals --calibrate
   PYTHONPATH=src python -m order_cancel_agent.run_evals
   ```

**Next action (`< 2 min`):** Open [`tutorial.md`](./tutorial.md) to walk through how each grader and guardrail works.

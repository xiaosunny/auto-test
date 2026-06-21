# Summarize Run Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a CLI that prints a compact, CI-friendly summary for an existing run directory.

**Architecture:** Create `tools/summarize_run.py` as a read-only JSON summarizer. It reads `phases.json`, `run_summary.json`, optional `precheck.json`, and known artifact paths under `output/runs/<run_id>` or `--run-dir`.

**Tech Stack:** Python standard library argparse/json/pathlib, pytest.

---

### Task 1: Summary CLI Tests

**Files:**
- Create: `tests/unit/test_summarize_run.py`
- Create: `tools/summarize_run.py`

- [ ] **Step 1: Write failing tests**

Add tests proving:
- passed runs print status, phases, suite counts, and artifact paths;
- failed runs print failed phases and failed case details;
- missing run directories return non-zero with a useful error.

- [ ] **Step 2: Run focused tests to verify RED**

```bash
pytest -q tests/unit/test_summarize_run.py
```

Expected: FAIL because `tools/summarize_run.py` does not exist.

- [ ] **Step 3: Implement minimal summarizer**

Support:

```bash
python3 tools/summarize_run.py --run-id <run_id>
python3 tools/summarize_run.py --run-dir output/runs/<run_id>
```

Print sections for `phases`, `suite`, `failures`, and `artifacts`.

- [ ] **Step 4: Run focused tests to verify GREEN**

```bash
pytest -q tests/unit/test_summarize_run.py
```

Expected: PASS.

### Task 2: Documentation And Verification

**Files:**
- Modify: `README.md`
- Modify: `docs/ci/jenkins-pipeline.md`

- [ ] **Step 1: Add summary command docs**

Document:

```bash
python3 tools/summarize_run.py --run-id <run_id>
```

and suggest calling it in CI logs after `tools/run_ci_suite.py`.

- [ ] **Step 2: Run full tests**

```bash
pytest -q
```

Expected: all tests pass.

- [ ] **Step 3: Validate against a real run artifact**

```bash
python3 tools/summarize_run.py --run-id real-suite-validate-config-smoke-20260526
```

Expected: prints passed phases, `7` cases, `0` failures, and the report path.

### Self-Review

- The tool is read-only and does not touch remote hosts.
- The output is plain text for terminal and CI logs.
- Git steps are omitted because the user asked to ignore git items.

# One-Command Suite With Report Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a single command that runs a real configured suite, performs post-suite health-only validation, and generates an Allure HTML report.

**Architecture:** Keep `tools/run_matrix.py` as the real execution engine and `tools/generate_allure_report.py` as the report renderer. Add `tools/run_suite_with_report.py` as a thin orchestration CLI that invokes those tools, reads summaries, prints a concise final status, and returns a non-zero exit code if any stage fails.

**Tech Stack:** Python standard library argparse/json/subprocess/pathlib/time, existing run summaries, pytest.

---

## File Structure And Responsibilities

- Create `tools/run_suite_with_report.py`: one-command orchestration CLI.
- Create `tests/unit/test_run_suite_with_report.py`: verifies command order, failure semantics, and report-failure handling.
- Update `docs/superpowers/reports/2026-05-26-real-cache-validation.md`: record real smoke evidence.

## Task 1: Runner CLI

- [x] **Step 1: Write failing tests**

Add tests proving the tool runs main suite, health-only, and report generation in
order, and still runs health-only/report if the main suite fails.

- [x] **Step 2: Implement runner**

Create `tools/run_suite_with_report.py` with `--controller`, `--cluster`,
`--scenarios`, `--suite`, `--run-id`, `--health-run-id`,
`--skip-health-only`, and `--skip-report`.

- [x] **Step 3: Add report failure behavior**

Add a test and implementation so report generation failures return exit code 1
without raising a Python traceback for missing `index.html`.

- [x] **Step 4: Run focused tests**

```bash
pytest -q tests/unit/test_run_suite_with_report.py
```

Expected: pass.

## Task 2: Verification

- [x] **Step 1: Run real smoke one-command flow**

```bash
python3 tools/run_suite_with_report.py --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --scenarios config/scenarios.yaml --suite smoke --run-id real-suite-with-report-smoke-20260526
```

Expected: suite status passed, health-only status passed, and Allure report path
printed.

- [x] **Step 2: Verify artifacts**

Check:

```text
output/runs/real-suite-with-report-smoke-20260526/run_summary.json
output/runs/real-suite-with-report-smoke-20260526-health-only/run_summary.json
output/runs/real-suite-with-report-smoke-20260526/allure-report/index.html
```

- [x] **Step 3: Run full unit suite**

```bash
pytest -q
```

Result: `102 passed in 2.29s`.

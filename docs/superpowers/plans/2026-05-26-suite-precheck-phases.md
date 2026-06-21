# Suite Precheck Phases Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `tools/run_suite_with_report.py` the standard audited suite pipeline by adding an environment precheck phase and a `phases.json` artifact.

**Architecture:** Keep `tools/run_matrix.py` as the execution engine and `tools/precheck_env.py` as the precheck implementation. Extend `tools/run_suite_with_report.py` as the orchestrator that runs phases in order, writes phase evidence under the main run directory, and stops before real test execution when precheck fails.

**Tech Stack:** Python standard library, pytest, existing YAML config loaders, existing CLI subprocess boundaries.

---

### Task 1: Precheck Phase

**Files:**
- Modify: `tests/unit/test_run_suite_with_report.py`
- Modify: `tools/run_suite_with_report.py`

- [ ] **Step 1: Write the failing test**

Add a test proving `run_suite_with_report.py` runs `tools/precheck_env.py` before `tools/run_matrix.py`, writes `precheck.json`, and records all phases in `phases.json`.

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
pytest -q tests/unit/test_run_suite_with_report.py::test_run_suite_with_report_runs_precheck_before_suite_and_writes_phases
```

Expected: FAIL because the precheck command and `phases.json` are not implemented.

- [ ] **Step 3: Write minimal implementation**

Add a precheck subprocess before the suite subprocess:

```text
python tools/precheck_env.py --controller <controller> --cluster <cluster> --json-output output/runs/<run_id>/precheck.json
```

Record phase entries for `precheck`, `suite`, `health-only`, and `allure-report`.

- [ ] **Step 4: Run test to verify it passes**

Run the same focused pytest command and expect PASS.

### Task 2: Precheck Failure Semantics

**Files:**
- Modify: `tests/unit/test_run_suite_with_report.py`
- Modify: `tools/run_suite_with_report.py`

- [ ] **Step 1: Write the failing test**

Add a test proving precheck failure returns non-zero, skips suite/health/report, and still writes `phases.json`.

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
pytest -q tests/unit/test_run_suite_with_report.py::test_run_suite_with_report_stops_when_precheck_fails
```

Expected: FAIL because precheck failure is not currently modeled.

- [ ] **Step 3: Write minimal implementation**

When precheck return code is non-zero, print `precheck status: failed`, write `phases.json`, and return `1`.

- [ ] **Step 4: Run test to verify it passes**

Run the focused test and expect PASS.

### Task 3: Regression Verification

**Files:**
- Modify: `tests/unit/test_run_suite_with_report.py`
- Modify: `tools/run_suite_with_report.py`

- [ ] **Step 1: Run focused suite**

```bash
pytest -q tests/unit/test_run_suite_with_report.py
```

Expected: all `run_suite_with_report` tests pass.

- [ ] **Step 2: Run full unit suite**

```bash
pytest -q
```

Expected: all unit tests pass.

- [ ] **Step 3: Run real smoke pipeline**

```bash
python3 tools/run_suite_with_report.py --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --scenarios config/scenarios.yaml --suite smoke --run-id real-suite-precheck-phases-smoke-20260526
```

Expected: precheck, suite, health-only, and Allure report phases pass. `output/runs/real-suite-precheck-phases-smoke-20260526/phases.json` and `precheck.json` exist.

### Self-Review

- Scope is limited to the one-command suite pipeline.
- Existing tool boundaries are preserved.
- No placeholder tasks remain.
- Git commit steps are intentionally omitted because the user asked to ignore git items.

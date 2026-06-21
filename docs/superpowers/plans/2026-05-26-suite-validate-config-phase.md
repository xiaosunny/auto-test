# Suite Validate Config Phase Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add local static config validation as the first phase of `tools/run_suite_with_report.py`.

**Architecture:** Keep `tools/validate_config.py` as the validation implementation and call it from the one-command suite orchestrator before `precheck_env.py`. Record the phase in `phases.json`; on validation failure, stop before any remote precheck or real suite work.

**Tech Stack:** Python standard library subprocess orchestration, existing pytest unit tests, existing JSON phase artifact.

---

### Task 1: Validate Config Phase

**Files:**
- Modify: `tests/unit/test_run_suite_with_report.py`
- Modify: `tools/run_suite_with_report.py`

- [ ] **Step 1: Write failing tests**

Add tests proving:
- `tools/validate_config.py` runs before `tools/precheck_env.py`;
- `phases.json` records `validate-config` first;
- validation failure returns non-zero and skips `precheck`, `suite`, `health-only`, and `allure-report`.

- [ ] **Step 2: Run focused tests to verify RED**

```bash
pytest -q tests/unit/test_run_suite_with_report.py::test_run_suite_with_report_runs_validate_config_before_precheck_and_writes_phases tests/unit/test_run_suite_with_report.py::test_run_suite_with_report_stops_when_validate_config_fails
```

Expected: FAIL because `run_suite_with_report.py` does not call `validate_config.py`.

- [ ] **Step 3: Implement minimal code**

Add `--skip-validate-config`, run:

```text
python tools/validate_config.py --controller <controller> --cluster <cluster> --scenarios <scenarios>
```

before precheck, record `validate-config` in `phases.json`, and return `1` immediately on failure.

- [ ] **Step 4: Run focused tests to verify GREEN**

```bash
pytest -q tests/unit/test_run_suite_with_report.py
```

Expected: PASS.

### Task 2: Documentation And Verification

**Files:**
- Modify: `README.md`

- [ ] **Step 1: Update README**

Change the standard pipeline order to:

```text
validate-config -> precheck -> suite -> health-only -> allure-report
```

- [ ] **Step 2: Run full tests**

```bash
pytest -q
```

Expected: all tests pass.

- [ ] **Step 3: Run real smoke pipeline**

```bash
python3 tools/run_suite_with_report.py --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --scenarios config/scenarios.yaml --suite smoke --run-id real-suite-validate-config-smoke-20260526
```

Expected: all phases pass and `phases.json` starts with `validate-config`.

### Self-Review

- The new phase is local-only and runs before remote precheck.
- Existing `--skip-precheck`, `--skip-health-only`, and `--skip-report` semantics remain intact.
- Git steps are omitted because the user asked to ignore git items.

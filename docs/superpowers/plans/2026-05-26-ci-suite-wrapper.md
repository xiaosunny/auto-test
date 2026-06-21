# CI Suite Wrapper Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a CI-friendly wrapper command that invokes the standard suite pipeline with stable run ids and clear artifact paths.

**Architecture:** Create `tools/run_ci_suite.py` as a thin wrapper over `tools/run_suite_with_report.py`. It should assemble arguments, derive a CI run id when one is not supplied, print the expected artifact paths, run the standard pipeline as a subprocess, and propagate the subprocess exit code.

**Tech Stack:** Python standard library argparse/subprocess, existing controller config loader, pytest.

---

### Task 1: CI Wrapper Tests

**Files:**
- Create: `tests/unit/test_run_ci_suite.py`
- Create: `tools/run_ci_suite.py`

- [ ] **Step 1: Write failing tests**

Add tests proving:
- explicit `--run-id` is passed to `tools/run_suite_with_report.py`;
- wrapper prints `phases.json`, `run_summary.json`, and `allure-report` artifact paths;
- wrapper derives a stable run id from `BUILD_TAG` when `--run-id` is omitted;
- wrapper propagates the subprocess return code.

- [ ] **Step 2: Run focused tests to verify RED**

```bash
pytest -q tests/unit/test_run_ci_suite.py
```

Expected: FAIL because `tools/run_ci_suite.py` does not exist.

- [ ] **Step 3: Implement minimal wrapper**

Add `tools/run_ci_suite.py` with `--controller`, `--cluster`, `--scenarios`, `--suite`, `--run-id`, and pass-through skip flags. Use `load_controller()` to resolve output paths.

- [ ] **Step 4: Run focused tests to verify GREEN**

```bash
pytest -q tests/unit/test_run_ci_suite.py
```

Expected: PASS.

### Task 2: Documentation And Verification

**Files:**
- Modify: `README.md`

- [ ] **Step 1: Add CI/Jenkins usage section**

Document:

```bash
python3 tools/run_ci_suite.py --controller ... --cluster ... --scenarios config/scenarios.yaml --suite smoke --run-id "$BUILD_TAG"
```

and list artifact paths under `output/runs/<run_id>/`.

- [ ] **Step 2: Run full tests**

```bash
pytest -q
```

Expected: all tests pass.

- [ ] **Step 3: Run a non-real wrapper check**

Use unit tests and `python3 tools/run_ci_suite.py --help` as the CLI verification. Do not run a real suite unless explicitly requested for this wrapper change.

### Self-Review

- Wrapper stays thin and does not duplicate suite execution logic.
- Existing standard pipeline remains owned by `tools/run_suite_with_report.py`.
- Git steps are omitted because the user asked to ignore git items.

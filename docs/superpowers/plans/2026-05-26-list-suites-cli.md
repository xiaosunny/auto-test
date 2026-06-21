# List Suites CLI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Extend `tools/list_scenarios.py` so users can inspect configured suites and expanded suite membership.

**Architecture:** Keep the existing default behavior that prints scenario names. Add mutually exclusive display modes for `--suites`, `--suite <name>`, and `--scenarios-only`, using the already loaded `ScenariosConfig` from `framework.config.loader`.

**Tech Stack:** Python standard library argparse, existing scenario config loader, pytest.

---

### Task 1: Suite Listing Tests

**Files:**
- Create: `tests/unit/test_list_scenarios.py`
- Modify: `tools/list_scenarios.py`

- [ ] **Step 1: Write failing tests**

Add tests proving:
- default output still lists scenario names;
- `--suites` prints each suite description and expanded scenario list;
- `--suite smoke` prints only that suite;
- unknown suite exits with an argparse error.

- [ ] **Step 2: Run focused tests to verify RED**

```bash
pytest -q tests/unit/test_list_scenarios.py
```

Expected: FAIL because the CLI does not support `--suites` or `--suite`.

- [ ] **Step 3: Implement minimal code**

Add argparse display modes and helper functions to expand `scenarios: "*"` into all configured scenario names.

- [ ] **Step 4: Run focused tests to verify GREEN**

```bash
pytest -q tests/unit/test_list_scenarios.py
```

Expected: PASS.

### Task 2: Documentation And Verification

**Files:**
- Modify: `README.md`

- [ ] **Step 1: Update README examples**

Replace the scenario-only example with suite-aware commands:

```bash
python3 tools/list_scenarios.py --scenarios config/scenarios.yaml --suites
python3 tools/list_scenarios.py --scenarios config/scenarios.yaml --suite smoke
python3 tools/list_scenarios.py --scenarios config/scenarios.yaml --scenarios-only
```

- [ ] **Step 2: Run full tests**

```bash
pytest -q
```

Expected: all tests pass.

- [ ] **Step 3: Run real config CLI checks**

```bash
python3 tools/list_scenarios.py --scenarios config/scenarios.yaml --suites
python3 tools/list_scenarios.py --scenarios config/scenarios.yaml --suite smoke
python3 tools/list_scenarios.py --scenarios config/scenarios.yaml --scenarios-only
```

Expected: suite and scenario output match `config/scenarios.yaml`.

### Self-Review

- Existing default output remains unchanged for scripts that call `tools/list_scenarios.py` without new flags.
- This is a local CLI/read-only change; it does not touch real cluster execution.
- Git steps are omitted because the user asked to ignore git items.

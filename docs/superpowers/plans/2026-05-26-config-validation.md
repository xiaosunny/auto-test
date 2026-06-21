# Config Validation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Upgrade `tools/validate_config.py` from a loader smoke check into a static validator for the standard real-suite pipeline.

**Architecture:** Keep validation local and read-only. Reuse existing config loaders, then add checks for command template presence, testcase file existence, cache scenario compatibility, and required remote path fields without performing SSH access.

**Tech Stack:** Python standard library, existing config dataclasses, pytest.

---

### Task 1: Validation Behavior

**Files:**
- Create: `tests/unit/test_validate_config.py`
- Modify: `tools/validate_config.py`

- [ ] **Step 1: Write failing tests**

Add tests for:
- valid config returns exit code `0`;
- missing command template reports a clear failure;
- missing testcase path reports a clear failure;
- cache scenario without cache nodes reports a clear failure;
- cache scenario with mismatched client/cache group reports a clear failure.

- [ ] **Step 2: Run tests to verify they fail**

```bash
pytest -q tests/unit/test_validate_config.py
```

Expected: FAIL because `validate_config.py` has no `validate_config()` function and no failure aggregation.

- [ ] **Step 3: Implement validator**

Add `validate_config(controller_path, cluster_path, scenarios_path, project_root)` returning a list of issue strings. CLI prints `config validation: passed` when empty and `config validation: failed` plus issues when non-empty.

- [ ] **Step 4: Run focused tests**

```bash
pytest -q tests/unit/test_validate_config.py
```

Expected: PASS.

### Task 2: Regression Verification

**Files:**
- Modify: `tools/validate_config.py`
- Create: `tests/unit/test_validate_config.py`

- [ ] **Step 1: Run full unit suite**

```bash
pytest -q
```

Expected: all tests pass.

- [ ] **Step 2: Validate real 16-cluster config**

```bash
python3 tools/validate_config.py --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --scenarios config/scenarios.yaml
```

Expected: exit `0` and `config validation: passed`.

### Self-Review

- Validation remains static and does not duplicate SSH-based `precheck_env.py`.
- Existing loader validation for required YAML fields stays in `framework/config/loader.py`.
- Git steps are omitted because the user asked to ignore git items.

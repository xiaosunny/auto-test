# Rename Regression Testcases To Shared Fs Semantics Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rename the shared filesystem semantics testcase group from `testcases/regression` to `testcases/shared_fs_semantics`.

**Architecture:** Keep suite and scenario behavior unchanged. Only change the testcase taxonomy path for reusable filesystem semantic checks, then update active scenario config, seed-case tests, and user-facing docs.

**Tech Stack:** YAML testcase files, Python pytest contract tests, existing config validation.

---

### Task 1: Add Taxonomy Contract Test

**Files:**
- Create: `tests/unit/test_testcase_taxonomy.py`

- [ ] **Step 1: Write the failing test**

```python
from __future__ import annotations

from pathlib import Path


SHARED_FS_SEMANTICS_CASES = [
    "concurrent_flush.yaml",
    "multi_fd_consistency.yaml",
    "overwrite_otrunc.yaml",
    "read_correctness.yaml",
    "readahead_invalidate.yaml",
    "truncate_shrink_grow.yaml",
]


def test_active_scenarios_use_shared_fs_semantics_taxonomy():
    scenarios = Path("config/scenarios.yaml").read_text(encoding="utf-8")

    assert "testcases/regression/" not in scenarios
    for filename in SHARED_FS_SEMANTICS_CASES:
        assert f"testcases/shared_fs_semantics/{filename}" in scenarios


def test_shared_fs_semantics_cases_exist_without_regression_directory():
    assert not Path("testcases/regression").exists()
    for filename in SHARED_FS_SEMANTICS_CASES:
        assert Path("testcases/shared_fs_semantics", filename).is_file()
```

- [ ] **Step 2: Verify RED**

Run:

```bash
pytest -q tests/unit/test_testcase_taxonomy.py
```

Expected: fail because active scenarios still reference `testcases/regression`.

### Task 2: Rename Testcase Directory

**Files:**
- Move: `testcases/regression/*.yaml` to `testcases/shared_fs_semantics/*.yaml`
- Modify: `config/scenarios.yaml`
- Modify: `tests/unit/test_all_seed_cases_load.py`

- [ ] **Step 1: Move the six YAML files**

Move:

```text
testcases/regression/concurrent_flush.yaml -> testcases/shared_fs_semantics/concurrent_flush.yaml
testcases/regression/multi_fd_consistency.yaml -> testcases/shared_fs_semantics/multi_fd_consistency.yaml
testcases/regression/overwrite_otrunc.yaml -> testcases/shared_fs_semantics/overwrite_otrunc.yaml
testcases/regression/read_correctness.yaml -> testcases/shared_fs_semantics/read_correctness.yaml
testcases/regression/readahead_invalidate.yaml -> testcases/shared_fs_semantics/readahead_invalidate.yaml
testcases/regression/truncate_shrink_grow.yaml -> testcases/shared_fs_semantics/truncate_shrink_grow.yaml
```

- [ ] **Step 2: Update active scenario references**

Replace every `testcases/regression/` in `config/scenarios.yaml` with `testcases/shared_fs_semantics/`.

- [ ] **Step 3: Update seed-case loader test**

Replace every `Path("testcases/regression/...")` in `tests/unit/test_all_seed_cases_load.py` with `Path("testcases/shared_fs_semantics/...")`.

- [ ] **Step 4: Verify GREEN**

Run:

```bash
pytest -q tests/unit/test_testcase_taxonomy.py tests/unit/test_all_seed_cases_load.py
```

Expected: pass.

### Task 3: Update Current Docs

**Files:**
- Modify: `README.md`

- [ ] **Step 1: Document testcase taxonomy**

Add a concise note that `testcases/shared_fs_semantics/` contains reusable filesystem semantic checks shared by cache modes.

### Task 4: Verify

- [ ] **Step 1: Check no active references remain**

Run:

```bash
rg -n --glob '!output/**' --glob '!docs/superpowers/**' "testcases/regression/" config tests README.md docs
```

Expected: no output.

- [ ] **Step 2: Validate config**

Run:

```bash
python3 tools/validate_config.py --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --scenarios config/scenarios.yaml
```

Expected: `config validation: passed`.

- [ ] **Step 3: Run full tests**

```bash
pytest -q
```

Expected: all tests pass.

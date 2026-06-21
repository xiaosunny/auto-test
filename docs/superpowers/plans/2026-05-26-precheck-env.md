# Environment Precheck Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a read-only environment precheck command that detects missing dependencies and dirty remote state before running real DingoFS cache suites.

**Architecture:** Add `tools/precheck_env.py` as a thin CLI over existing config loaders, `SshCommandRunner`, and `collect_cluster_health()`. The tool reports individual check statuses, writes optional JSON evidence, and returns non-zero if any check fails.

**Tech Stack:** Python standard library argparse/json/pathlib/shlex/shutil, existing config models, SSH runner, cluster health checks, pytest.

---

## File Structure And Responsibilities

- Create `tools/precheck_env.py`: read-only environment precheck CLI.
- Create `tests/unit/test_precheck_env.py`: checks pass/fail aggregation and JSON output.
- Update `docs/superpowers/reports/2026-05-26-real-cache-validation.md`: record real cluster precheck evidence.

## Task 1: Precheck CLI

- [x] **Step 1: Write failing tests**

Add tests for a passed precheck, a failed precheck, and `--json-output`.

- [x] **Step 2: Implement precheck command**

Create `tools/precheck_env.py` with:

```bash
python3 tools/precheck_env.py --controller <path> --cluster <path> --cache-group default --json-output <path>
```

The command checks:

- remote `dingo` binary is executable on configured hosts
- `allure` or `npx` is available on the controller
- SSH connectivity to all configured hosts
- remote client conf files are readable
- remote cache conf files are readable
- remote mount parent directories exist and are writable
- cluster health is clean

- [x] **Step 3: Run focused tests**

```bash
pytest -q tests/unit/test_precheck_env.py
```

Expected: pass.

## Task 2: Verification

- [x] **Step 1: Run real 16-cluster precheck**

```bash
python3 tools/precheck_env.py --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --json-output output/runs/precheck-sunjj-32-16-20260526.json
```

Expected: all checks passed.

- [x] **Step 2: Run full unit suite**

```bash
pytest -q
```

Result: `105 passed in 2.30s`.

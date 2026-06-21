# Real Cache Lifecycle Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the first real DingoFS cache lifecycle loop: generate effective cache conf, start one or more cache nodes, query group/member state, run a remote client case, stop cache nodes, and archive lifecycle evidence.

**Architecture:** Extend the existing real scenario path instead of adding a second runner. Cache lifecycle is activated only when the scenario profile has a `cache` section; no-cache behavior remains unchanged. Reuse `DingoCommandClient`, `CommandRunner`, and the existing config overlay path for both client and cache conf generation.

**Tech Stack:** Python 3.10+, pytest, PyYAML, Paramiko-backed SSH runner, Dingo CLI.

---

## File Structure And Responsibilities

- Modify `framework/cli/dingo.py`: allow `cache_start` templates to receive `group_name`.
- Modify `framework/orchestrator/scenario_runner.py`: prepare cache confs, start/list/stop cache nodes, and add cache lifecycle data to `lifecycle.json`.
- Modify `framework/remote/command.py`: render bool template values as lowercase `true`/`false`.
- Modify `config/clusters/sunjj_32_16_single_client.yaml`: add one same-host cache node and cache command templates for the current real smoke environment.
- Create `config/templates/cache.conf.example`: minimal modern cache config used as the base for generated effective cache conf examples.
- Modify `tests/unit/test_scenario_runner.py`: cover cache lifecycle ordering and artifacts.
- Modify `tests/unit/test_command_rendering.py` / `tests/unit/test_dingo_commands.py`: cover lowercase bool rendering and `group_name` injection.

## Task 1: Command Template Inputs

- [x] **Step 1: Write failing tests**

Add tests that verify `render_command_template` renders Python booleans as `true`/`false`, and `DingoCommandClient.cache_start` can pass `{group_name}` to a configured template.

- [x] **Step 2: Run red tests**

Run:

```bash
pytest -q tests/unit/test_command_rendering.py tests/unit/test_dingo_commands.py
```

Expected: FAIL because booleans render as `True`/`False` and `group_name` is not available to `cache_start`.

- [x] **Step 3: Implement minimal code**

Update `framework/remote/command.py` with a small value formatter and update `DingoCommandClient.cache_start(...)` to accept and pass `group_name`.

- [x] **Step 4: Run green tests**

Run the same focused pytest command. Expected: PASS.

## Task 2: Cache Lifecycle In Scenario Runner

- [x] **Step 1: Write failing tests**

Add a fake-runner test for a `remote-read-cache` scenario with one cache node. Assert that the runner uploads an effective cache conf, starts the cache, queries group/member state, runs the client case, unmounts, stops the cache, and writes those results to `lifecycle.json`.

- [x] **Step 2: Run red test**

Run:

```bash
pytest -q tests/unit/test_scenario_runner.py
```

Expected: FAIL because the runner still rejects non-`no-cache` scenarios and has no cache lifecycle.

- [x] **Step 3: Implement minimal code**

Remove the `no-cache` restriction from the real runner. Add helpers for cache profile detection, cache conf generation/upload, cache start/list/stop, and lifecycle serialization.

- [x] **Step 4: Run green test**

Run the same focused pytest command. Expected: PASS.

## Task 3: Real Environment Config

- [x] **Step 1: Add minimal cache template**

Create `config/templates/cache.conf.example` with supported modern flags only.

- [x] **Step 2: Update current cluster config**

Add one cache node on `10.220.32.16`, a `cache.start_cmd`, `cache.list_groups_cmd`, and `cache.list_members_cmd`. Keep stop scoped to that cache node id.

- [x] **Step 3: Validate config**

Run:

```bash
python3 tools/validate_config.py --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --scenarios config/scenarios.yaml
```

Expected: PASS.

## Task 4: Verification

- [x] Run full unit suite:

```bash
pytest -q
```

- [x] Run no-cache real smoke again to confirm no regression.
- [x] Run `remote-read-cache + baseline_io` as the first real cache lifecycle smoke.
- [x] Verify after the run that the client is unmounted, no scoped `dingo-client` or `dingo-cache` process remains, and `cache member list --group default` is empty or contains no test cache id.

## 2026-05-25 Execution Notes

- Unit verification: `pytest -q` reports `61 passed`.
- Config verification:

```bash
python3 tools/validate_config.py --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --scenarios config/scenarios.yaml
```

- No-cache regression:

```bash
python3 tools/run_matrix.py --real --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --scenario no-cache --case testcases/no_cache/baseline_io.yaml --run-id real-no-cache-after-cache-lifecycle
```

- Cache lifecycle smoke:

```bash
python3 tools/run_matrix.py --real --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --scenario remote-read-cache --case testcases/no_cache/baseline_io.yaml --run-id real-remote-read-cache-lifecycle-sunjj
```

- Cache lifecycle artifacts:
  - `output/runs/real-remote-read-cache-lifecycle-sunjj/scenarios/remote-read-cache/lifecycle.json`
  - `output/runs/real-remote-read-cache-lifecycle-sunjj/scenarios/remote-read-cache/cases/baseline_io.result.json`
- Cleanup evidence: remote client mountpoint is not mounted, no scoped `dingo-client`/`dingo-fuse`/`dingo-cache` process remains, `dingo cache member list --group default` has no members, and `dingo fs mountpoint` has no `mount_points`.

## 2026-05-25 Remote Write Fill Notes

- Real write-fill smoke:

```bash
python3 tools/run_matrix.py --real --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --scenario remote-write-fill --case testcases/remote_cache/write_fill_cross_client.yaml --run-id real-remote-write-fill-ready-sunjj
```

- Result: `remote-write-fill: passed`.
- Artifacts:
  - `output/runs/real-remote-write-fill-ready-sunjj/scenarios/remote-write-fill/lifecycle.json`
  - `output/runs/real-remote-write-fill-ready-sunjj/scenarios/remote-write-fill/cases/remote_write_fill_cross_client.result.json`
- Runner behavior was tightened after the first write-fill smoke showed an empty immediate `cache member list` despite cache `JoinCacheGroup` succeeding in logs. The runner now waits until all configured cache ids appear in `cache member list` before mounting the client and running the case.
- Cleanup evidence: client mountpoint is not mounted, no executable named `dingo-client`, `dingo-fuse`, or `dingo-cache` remains, `cache member list --group default` is empty, and `fs mountpoint` has no `mount_points`.

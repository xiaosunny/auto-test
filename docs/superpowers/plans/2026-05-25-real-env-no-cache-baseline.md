# Real Env No-Cache Baseline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run the first real DingoFS scenario loop for `no-cache + baseline_io`: prepare effective client conf, mount a remote client, execute write/read through SSH, verify md5, unmount, and archive basic artifacts.

**Architecture:** Keep the existing local smoke path unchanged. Add SSH as a `CommandRunner`, add a small real-run orchestration path to `ScenarioRunner`, and make `file.write/read` choose remote execution only when the context contains a cluster and the step passes `client`.

**Tech Stack:** Python 3.10+, pytest, PyYAML, Paramiko, standard-library pathlib/json/hashlib/shlex.

---

## File Structure And Responsibilities

- Create `framework/remote/ssh.py`: Paramiko-backed `CommandRunner` and SFTP helper for uploading generated conf files.
- Modify `framework/remote/__init__.py`: export SSH helpers.
- Modify `framework/actions/file_ops.py`: preserve local behavior; add remote `dd/md5sum/stat` execution for `client`-scoped file steps.
- Modify `framework/case/context.py`: allow non-YAML runtime objects such as cluster and command runner to flow through the executor.
- Modify `framework/orchestrator/scenario_runner.py`: prepare effective client conf, upload it, mount, run cases, and always unmount in cleanup.
- Modify `tools/run_matrix.py`: add a focused `--scenario`, `--case`, `--cluster`, and `--real` path.
- Add tests under `tests/unit/`: verify SSH command construction, remote file actions, and one scenario lifecycle loop with fake runners.

## Task 1: SSH Runner

- [x] **Step 1: Write failing tests**

Add tests that import `SshCommandRunner`, verify it requires a host, builds a `user@host` connection from cluster SSH config, and returns `CommandResult`.

- [x] **Step 2: Run red test**

Run: `pytest tests/unit/test_ssh_runner.py -q`

Expected: FAIL because `framework.remote.ssh` does not exist.

- [x] **Step 3: Implement minimal SSH runner**

Create `framework/remote/ssh.py` with Paramiko command execution, timeout handling, and `put_file(host, local_path, remote_path)`.

- [x] **Step 4: Run green test**

Run: `pytest tests/unit/test_ssh_runner.py -q`

Expected: PASS.

## Task 2: Remote File Actions

- [x] **Step 1: Write failing tests**

Add tests for `file.write/read` with `client: client-1`. The fake runner must receive commands on the client host and return size/md5 metadata. Existing local tests must remain unchanged.

- [x] **Step 2: Run red tests**

Run: `pytest tests/unit/test_initial_actions.py tests/unit/test_remote_file_actions.py -q`

Expected: FAIL for remote action support.

- [x] **Step 3: Implement minimal remote write/read**

When params contain `client`, resolve the client mount point from context, write deterministic zero data with `dd`, read metadata with `md5sum` and `stat`, and return the same shape as local actions.

- [x] **Step 4: Run green tests**

Run: `pytest tests/unit/test_initial_actions.py tests/unit/test_remote_file_actions.py -q`

Expected: PASS.

## Task 3: Scenario Real Loop

- [x] **Step 1: Write failing tests**

Add a fake-runner scenario test that verifies `ScenarioRunner.run_real_baseline` creates effective client conf, uploads it, mounts client-1, executes `baseline_io`, and unmounts in cleanup.

- [x] **Step 2: Run red test**

Run: `pytest tests/unit/test_scenario_runner.py -q`

Expected: FAIL because the real loop method is missing.

- [x] **Step 3: Implement minimal real loop**

Add `run_real_baseline(...)` to `ScenarioRunner`. Keep it limited to one scenario and one case path. Generate effective client conf from `scenario.profile.client`, upload to `/tmp/dingofs-it/<run_id>/<scenario>/<client>.conf`, mount with that remote path, execute the YAML case with context, write a JSON result artifact, and unmount in `finally`.

- [x] **Step 4: Run green test**

Run: `pytest tests/unit/test_scenario_runner.py -q`

Expected: PASS.

## Task 4: CLI Entry Point

- [x] **Step 1: Write failing CLI tests**

Add tests that call `tools/run_matrix.py --real --scenario no-cache --case testcases/no_cache/baseline_io.yaml --run-id test`.

- [x] **Step 2: Run red test**

Run: `pytest tests/unit/test_run_matrix_cli.py -q`

Expected: FAIL because the CLI flags are missing.

- [x] **Step 3: Implement CLI flags**

Wire `--real`, `--cluster`, `--scenario`, and `--case`. Real mode loads cluster config and calls the new scenario loop. Default non-real behavior stays unchanged.

- [x] **Step 4: Run green test**

Run: `pytest tests/unit/test_run_matrix_cli.py -q`

Expected: PASS.

## Task 5: Verification

- [x] Run focused tests:

```bash
pytest tests/unit/test_ssh_runner.py tests/unit/test_remote_file_actions.py tests/unit/test_scenario_runner.py tests/unit/test_run_matrix_cli.py -q
```

- [x] Run full suite:

```bash
pytest -q
```

- [x] If remote environment access is available, run the real smoke:

```bash
python3 tools/run_matrix.py --real --cluster config/clusters/default_3c3cache.yaml --scenario no-cache --case testcases/no_cache/baseline_io.yaml --run-id real-no-cache-baseline
```

Expected real smoke behavior: effective conf generated, remote conf uploaded, client mounted, write/read md5 verified, client unmounted, result JSON written under `output/runs/real-no-cache-baseline/scenarios/no-cache/`.

## 2026-05-25 Execution Notes

- Remote config used: `config/controller_sunjj_32_16.yaml` + `config/clusters/sunjj_32_16_single_client.yaml`.
- Real smoke command:

```bash
python3 tools/run_matrix.py --real --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --scenario no-cache --case testcases/no_cache/baseline_io.yaml --run-id real-no-cache-baseline-sunjj-verified
```

- Result: `no-cache: passed`.
- Artifacts:
  - `output/runs/real-no-cache-baseline-sunjj-verified/scenarios/no-cache/lifecycle.json`
  - `output/runs/real-no-cache-baseline-sunjj-verified/scenarios/no-cache/cases/baseline_io.result.json`
- Cleanup evidence: remote mountpoint is not mounted, no `dingo-client`/`dingo-fuse` process remains, and `dingo fs mountpoint --mdsaddr 10.220.32.16:6900 --format json` reports no `mount_points`.
- Debug note: a previous failed mount registered `MountFs` before the dummy server failed on port `10000`, leaving a stale MDS mount record. It was cleaned through the hidden mds-client umount path; future runs use `--vfs_dummy_server_port=18010` and capture lifecycle output.

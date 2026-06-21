# CI Auto Summary Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `tools/run_ci_suite.py` print the same run summary that `tools/summarize_run.py` provides, without requiring a second Jenkins command.

**Architecture:** Keep `tools/run_ci_suite.py` as the single CI entrypoint. It still runs `tools/run_suite_with_report.py` first and returns that pipeline exit code; after that it runs `tools/summarize_run.py --run-dir <resolved run dir>` for operator-readable output unless `--skip-summary` is set. Summary failures are diagnostic only and never override the suite pipeline result.

**Tech Stack:** Python standard library, pytest unit tests, existing YAML controller loader.

---

### Task 1: Add Summary Invocation Tests

**Files:**
- Modify: `tests/unit/test_run_ci_suite.py`

- [ ] **Step 1: Update the explicit run-id test to expect summary**

Change the expected subprocess calls so the default CI wrapper behavior runs both commands:

```python
assert calls == [
    [
        calls[0][0],
        "tools/run_suite_with_report.py",
        "--controller",
        str(controller_path),
        "--cluster",
        "cluster.yaml",
        "--scenarios",
        "scenarios.yaml",
        "--suite",
        "smoke",
        "--run-id",
        "jenkins-smoke-42",
    ],
    [
        calls[1][0],
        "tools/summarize_run.py",
        "--run-dir",
        str(tmp_path / "out" / "runs" / "jenkins-smoke-42"),
    ],
]
```

- [ ] **Step 2: Add a skip-summary test**

```python
def test_run_ci_suite_can_skip_summary(monkeypatch, tmp_path: Path):
    from tools import run_ci_suite

    controller_path = write_controller(tmp_path / "controller.yaml", tmp_path / "out")
    calls = []

    def fake_run(command, *, check=False):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(run_ci_suite.subprocess, "run", fake_run)
    monkeypatch.setattr(
        "sys.argv",
        [
            "run_ci_suite.py",
            "--controller",
            str(controller_path),
            "--suite",
            "smoke",
            "--run-id",
            "ci-no-summary",
            "--skip-summary",
        ],
    )

    assert run_ci_suite.main() == 0
    assert [command[1] for command in calls] == ["tools/run_suite_with_report.py"]
```

- [ ] **Step 3: Add an ignored summary failure test**

```python
def test_run_ci_suite_ignores_summary_return_code(monkeypatch, tmp_path: Path):
    from tools import run_ci_suite

    controller_path = write_controller(tmp_path / "controller.yaml", tmp_path / "out")

    def fake_run(command, *, check=False):
        if command[1] == "tools/summarize_run.py":
            return subprocess.CompletedProcess(command, 1)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(run_ci_suite.subprocess, "run", fake_run)
    monkeypatch.setattr(
        "sys.argv",
        [
            "run_ci_suite.py",
            "--controller",
            str(controller_path),
            "--suite",
            "smoke",
            "--run-id",
            "ci-summary-fail",
        ],
    )

    assert run_ci_suite.main() == 0
```

- [ ] **Step 4: Update the pipeline return-code test**

Make the fake subprocess return `7` for `tools/run_suite_with_report.py` and `1` for `tools/summarize_run.py`; assert `main()` returns `7`.

- [ ] **Step 5: Verify RED**

Run:

```bash
pytest -q tests/unit/test_run_ci_suite.py
```

Expected: FAIL because `--skip-summary` is not recognized and no summary subprocess is called yet.

### Task 2: Implement Auto Summary

**Files:**
- Modify: `tools/run_ci_suite.py`

- [ ] **Step 1: Add the CLI flag**

Add:

```python
parser.add_argument("--skip-summary", action="store_true")
```

- [ ] **Step 2: Run summary after the suite pipeline**

Change `main()` to:

```python
result = subprocess.run(
    _suite_command(args, run_id),
    check=False,
)
if not args.skip_summary:
    summary_result = subprocess.run(_summary_command(run_dir), check=False)
    if summary_result.returncode != 0:
        print(f"summary status: failed with exit code {summary_result.returncode} (ignored)")
return result.returncode
```

- [ ] **Step 3: Add the summary command helper**

```python
def _summary_command(run_dir: Path) -> list[str]:
    return [
        sys.executable,
        "tools/summarize_run.py",
        "--run-dir",
        str(run_dir),
    ]
```

- [ ] **Step 4: Verify GREEN**

Run:

```bash
pytest -q tests/unit/test_run_ci_suite.py
```

Expected: PASS.

### Task 3: Update Operator Docs

**Files:**
- Modify: `README.md`
- Modify: `docs/ci/jenkins-pipeline.md`

- [ ] **Step 1: Update README CI usage**

Document that `run_ci_suite.py` automatically prints the run summary and that `--skip-summary` disables it. Remove any manual `tools/summarize_run.py` command from the recommended Jenkins flow.

- [ ] **Step 2: Update Jenkins pipeline example**

Remove the separate summary command:

```bash
python3 tools/summarize_run.py --run-id "${BUILD_TAG}" || true
```

Add a short note that the wrapper prints the summary after the pipeline phase.

### Task 4: Verify End-to-End

- [ ] **Step 1: Run focused unit tests**

```bash
pytest -q tests/unit/test_run_ci_suite.py
```

- [ ] **Step 2: Run full unit/regression suite**

```bash
pytest -q
```

- [ ] **Step 3: Compile the touched script**

```bash
python3 -m py_compile tools/run_ci_suite.py
```

- [ ] **Step 4: Check the CLI help**

```bash
python3 tools/run_ci_suite.py --help
```

Expected: help output includes `--skip-summary`.

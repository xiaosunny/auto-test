# Legacy Migration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Migrate the source DingoFS integration test framework into this project as an isolated legacy compatibility layer with structured output under `output/runs/<run_id>`.

**Architecture:** Keep the current project as the long-term framework and copy the source project into `legacy/dingofs_integration_test/` as a physically isolated subproject. Add a legacy JSON reporter inside the subproject, then add `tools/run_legacy_suite.py` in the current project to invoke the legacy runner via subprocess and archive results in the current run directory.

**Tech Stack:** Python 3.10+, pytest, PyYAML, Paramiko, Allure pytest, subprocess-based process isolation.

---

## File Structure

Create:

- `legacy/dingofs_integration_test/`: copied source project subset.
- `legacy/dingofs_integration_test/src/test_runner/json_reporter.py`: serializes legacy `SuiteResult` and validation summaries into JSON artifacts.
- `legacy/dingofs_integration_test/tests/test_json_reporter.py`: protects legacy reporter output.
- `tools/run_legacy_suite.py`: current-project wrapper around legacy `run_tests.py`.
- `tests/unit/test_run_legacy_suite.py`: wrapper unit tests.

Modify:

- `.gitignore`: ignore legacy runtime artifacts and caches.
- `pyproject.toml`: add dependencies needed by legacy code.
- `legacy/dingofs_integration_test/run_tests.py`: add JSON output CLI options and call the reporter.
- `legacy/dingofs_integration_test/src/test_runner/models.py`: retain per-step command history.
- `legacy/dingofs_integration_test/src/test_runner/base_executor.py`: store command history on `StepResult`.
- `Jenkinsfile`: archive legacy JSON and Allure artifacts.
- `tests/unit/test_jenkinsfile_contract.py`: assert legacy artifact paths are archived.
- `README.md`: document legacy command usage.

---

### Task 0: Execution Gate

**Files:**
- Read: `.git`
- Read: `/mnt/disk1/sunx-ai/auto/dingofs-integration-test`

- [ ] **Step 1: Verify current project git metadata**

Run:

```bash
git status --short
```

Expected: command exits `0`.

If it exits with `fatal: not a git repository`, stop implementation and ask the user to restore repository metadata before editing. This plan includes commit steps for each task, and they require working git metadata.

- [ ] **Step 2: Verify source project exists**

Run:

```bash
test -f /mnt/disk1/sunx-ai/auto/dingofs-integration-test/run_tests.py
test -d /mnt/disk1/sunx-ai/auto/dingofs-integration-test/src/test_runner
test -d /mnt/disk1/sunx-ai/auto/dingofs-integration-test/testcases/client_test_cases
```

Expected: all commands exit `0`.

---

### Task 1: Copy Legacy Assets

**Files:**
- Create: `legacy/dingofs_integration_test/run_tests.py`
- Create: `legacy/dingofs_integration_test/src/`
- Create: `legacy/dingofs_integration_test/conf/`
- Create: `legacy/dingofs_integration_test/template/`
- Create: `legacy/dingofs_integration_test/testcases/`
- Create: `legacy/dingofs_integration_test/tests/`
- Create: `legacy/dingofs_integration_test/docs/`

- [ ] **Step 1: Copy source files**

Run:

```bash
mkdir -p legacy/dingofs_integration_test
cp -a /mnt/disk1/sunx-ai/auto/dingofs-integration-test/run_tests.py legacy/dingofs_integration_test/
cp -a /mnt/disk1/sunx-ai/auto/dingofs-integration-test/src legacy/dingofs_integration_test/
cp -a /mnt/disk1/sunx-ai/auto/dingofs-integration-test/conf legacy/dingofs_integration_test/
cp -a /mnt/disk1/sunx-ai/auto/dingofs-integration-test/template legacy/dingofs_integration_test/
cp -a /mnt/disk1/sunx-ai/auto/dingofs-integration-test/testcases legacy/dingofs_integration_test/
cp -a /mnt/disk1/sunx-ai/auto/dingofs-integration-test/tests legacy/dingofs_integration_test/
cp -a /mnt/disk1/sunx-ai/auto/dingofs-integration-test/docs legacy/dingofs_integration_test/
```

Expected: all commands exit `0`.

- [ ] **Step 2: Remove copied runtime artifacts**

Run:

```bash
find legacy/dingofs_integration_test -type d \( -name __pycache__ -o -name .pytest_cache -o -name allure-results -o -name log \) -prune -exec rm -rf {} +
find legacy/dingofs_integration_test -type f -name '*.pyc' -delete
```

Expected: commands exit `0`.

- [ ] **Step 3: Verify copied testcase counts**

Run:

```bash
find legacy/dingofs_integration_test/testcases -name '*.yaml' | wc -l
find legacy/dingofs_integration_test/testcases/client_test_cases -name '*.yaml' | wc -l
find legacy/dingofs_integration_test/testcases/cache_node_test_cases -name '*.yaml' | wc -l
find legacy/dingofs_integration_test/testcases/fault_test_cases -name '*.yaml' | wc -l
find legacy/dingofs_integration_test/testcases/quota_test_cases -name '*.yaml' | wc -l
```

Expected:

```text
200
74
22
10
94
```

- [ ] **Step 4: Run legacy import smoke**

Run:

```bash
python3 -m py_compile legacy/dingofs_integration_test/run_tests.py legacy/dingofs_integration_test/src/test_runner/test_suite.py
```

Expected: command exits `0`.

- [ ] **Step 5: Commit copied assets**

Run:

```bash
git add legacy/dingofs_integration_test
git commit -m "chore: import legacy integration test assets"
```

Expected: commit succeeds.

---

### Task 2: Ignore Runtime Artifacts And Merge Dependencies

**Files:**
- Modify: `.gitignore`
- Modify: `pyproject.toml`

- [ ] **Step 1: Write failing dependency and ignore tests**

Add these assertions to `tests/unit/test_legacy_migration_contract.py`:

```python
from __future__ import annotations

from pathlib import Path


def test_legacy_runtime_artifacts_are_ignored():
    content = Path(".gitignore").read_text(encoding="utf-8")

    for pattern in [
        "legacy/dingofs_integration_test/log/",
        "legacy/dingofs_integration_test/allure-results/",
        "legacy/dingofs_integration_test/allure-report/",
        "legacy/dingofs_integration_test/.pytest_cache/",
        "legacy/dingofs_integration_test/**/__pycache__/",
        "legacy/dingofs_integration_test/**/*.pyc",
    ]:
        assert pattern in content


def test_legacy_dependencies_are_declared():
    content = Path("pyproject.toml").read_text(encoding="utf-8")

    assert '"requests>=2.28.0"' in content
    assert '"pytest-rerunfailures>=10.0"' in content
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
pytest tests/unit/test_legacy_migration_contract.py -v
```

Expected: fails because `.gitignore` and `pyproject.toml` do not contain the new entries.

- [ ] **Step 3: Update `.gitignore`**

Append:

```gitignore

# Legacy migration runtime artifacts
legacy/dingofs_integration_test/log/
legacy/dingofs_integration_test/allure-results/
legacy/dingofs_integration_test/allure-report/
legacy/dingofs_integration_test/.pytest_cache/
legacy/dingofs_integration_test/**/__pycache__/
legacy/dingofs_integration_test/**/*.pyc
```

- [ ] **Step 4: Update `pyproject.toml` dependencies**

Add these dependency lines inside `[project].dependencies`:

```toml
  "requests>=2.28.0",
  "pytest-rerunfailures>=10.0",
```

- [ ] **Step 5: Run test to verify it passes**

Run:

```bash
pytest tests/unit/test_legacy_migration_contract.py -v
```

Expected: passes.

- [ ] **Step 6: Commit ignore and dependency changes**

Run:

```bash
git add .gitignore pyproject.toml tests/unit/test_legacy_migration_contract.py
git commit -m "chore: configure legacy migration dependencies"
```

Expected: commit succeeds.

---

### Task 3: Add Legacy JSON Reporter

**Files:**
- Create: `legacy/dingofs_integration_test/src/test_runner/json_reporter.py`
- Create: `legacy/dingofs_integration_test/tests/test_json_reporter.py`
- Modify: `legacy/dingofs_integration_test/src/test_runner/models.py`
- Modify: `legacy/dingofs_integration_test/src/test_runner/base_executor.py`

- [ ] **Step 1: Write reporter tests**

Create `legacy/dingofs_integration_test/tests/test_json_reporter.py`:

```python
from __future__ import annotations

import json
from datetime import datetime

from src.test_runner.json_reporter import (
    write_suite_json_report,
    write_validation_json_report,
)
from src.test_runner.models import StepResult, SuiteResult, TestResult


class Issue:
    def __init__(self, severity: str, case_path: str, message: str):
        self.severity = severity
        self.case_path = case_path
        self.message = message

    def format(self):
        return f"{self.severity}: {self.case_path}: {self.message}"


class ValidationSummary:
    total_cases = 2
    errors = [Issue("error", "case-a.yaml", "bad step")]
    warnings = [Issue("warning", "case-b.yaml", "unknown verify")]
    issues = errors + warnings
    success = False


def test_write_suite_json_report(tmp_path):
    step = StepResult(
        step_index=1,
        step_name="mount_client",
        desc="mount",
        success=False,
        message="mount failed",
        command="dingo fs mount",
        output="stdout text",
        duration=1.25,
        command_history=[
            {
                "command": "dingo fs mount",
                "stdout": "stdout text",
                "stderr": "stderr text",
                "returncode": 1,
            }
        ],
    )
    case = TestResult(
        case_name="smoke_mount",
        case_path="testcases/client_test_cases/smoke/mount_basic.yaml",
        success=False,
        step_results=[step],
        error_message="Step 1 failed",
        start_time=datetime(2026, 5, 28, 1, 2, 3),
        end_time=datetime(2026, 5, 28, 1, 2, 5),
        duration=2.0,
    )
    suite = SuiteResult(
        env_name="env_40_dingofs",
        total_cases=1,
        passed=0,
        failed=1,
        skipped=0,
        results=[case],
        duration=2.0,
    )

    write_suite_json_report(
        output_dir=tmp_path,
        run_id="legacy-client-smoke",
        module="client",
        env_name="env_40_dingofs",
        case_filter=None,
        run_level="smoke",
        suite_result=suite,
    )

    summary = json.loads((tmp_path / "legacy_summary.json").read_text())
    failures = json.loads((tmp_path / "failures.json").read_text())
    history = json.loads((tmp_path / "command_history.json").read_text())

    assert summary["status"] == "failed"
    assert summary["total"] == 1
    assert summary["cases"][0]["failed_step"] == "mount_client"
    assert failures[0]["message"] == "Step 1 failed"
    assert history[0]["returncode"] == 1


def test_write_validation_json_report(tmp_path):
    write_validation_json_report(
        output_dir=tmp_path,
        run_id="legacy-check-client",
        module="client",
        env_name="env_40_dingofs",
        case_filter=None,
        run_level="smoke",
        validation_summary=ValidationSummary(),
    )

    summary = json.loads((tmp_path / "legacy_summary.json").read_text())
    failures = json.loads((tmp_path / "failures.json").read_text())

    assert summary["status"] == "failed"
    assert summary["total"] == 2
    assert failures[0]["error"] == "bad step"
```

- [ ] **Step 2: Run reporter tests to verify failure**

Run:

```bash
pytest legacy/dingofs_integration_test/tests/test_json_reporter.py -v
```

Expected: fails because `src.test_runner.json_reporter` and `StepResult.command_history` do not exist.

- [ ] **Step 3: Add `command_history` to `StepResult`**

Modify `legacy/dingofs_integration_test/src/test_runner/models.py`:

```python
from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional
from datetime import datetime


@dataclass
class StepResult:
    """步骤执行结果"""
    step_index: int = 0
    step_name: str = ""
    desc: str = ""
    success: bool = True
    message: str = ""
    output: str = ""
    command: str = ""
    duration: float = 0.0
    command_history: List[Dict[str, Any]] = field(default_factory=list)
```

Keep the existing `TestCase`, `TestResult`, and `SuiteResult` definitions in the same file.

- [ ] **Step 4: Preserve command history in `BaseExecutor`**

In `legacy/dingofs_integration_test/src/test_runner/base_executor.py`, when constructing `StepResult`, include:

```python
command_history=step_result_dict.get("command_history", []),
```

Apply it to both the normal step result path and the exception path. In the exception path use:

```python
command_history=list(getattr(self, "command_history", [])),
```

- [ ] **Step 5: Implement reporter**

Create `legacy/dingofs_integration_test/src/test_runner/json_reporter.py`:

```python
"""Structured JSON reporting for legacy test runs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def write_suite_json_report(
    *,
    output_dir: Path,
    run_id: str,
    module: str,
    env_name: str,
    case_filter: str | None,
    run_level: str | None,
    suite_result,
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    summary = _suite_summary(
        run_id=run_id,
        module=module,
        env_name=env_name,
        case_filter=case_filter,
        run_level=run_level,
        suite_result=suite_result,
    )
    failures = _suite_failures(module, suite_result)
    command_history = _suite_command_history(module, suite_result)
    _write_json(output_dir / "legacy_summary.json", summary)
    _write_json(output_dir / "failures.json", failures)
    _write_json(output_dir / "command_history.json", command_history)


def write_validation_json_report(
    *,
    output_dir: Path,
    run_id: str,
    module: str,
    env_name: str,
    case_filter: str | None,
    run_level: str | None,
    validation_summary,
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    status = "passed" if validation_summary.success else "failed"
    summary = {
        "run_id": run_id,
        "module": module,
        "env": env_name,
        "case_filter": case_filter,
        "run_level": run_level,
        "status": status,
        "total": int(validation_summary.total_cases),
        "passed": int(validation_summary.total_cases) if status == "passed" else 0,
        "failed": 0 if status == "passed" else int(validation_summary.total_cases),
        "skipped": 0,
        "duration_seconds": 0.0,
        "cases": [],
        "artifacts": {
            "failures": "failures.json",
            "command_history": "command_history.json",
            "allure_results": "allure-results",
        },
    }
    failures = [
        {
            "module": module,
            "case_path": getattr(issue, "case_path", ""),
            "severity": getattr(issue, "severity", ""),
            "error": getattr(issue, "message", issue.format()),
            "formatted": issue.format(),
        }
        for issue in validation_summary.issues
        if getattr(issue, "severity", "") == "error"
    ]
    _write_json(output_dir / "legacy_summary.json", summary)
    _write_json(output_dir / "failures.json", failures)
    _write_json(output_dir / "command_history.json", [])


def _suite_summary(
    *,
    run_id: str,
    module: str,
    env_name: str,
    case_filter: str | None,
    run_level: str | None,
    suite_result,
) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "module": module,
        "env": env_name,
        "case_filter": case_filter,
        "run_level": run_level,
        "status": "failed" if suite_result.failed else "passed",
        "total": int(suite_result.total_cases),
        "passed": int(suite_result.passed),
        "failed": int(suite_result.failed),
        "skipped": int(suite_result.skipped),
        "duration_seconds": round(float(suite_result.duration), 3),
        "cases": [_case_summary(case) for case in suite_result.results],
        "artifacts": {
            "failures": "failures.json",
            "command_history": "command_history.json",
            "allure_results": "allure-results",
        },
    }


def _case_summary(case) -> dict[str, Any]:
    failed_step = None
    for step in case.step_results:
        if not step.success:
            failed_step = step.step_name
            break
    return {
        "case_name": case.case_name,
        "case_path": case.case_path,
        "status": "passed" if case.success else "failed",
        "duration_seconds": round(float(case.duration), 3),
        "failed_step": failed_step,
    }


def _suite_failures(module: str, suite_result) -> list[dict[str, Any]]:
    failures = []
    for case in suite_result.results:
        if case.success:
            continue
        failed_step = None
        failed_command = ""
        for step in case.step_results:
            if not step.success and failed_step is None:
                failed_step = step.step_name
                failed_command = step.command
        failures.append(
            {
                "module": module,
                "case_name": case.case_name,
                "case_path": case.case_path,
                "failed_step": failed_step,
                "message": case.error_message,
                "command": failed_command,
            }
        )
    return failures


def _suite_command_history(module: str, suite_result) -> list[dict[str, Any]]:
    history = []
    for case in suite_result.results:
        for step in case.step_results:
            for item in step.command_history:
                record = dict(item)
                record.setdefault("module", module)
                record.setdefault("case_name", case.case_name)
                record.setdefault("case_path", case.case_path)
                record.setdefault("step_name", step.step_name)
                history.append(record)
            if not step.command_history and step.command:
                history.append(
                    {
                        "module": module,
                        "case_name": case.case_name,
                        "case_path": case.case_path,
                        "step_name": step.step_name,
                        "command": step.command,
                        "stdout": step.output,
                        "stderr": "",
                        "returncode": 0 if step.success else 1,
                    }
                )
    return history


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
```

- [ ] **Step 6: Run reporter tests**

Run:

```bash
pytest legacy/dingofs_integration_test/tests/test_json_reporter.py -v
```

Expected: passes.

- [ ] **Step 7: Commit reporter changes**

Run:

```bash
git add legacy/dingofs_integration_test/src/test_runner/models.py legacy/dingofs_integration_test/src/test_runner/base_executor.py legacy/dingofs_integration_test/src/test_runner/json_reporter.py legacy/dingofs_integration_test/tests/test_json_reporter.py
git commit -m "feat: add legacy json reporter"
```

Expected: commit succeeds.

---

### Task 4: Add Legacy Runner JSON Output

**Files:**
- Modify: `legacy/dingofs_integration_test/run_tests.py`
- Create: `legacy/dingofs_integration_test/tests/test_run_tests_json_output.py`

- [ ] **Step 1: Write CLI tests**

Create `legacy/dingofs_integration_test/tests/test_run_tests_json_output.py`:

```python
from __future__ import annotations

import json
import sys
from types import SimpleNamespace


def test_check_mode_writes_json_report(monkeypatch, tmp_path):
    import run_tests

    class Executor:
        cleanup_on_failure = False

        def __init__(self, env):
            self.env = env

        def get_testcase_dir(self):
            return "testcases/client_test_cases"

        def validate_cases(self, case_paths, strict_verify=False):
            return SimpleNamespace(
                total_cases=1,
                errors=[],
                warnings=[],
                issues=[],
                success=True,
            )

    monkeypatch.setitem(run_tests.MODULE_EXECUTORS, "client", Executor)
    monkeypatch.setattr(run_tests, "parse_environment", lambda env_name: object())
    monkeypatch.setattr(
        run_tests.CaseDiscovery,
        "discover_cases",
        lambda testcase_dir, case_filter=None, run_level=None: ["case.yaml"],
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_tests.py",
            "client",
            "--env",
            "env_40_dingofs",
            "--run-level",
            "smoke",
            "--check",
            "--run-id",
            "legacy-check",
            "--json-output-dir",
            str(tmp_path),
        ],
    )

    try:
        run_tests.main()
    except SystemExit as exc:
        assert exc.code == 0

    summary = json.loads((tmp_path / "legacy_summary.json").read_text())
    assert summary["run_id"] == "legacy-check"
    assert summary["module"] == "client"
    assert summary["status"] == "passed"


def test_suite_mode_writes_json_report(monkeypatch, tmp_path):
    import run_tests

    class Executor:
        cleanup_on_failure = False

        def __init__(self, env):
            self.env = env

    class Suite:
        def __init__(self, env_name, executor, report_dir):
            self.env_name = env_name
            self.executor = executor
            self.report_dir = report_dir

        def run_all(self, case_filter=None, dry_run=False, run_level=None):
            return SimpleNamespace(
                env_name="env_40_dingofs",
                total_cases=0,
                passed=0,
                failed=0,
                skipped=0,
                results=[],
                duration=0.0,
            )

    monkeypatch.setitem(run_tests.MODULE_EXECUTORS, "client", Executor)
    monkeypatch.setattr(run_tests, "parse_environment", lambda env_name: object())
    monkeypatch.setattr(run_tests, "TestSuite", Suite)
    monkeypatch.setattr(run_tests, "configure_suite_lifecycle", lambda *args, **kwargs: None)
    monkeypatch.setattr(run_tests.os.path, "exists", lambda path: False)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_tests.py",
            "client",
            "--env",
            "env_40_dingofs",
            "--run-level",
            "smoke",
            "--run-id",
            "legacy-suite",
            "--json-output-dir",
            str(tmp_path),
        ],
    )

    try:
        run_tests.main()
    except SystemExit as exc:
        assert exc.code == 0

    summary = json.loads((tmp_path / "legacy_summary.json").read_text())
    assert summary["run_id"] == "legacy-suite"
    assert summary["module"] == "client"
```

- [ ] **Step 2: Run CLI tests to verify failure**

Run:

```bash
pytest legacy/dingofs_integration_test/tests/test_run_tests_json_output.py -v
```

Expected: fails because `--run-id` and `--json-output-dir` do not exist.

- [ ] **Step 3: Update legacy `run_tests.py` imports**

Add:

```python
from pathlib import Path
from src.test_runner.json_reporter import (
    write_suite_json_report,
    write_validation_json_report,
)
```

- [ ] **Step 4: Add parser arguments**

Add:

```python
parser.add_argument(
    "--run-id",
    type=str,
    default="legacy-manual",
    help="Run identifier used in structured JSON output",
)
parser.add_argument(
    "--json-output-dir",
    type=str,
    help="Directory where legacy_summary.json, failures.json, and command_history.json are written",
)
```

- [ ] **Step 5: Write validation report in check mode**

After validation summary is printed and before `sys.exit(...)`, add:

```python
if args.json_output_dir:
    write_validation_json_report(
        output_dir=Path(args.json_output_dir),
        run_id=args.run_id,
        module=args.module,
        env_name=args.env,
        case_filter=args.case,
        run_level=run_level_filter,
        validation_summary=summary,
    )
```

- [ ] **Step 6: Write suite report after run**

After `result = suite.run_all(...)`, add:

```python
if args.json_output_dir:
    write_suite_json_report(
        output_dir=Path(args.json_output_dir),
        run_id=args.run_id,
        module=args.module,
        env_name=args.env,
        case_filter=args.case,
        run_level=run_level_filter,
        suite_result=result,
    )
```

- [ ] **Step 7: Run CLI tests**

Run:

```bash
pytest legacy/dingofs_integration_test/tests/test_run_tests_json_output.py legacy/dingofs_integration_test/tests/test_json_reporter.py -v
```

Expected: passes.

- [ ] **Step 8: Commit CLI output changes**

Run:

```bash
git add legacy/dingofs_integration_test/run_tests.py legacy/dingofs_integration_test/tests/test_run_tests_json_output.py
git commit -m "feat: emit legacy runner json reports"
```

Expected: commit succeeds.

---

### Task 5: Add Current-Project Legacy Wrapper

**Files:**
- Create: `tools/run_legacy_suite.py`
- Create: `tests/unit/test_run_legacy_suite.py`

- [ ] **Step 1: Write wrapper tests**

Create `tests/unit/test_run_legacy_suite.py`:

```python
from __future__ import annotations

import json
import subprocess
from pathlib import Path


def test_run_legacy_suite_invokes_subprocess(monkeypatch, tmp_path):
    from tools import run_legacy_suite

    legacy_root = tmp_path / "legacy" / "dingofs_integration_test"
    legacy_root.mkdir(parents=True)
    (legacy_root / "run_tests.py").write_text("print('legacy')\n", encoding="utf-8")

    calls = []

    def fake_run(command, *, cwd, check=False):
        calls.append((command, cwd, check))
        output_dir = Path(command[command.index("--json-output-dir") + 1])
        output_dir.mkdir(parents=True)
        (output_dir / "legacy_summary.json").write_text(
            json.dumps(
                {
                    "run_id": "legacy-client-smoke",
                    "module": "client",
                    "env": "env_40_dingofs",
                    "status": "passed",
                    "total": 0,
                    "passed": 0,
                    "failed": 0,
                    "skipped": 0,
                    "cases": [],
                }
            ),
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(run_legacy_suite.subprocess, "run", fake_run)
    monkeypatch.setattr(run_legacy_suite, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(run_legacy_suite, "LEGACY_ROOT", legacy_root)
    monkeypatch.setattr(
        "sys.argv",
        [
            "run_legacy_suite.py",
            "client",
            "--env",
            "env_40_dingofs",
            "--run-level",
            "smoke",
            "--run-id",
            "legacy-client-smoke",
        ],
    )

    exit_code = run_legacy_suite.main()

    assert exit_code == 0
    command, cwd, check = calls[0]
    assert cwd == legacy_root
    assert check is False
    assert command[1] == "run_tests.py"
    assert "--json-output-dir" in command
    assert str(tmp_path / "output" / "runs" / "legacy-client-smoke" / "legacy" / "client") in command


def test_run_legacy_suite_returns_subprocess_failure(monkeypatch, tmp_path):
    from tools import run_legacy_suite

    legacy_root = tmp_path / "legacy" / "dingofs_integration_test"
    legacy_root.mkdir(parents=True)
    (legacy_root / "run_tests.py").write_text("print('legacy')\n", encoding="utf-8")

    def fake_run(command, *, cwd, check=False):
        return subprocess.CompletedProcess(command, 7)

    monkeypatch.setattr(run_legacy_suite.subprocess, "run", fake_run)
    monkeypatch.setattr(run_legacy_suite, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(run_legacy_suite, "LEGACY_ROOT", legacy_root)
    monkeypatch.setattr(
        "sys.argv",
        ["run_legacy_suite.py", "client", "--env", "env_40_dingofs"],
    )

    assert run_legacy_suite.main() == 7
```

- [ ] **Step 2: Run wrapper tests to verify failure**

Run:

```bash
pytest tests/unit/test_run_legacy_suite.py -v
```

Expected: fails because `tools/run_legacy_suite.py` does not exist.

- [ ] **Step 3: Implement wrapper**

Create `tools/run_legacy_suite.py`:

```python
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
LEGACY_ROOT = PROJECT_ROOT / "legacy" / "dingofs_integration_test"


def main() -> int:
    parser = argparse.ArgumentParser(description="Run legacy DingoFS integration suites")
    parser.add_argument("module", choices=["quota", "client", "cache_node", "fault"])
    parser.add_argument("--env", default="env_126_quota")
    parser.add_argument("--case")
    parser.add_argument("--run-level")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--validate-only", action="store_true")
    parser.add_argument("--simulate-commands", action="store_true")
    parser.add_argument("--strict-validate", action="store_true")
    parser.add_argument("--cleanup-on-failure", action="store_true")
    parser.add_argument("--run-id", default="")
    parser.add_argument("--report-dir", default="")
    args = parser.parse_args()

    if not (LEGACY_ROOT / "run_tests.py").exists():
        parser.error(f"legacy runner not found: {LEGACY_ROOT / 'run_tests.py'}")

    run_id = args.run_id or _default_run_id(args.module)
    output_dir = PROJECT_ROOT / "output" / "runs" / run_id / "legacy" / args.module
    output_dir.mkdir(parents=True, exist_ok=True)
    report_dir = args.report_dir or str(output_dir / "allure-results")
    _write_args(output_dir, args, run_id, report_dir)

    command = [
        sys.executable,
        "run_tests.py",
        args.module,
        "--env",
        args.env,
        "--run-id",
        run_id,
        "--json-output-dir",
        str(output_dir),
        "--report-dir",
        report_dir,
    ]
    _append_optional(command, "--case", args.case)
    _append_optional(command, "--run-level", args.run_level)
    _append_flag(command, "--check", args.check)
    _append_flag(command, "--validate-only", args.validate_only)
    _append_flag(command, "--simulate-commands", args.simulate_commands)
    _append_flag(command, "--strict-validate", args.strict_validate)
    _append_flag(command, "--cleanup-on-failure", args.cleanup_on_failure)

    completed = subprocess.run(command, cwd=LEGACY_ROOT, check=False)
    _ensure_minimal_summary(output_dir, args, run_id, completed.returncode)
    print(f"legacy output: {output_dir}")
    return int(completed.returncode)


def _append_optional(command: list[str], flag: str, value: str | None) -> None:
    if value:
        command.extend([flag, value])


def _append_flag(command: list[str], flag: str, enabled: bool) -> None:
    if enabled:
        command.append(flag)


def _default_run_id(module: str) -> str:
    timestamp = time.strftime("%Y%m%d-%H%M%S")
    return f"legacy-{module}-{timestamp}"


def _write_args(output_dir: Path, args: argparse.Namespace, run_id: str, report_dir: str) -> None:
    payload = {
        "run_id": run_id,
        "module": args.module,
        "env": args.env,
        "case": args.case,
        "run_level": args.run_level,
        "check": args.check,
        "validate_only": args.validate_only,
        "simulate_commands": args.simulate_commands,
        "strict_validate": args.strict_validate,
        "cleanup_on_failure": args.cleanup_on_failure,
        "report_dir": report_dir,
    }
    (output_dir / "legacy_args.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _ensure_minimal_summary(
    output_dir: Path,
    args: argparse.Namespace,
    run_id: str,
    returncode: int,
) -> None:
    summary_path = output_dir / "legacy_summary.json"
    if summary_path.exists():
        return
    status = "passed" if returncode == 0 else "failed"
    summary_path.write_text(
        json.dumps(
            {
                "run_id": run_id,
                "module": args.module,
                "env": args.env,
                "case_filter": args.case,
                "run_level": args.run_level,
                "status": status,
                "total": 0,
                "passed": 0,
                "failed": 0 if status == "passed" else 1,
                "skipped": 0,
                "duration_seconds": 0.0,
                "cases": [],
                "artifacts": {
                    "failures": "failures.json",
                    "command_history": "command_history.json",
                    "allure_results": "allure-results",
                },
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: Run wrapper tests**

Run:

```bash
pytest tests/unit/test_run_legacy_suite.py -v
```

Expected: passes.

- [ ] **Step 5: Run local legacy check smoke**

Run:

```bash
python3 tools/run_legacy_suite.py client --env env_40_dingofs --run-level smoke --check --run-id legacy-check-client-smoke
```

Expected: exits `0` and creates:

```text
output/runs/legacy-check-client-smoke/legacy/client/legacy_args.json
output/runs/legacy-check-client-smoke/legacy/client/legacy_summary.json
output/runs/legacy-check-client-smoke/legacy/client/failures.json
output/runs/legacy-check-client-smoke/legacy/client/command_history.json
```

- [ ] **Step 6: Commit wrapper changes**

Run:

```bash
git add tools/run_legacy_suite.py tests/unit/test_run_legacy_suite.py
git commit -m "feat: add legacy suite wrapper"
```

Expected: commit succeeds.

---

### Task 6: Update CI Artifact Contract

**Files:**
- Modify: `Jenkinsfile`
- Modify: `tests/unit/test_jenkinsfile_contract.py`

- [ ] **Step 1: Add failing Jenkins artifact assertions**

Modify `tests/unit/test_jenkinsfile_contract.py` artifact list to include:

```python
"output/runs/**/legacy/**/*.json",
"output/runs/**/legacy/**/allure-results/**",
```

- [ ] **Step 2: Run Jenkins contract test to verify failure**

Run:

```bash
pytest tests/unit/test_jenkinsfile_contract.py -v
```

Expected: fails because Jenkinsfile does not archive legacy artifacts.

- [ ] **Step 3: Update Jenkins artifact archive list**

Add these entries in `archiveArtifacts.artifacts`:

```groovy
'output/runs/**/legacy/**/*.json',
'output/runs/**/legacy/**/allure-results/**'
```

- [ ] **Step 4: Run Jenkins contract test**

Run:

```bash
pytest tests/unit/test_jenkinsfile_contract.py -v
```

Expected: passes.

- [ ] **Step 5: Commit CI artifact update**

Run:

```bash
git add Jenkinsfile tests/unit/test_jenkinsfile_contract.py
git commit -m "ci: archive legacy suite artifacts"
```

Expected: commit succeeds.

---

### Task 7: Document Legacy Usage

**Files:**
- Modify: `README.md`
- Test: `tests/unit/test_legacy_migration_contract.py`

- [ ] **Step 1: Add failing README assertions**

Add to `tests/unit/test_legacy_migration_contract.py`:

```python
def test_readme_documents_legacy_runner():
    content = Path("README.md").read_text(encoding="utf-8")

    assert "tools/run_legacy_suite.py" in content
    assert "legacy/dingofs_integration_test" in content
    assert "output/runs/<run_id>/legacy/<module>/" in content
```

- [ ] **Step 2: Run README test to verify failure**

Run:

```bash
pytest tests/unit/test_legacy_migration_contract.py::test_readme_documents_legacy_runner -v
```

Expected: fails because README does not document the legacy runner.

- [ ] **Step 3: Add README section**

Append this section to `README.md`:

```markdown
## Legacy 兼容测试入口

源项目 `/mnt/disk1/sunx-ai/auto/dingofs-integration-test` 的历史测试资产迁入到 `legacy/dingofs_integration_test/`。当前项目仍然是主框架；legacy 入口用于兼容运行 quota、client、cache_node、fault 模块的旧 YAML 用例。

本地结构校验示例：

```bash
python3 tools/run_legacy_suite.py client \
  --env env_40_dingofs \
  --run-level smoke \
  --check \
  --run-id legacy-check-client-smoke
```

真实环境执行示例：

```bash
python3 tools/run_legacy_suite.py client \
  --env env_40_dingofs \
  --run-level smoke \
  --run-id legacy-real-client-smoke
```

输出目录：

```text
output/runs/<run_id>/legacy/<module>/
  legacy_args.json
  legacy_summary.json
  failures.json
  command_history.json
  allure-results/
```

legacy 历史 `log/` 和 `allure-results/` 目录不入库；每次运行的诊断信息都会重新生成到 `output/runs/<run_id>/legacy/<module>/`。
```

- [ ] **Step 4: Run README test**

Run:

```bash
pytest tests/unit/test_legacy_migration_contract.py -v
```

Expected: passes.

- [ ] **Step 5: Run full local verification**

Run:

```bash
pytest tests/unit legacy/dingofs_integration_test/tests -v
python3 tools/run_legacy_suite.py client --env env_40_dingofs --run-level smoke --check --run-id legacy-check-client-smoke
```

Expected: both commands exit `0`.

- [ ] **Step 6: Commit docs**

Run:

```bash
git add README.md tests/unit/test_legacy_migration_contract.py
git commit -m "docs: document legacy suite migration"
```

Expected: commit succeeds.

---

## Self-Review

Spec coverage:

- Legacy subproject isolation is covered by Tasks 1 and 5.
- Runtime artifact exclusion is covered by Task 2.
- Dependency merge is covered by Task 2.
- Structured legacy output is covered by Tasks 3, 4, and 5.
- Wrapper subprocess isolation is covered by Task 5.
- CI artifact archival is covered by Task 6.
- User-facing commands and output paths are covered by Task 7.

Placeholder scan:

- The plan uses fixed file paths, exact commands, and concrete code blocks for created files.
- The plan contains no unresolved placeholder tokens or open implementation decisions.

Type consistency:

- `StepResult.command_history` is added before `json_reporter.py` reads it.
- `run_tests.py --json-output-dir` is implemented before `tools/run_legacy_suite.py` depends on it.
- `legacy_summary.json` keys match the approved design: `run_id`, `module`, `env`, `case_filter`, `run_level`, `status`, counts, `cases`, and `artifacts`.

# Allure Exporter Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Export existing `output/runs/<run_id>` summaries into Allure raw result files without changing the real test execution path.

**Architecture:** Add a pure report adapter under `framework/report/allure_exporter.py` that reads `run_summary.json` and scenario `summary.json` files, then writes Allure-compatible `*-result.json`, attachments, and metadata files. Add `tools/export_allure.py` as a standalone CLI and optional `tools/run_matrix.py --export-allure` integration after real runs complete.

**Tech Stack:** Python standard library JSON/pathlib/uuid/hashlib/shutil/argparse, existing summary JSON format, pytest.

---

## File Structure And Responsibilities

- Create `framework/report/allure_exporter.py`: convert run/scenario summaries into Allure result files.
- Create `tools/export_allure.py`: standalone CLI for historical or current run directories.
- Modify `tools/run_matrix.py`: optional post-run Allure export via `--export-allure` or `--allure-results`.
- Create `tests/unit/test_allure_exporter.py`: unit tests for conversion, health-only, attachments, and missing `run_summary.json` fallback.
- Modify `tests/unit/test_run_matrix_cli.py`: verify `run_matrix.py` calls the exporter when requested.

## Task 1: Allure Exporter

- [x] **Step 1: Write failing exporter tests**

Create tests that build a temporary `run_summary.json`, scenario `summary.json`, result artifact, and lifecycle artifact, then assert Allure result JSON files are produced with labels, parameters, mapped statuses, and copied attachments.

- [x] **Step 2: Run red exporter tests**

Run:

```bash
pytest -q tests/unit/test_allure_exporter.py
```

Expected: fail because `framework.report.allure_exporter` does not exist.

- [x] **Step 3: Implement exporter**

Implement `export_run_to_allure(run_dir: Path, results_dir: Path | None = None, clean: bool = True) -> Path`.

- [x] **Step 4: Run green exporter tests**

Run the same focused exporter test. Expected: pass.

## Task 2: Export CLI

- [x] **Step 1: Add CLI tests or focused command verification**

Exercise `tools/export_allure.py --run-dir <tmp-run-dir>` and assert the expected output directory is written.

- [x] **Step 2: Implement CLI**

Add `--run-id`, `--run-dir`, `--output-dir`, and `--no-clean`.

- [x] **Step 3: Run focused CLI/export tests**

Run:

```bash
pytest -q tests/unit/test_allure_exporter.py
```

Expected: pass.

## Task 3: run_matrix Integration

- [x] **Step 1: Write failing run_matrix test**

Add a test proving `--real --scenario ... --export-allure` calls `export_run_to_allure()` with the current run directory and default `allure-results` directory.

- [x] **Step 2: Run red run_matrix test**

Run:

```bash
pytest -q tests/unit/test_run_matrix_cli.py::test_run_matrix_real_mode_exports_allure_results_when_requested
```

Expected: fail because the flag does not exist.

- [x] **Step 3: Implement run_matrix optional export**

Add `--export-allure` and `--allure-results`. After real execution and summary writing, call the exporter only when one of those flags is present.

- [x] **Step 4: Run green run_matrix test**

Run the focused test. Expected: pass.

## Task 4: Verification

- [x] **Step 1: Run focused tests**

```bash
pytest -q tests/unit/test_allure_exporter.py tests/unit/test_run_matrix_cli.py::test_run_matrix_real_mode_exports_allure_results_when_requested
```

- [x] **Step 2: Run full unit suite**

```bash
pytest -q
```

- [x] **Step 3: Export real existing smoke run**

```bash
python3 tools/export_allure.py --run-id real-suite-smoke-config-20260526
```

Expected: `output/runs/real-suite-smoke-config-20260526/allure-results` exists and contains Allure result JSON files.

## Task 5: One-Command HTML Report

- [x] **Step 1: Write failing CLI tests**

Add tests proving `tools/generate_allure_report.py --run-id <run_id>` exports raw
results, invokes `allure generate`, validates `index.html`, and falls back to
`npx --yes allure-commandline` when `allure` is not on `PATH`.

- [x] **Step 2: Implement one-command report tool**

Create `tools/generate_allure_report.py` with `--run-id`, `--run-dir`,
`--results-dir`, `--report-dir`, `--no-clean`, and `--no-export`.

- [x] **Step 3: Verify focused tests**

Run:

```bash
pytest -q tests/unit/test_allure_exporter.py
```

Expected: pass.

- [x] **Step 4: Generate existing smoke HTML report**

Run:

```bash
python3 tools/generate_allure_report.py --run-id real-suite-smoke-config-20260526
```

Expected: `output/runs/real-suite-smoke-config-20260526/allure-report/index.html`
exists.

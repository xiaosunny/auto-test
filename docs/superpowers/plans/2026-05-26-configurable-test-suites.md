# Configurable Test Suites Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move test suite definitions from hardcoded Python lists into `config/scenarios.yaml` and define purpose-driven suites.

**Architecture:** Extend scenario config loading with a `suites` mapping while keeping scenarios as the source for executable profiles/cases. `tools/run_matrix.py --suite` should accept any suite name from config, resolve `scenarios: "*"`, validate references, and write run summaries using the requested suite name.

**Tech Stack:** Python 3.10+, PyYAML, pytest.

---

## File Structure And Responsibilities

- Modify `framework/config/models.py`: add `TestSuiteConfig` and include suites in `ScenariosConfig`.
- Modify `framework/config/loader.py`: load and validate optional `suites` mapping from `config/scenarios.yaml`.
- Modify `tools/run_matrix.py`: remove hardcoded `CORE_SUITE_SCENARIOS`/`FULL_SUITE_SCENARIOS` selection and resolve suites from loaded config.
- Modify `config/scenarios.yaml`: add `smoke`, `core`, `remote`, `local`, `two-tier`, `fault`, and `full`.
- Modify `tests/unit/test_config_loader.py`: cover suite loading, `scenarios: "*"`, and bad suite references.
- Modify `tests/unit/test_run_matrix_cli.py`: cover configured suite names beyond `core/full`.

## Task 1: Scenario Config Suite Model

- [x] **Step 1: Write failing loader tests**

Add tests proving `load_scenarios()` loads:

```yaml
suites:
  smoke:
    description: Smoke
    scenarios:
      - no-cache
  full:
    scenarios: "*"
```

and rejects a suite referencing a missing scenario.

- [x] **Step 2: Run red loader tests**

Run:

```bash
pytest -q tests/unit/test_config_loader.py::test_scenarios_loader_preserves_configured_suites tests/unit/test_config_loader.py::test_scenarios_loader_rejects_suite_with_unknown_scenario
```

Expected: fail because `ScenariosConfig` has no `suites` attribute or unknown suite validation does not exist.

- [x] **Step 3: Implement suite model and loader**

Add:

```python
@dataclass(frozen=True)
class TestSuiteConfig:
    name: str
    description: str
    scenarios: list[str] | str
```

and `suites: dict[str, TestSuiteConfig]` to `ScenariosConfig`.

- [x] **Step 4: Run green loader tests**

Run the same focused loader tests. Expected: pass.

## Task 2: CLI Suite Resolution

- [x] **Step 1: Write failing CLI tests**

Add tests proving `--suite smoke` selects a configured suite and `--suite full` with `scenarios: "*"` selects all scenario items from the config.

- [x] **Step 2: Run red CLI tests**

Run:

```bash
pytest -q tests/unit/test_run_matrix_cli.py::test_run_matrix_real_mode_uses_configured_suite tests/unit/test_run_matrix_cli.py::test_run_matrix_real_mode_suite_star_selects_all_scenarios
```

Expected: fail because argparse only accepts `core`/`full` and selection is hardcoded.

- [x] **Step 3: Implement CLI suite lookup**

Remove argparse `choices=("core", "full")`, resolve `args.suite` from `scenarios.suites`, and preserve `--scenario` behavior.

- [x] **Step 4: Run green CLI tests**

Run the focused CLI tests. Expected: pass.

## Task 3: Config Suites

- [x] **Step 1: Add suites to `config/scenarios.yaml`**

Add the final suite mapping:

```yaml
suites:
  smoke:
    scenarios: [no-cache, remote-read-cache]
  core:
    scenarios: [no-cache, remote-read-cache, remote-write-fill, remote-cache-node-recover]
  remote:
    scenarios: [remote-read-cache, remote-write-fill, remote-prefetch, remote-cache-node-recover]
  local:
    scenarios: [local-read-cache, local-stage, local-read-stage]
  two-tier:
    scenarios: [two-tier-cache, two-tier-stage-fill]
  fault:
    scenarios: [remote-cache-node-recover]
  full:
    scenarios: "*"
```

- [x] **Step 2: Validate config**

Run:

```bash
python3 tools/validate_config.py --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --scenarios config/scenarios.yaml
```

Expected: exit 0.

- [x] **Step 3: Run full unit suite**

Run:

```bash
pytest -q
```

Expected: all tests pass.

## Task 4: Real Smoke

- [x] **Step 1: Run configured smoke suite**

Run:

```bash
python3 tools/run_matrix.py --real --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --suite smoke --run-id real-suite-smoke-config-20260526
```

Expected: exit 0 and two scenarios run.

- [x] **Step 2: Run post-smoke health-only**

Run:

```bash
python3 tools/run_matrix.py --real --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --suite smoke --health-only --run-id real-health-only-after-suite-config-20260526
```

Expected: exit 0 and two scenarios report `health-only passed`.

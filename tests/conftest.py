from __future__ import annotations

from pathlib import Path


def pytest_addoption(parser):
    parser.addoption(
        "--case",
        action="append",
        default=[],
        help="YAML case path to execute",
    )


def pytest_generate_tests(metafunc):
    if "case_path" not in metafunc.fixturenames:
        return
    case_args = metafunc.config.getoption("--case")
    if case_args:
        paths = [Path(p) for p in case_args]
    else:
        paths = [Path("testcases/no_cache/baseline_io.yaml")]
    metafunc.parametrize("case_path", paths, ids=[p.stem for p in paths])

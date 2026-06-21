from framework.case.executor import CaseExecutor
from framework.case.loader import CaseSpec, StepSpec, VerifySpec
from framework.case.registry import ActionRegistry, VerifierRegistry
from framework.orchestrator.lifecycle import contains_disruptive_action


def test_case_with_disruptive_action_forces_exclusive_execution():
    actions = ActionRegistry()
    verifiers = VerifierRegistry()
    actions.register(
        "cache.stop_node",
        lambda ctx, params: {"node": params["cache_node"]},
        disruptive=True,
    )
    verifiers.register("success", lambda ctx, params: True)
    case = CaseSpec(
        id="c1",
        title="disruptive",
        parallel_safe=True,
        steps=[
            StepSpec(
                name="stop",
                action="cache.stop_node",
                params={"cache_node": "cache-1"},
                verify=[VerifySpec(type="success")],
            )
        ],
    )

    executor = CaseExecutor(actions, verifiers)

    assert executor.execution_mode(case) == "exclusive"


def test_executor_stores_step_output_and_runs_verifier():
    actions = ActionRegistry()
    verifiers = VerifierRegistry()
    actions.register(
        "file.write", lambda ctx, params: {"md5": "abc", "path": params["path"]}
    )
    verifiers.register(
        "md5_equal", lambda ctx, params: params["actual"] == params["expected"]
    )
    case = CaseSpec(
        id="c2",
        title="write",
        variables={"path": "{run_dir}/a.bin"},
        steps=[
            StepSpec(
                name="write",
                action="file.write",
                params={"path": "{variables.path}"},
                output="written",
                verify=[
                    VerifySpec(
                        type="md5_equal",
                        params={"actual": "{written.md5}", "expected": "abc"},
                    )
                ],
            )
        ],
    )

    result = CaseExecutor(actions, verifiers).run(case, {"run_dir": "/tmp/run"})

    assert result["status"] == "passed"
    assert result["outputs"]["written"]["path"] == "/tmp/run/a.bin"


def test_non_parallel_case_uses_serial_execution():
    actions = ActionRegistry()
    actions.register("file.write", lambda ctx, params: {})
    case = CaseSpec(
        id="c3",
        title="serial",
        steps=[StepSpec(name="write", action="file.write")],
    )

    assert CaseExecutor(actions, VerifierRegistry()).execution_mode(case) == "serial"


def test_lifecycle_helper_detects_known_disruptive_actions():
    assert contains_disruptive_action(["file.write", "cache.stop_node"])
    assert not contains_disruptive_action(["file.write", "file.read"])

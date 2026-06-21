from __future__ import annotations

from typing import Any

from framework.case.context import CaseContext
from framework.case.loader import CaseSpec
from framework.case.registry import ActionRegistry, VerifierRegistry
from framework.case.variables import resolve_value


class CaseExecutor:
    def __init__(self, actions: ActionRegistry, verifiers: VerifierRegistry):
        self.actions = actions
        self.verifiers = verifiers

    def execution_mode(self, case: CaseSpec) -> str:
        for step in case.steps:
            if self.actions.get(step.action).disruptive:
                return "exclusive"
        return "parallel" if case.parallel_safe else "serial"

    def run(self, case: CaseSpec, base_context: dict[str, Any]) -> dict[str, Any]:
        context = CaseContext(values={**base_context, "variables": case.variables})
        step_results: list[dict[str, Any]] = []
        try:
            for step in case.steps:
                resolved_params = resolve_value(step.params, context.as_mapping())
                action = self.actions.get(step.action)
                output = action.handler(context.as_mapping(), resolved_params) or {}
                if step.output:
                    context.outputs[step.output] = output

                verify_results = []
                for verify in step.verify:
                    verify_params = resolve_value(verify.params, context.as_mapping())
                    verifier = self.verifiers.get(verify.type)
                    ok = bool(verifier.handler(context.as_mapping(), verify_params))
                    verify_results.append({"type": verify.type, "passed": ok})
                    if not ok:
                        return {
                            "status": "failed",
                            "failed_step": step.name,
                            "verify_results": verify_results,
                            "outputs": context.outputs,
                        }

                step_results.append(
                    {"name": step.name, "action": step.action, "verify": verify_results}
                )
            return {"status": "passed", "steps": step_results, "outputs": context.outputs}
        except Exception as exc:
            return {
                "status": "failed",
                "error": f"{type(exc).__name__}: {exc}",
                "outputs": context.outputs,
            }

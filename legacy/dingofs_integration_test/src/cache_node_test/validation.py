"""Cache node testcase validation helpers."""

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Set


@dataclass
class ValidationIssue:
    severity: str
    case_path: str
    message: str
    step_index: int = 0
    step_name: str = ""

    def format(self) -> str:
        location = self.case_path
        if self.step_index:
            location += f":step {self.step_index}"
        if self.step_name:
            location += f":{self.step_name}"
        return f"[{self.severity.upper()}] {location}: {self.message}"


@dataclass
class ValidationSummary:
    total_cases: int = 0
    issues: List[ValidationIssue] = field(default_factory=list)

    @property
    def errors(self) -> List[ValidationIssue]:
        return [issue for issue in self.issues if issue.severity == "error"]

    @property
    def warnings(self) -> List[ValidationIssue]:
        return [issue for issue in self.issues if issue.severity == "warning"]

    @property
    def success(self) -> bool:
        return not self.errors


class CacheNodeVerifySchemaRegistry:
    """Supported verify keys for cache-node steps that use verify blocks."""

    START_EXPECT_FAIL_KEYS = {
        "process_not_running",
        "candidate_member_absent",
        "member_id",
        "member_id_count",
        "output_contains",
        "output_contains_any",
        "failure_reason_contains_any",
        "failure_reason_window_s",
    }
    CACHE_VAR_KEYS = {"expected_value"}
    CACHE_LOG_KEYS = {"pattern", "regex"}

    def __init__(self):
        self._schemas: Dict[str, Set[str]] = {
            "start_cache_expect_fail": set(self.START_EXPECT_FAIL_KEYS),
            "check_cache_var": set(self.CACHE_VAR_KEYS),
            "check_cache_log": set(self.CACHE_LOG_KEYS),
        }

    def validate(self, step_name: str, verify: Optional[Dict[str, Any]]) -> Optional[str]:
        if verify is None or verify == {}:
            return None
        if not isinstance(verify, dict):
            return "verify must be a mapping"
        if step_name not in self._schemas:
            return None

        allowed = self._schemas[step_name]
        unknown = set(verify.keys()) - allowed
        if not unknown:
            return None

        return (
            f"unsupported verify key(s): {', '.join(sorted(unknown))}; "
            f"allowed for {step_name}: {', '.join(sorted(allowed))}"
        )


class CacheNodeCaseValidator:
    """Validate cache-node testcases without running remote commands."""

    ALLOWED_RUN_LEVELS = {"smoke", "regression", "nightly"}

    def __init__(
        self,
        handlers: Dict[str, Any],
        strict_verify: bool = False,
    ):
        self.handlers = handlers
        self.strict_verify = strict_verify
        self.verify_registry = CacheNodeVerifySchemaRegistry()

    def validate_cases(self, case_items: Iterable[tuple]) -> ValidationSummary:
        summary = ValidationSummary()
        seen_names: Dict[str, str] = {}
        seen_case_ids: Dict[str, str] = {}

        for case_path, test_case, load_error in case_items:
            summary.total_cases += 1
            if load_error:
                summary.issues.append(ValidationIssue(
                    severity="error",
                    case_path=case_path,
                    message=f"failed to load testcase: {load_error}",
                ))
                continue

            self._validate_case_identity(summary, case_path, test_case, seen_names, seen_case_ids)

            if not test_case.steps:
                summary.issues.append(ValidationIssue(
                    severity="error",
                    case_path=case_path,
                    message="steps must not be empty",
                ))
                continue

            for step_index, step in enumerate(test_case.steps, 1):
                self._validate_step(summary, case_path, step_index, step)

        return summary

    def _validate_case_identity(
        self,
        summary: ValidationSummary,
        case_path: str,
        test_case: Any,
        seen_names: Dict[str, str],
        seen_case_ids: Dict[str, str],
    ) -> None:
        metadata = test_case.metadata or {}
        case_id = str(metadata.get("case_id", "")).strip()
        case_name = str(test_case.case_name or "").strip()
        run_level = str(metadata.get("run_level", "")).strip()

        if not case_id:
            summary.issues.append(ValidationIssue(
                severity="error",
                case_path=case_path,
                message="case_id is required",
            ))
        elif case_id in seen_case_ids:
            summary.issues.append(ValidationIssue(
                severity="error",
                case_path=case_path,
                message=f"duplicate case_id also used by {seen_case_ids[case_id]}",
            ))
        else:
            seen_case_ids[case_id] = case_path

        if not case_name:
            summary.issues.append(ValidationIssue(
                severity="error",
                case_path=case_path,
                message="case_name is required",
            ))
        elif case_name in seen_names:
            summary.issues.append(ValidationIssue(
                severity="error",
                case_path=case_path,
                message=f"duplicate case_name also used by {seen_names[case_name]}",
            ))
        else:
            seen_names[case_name] = case_path

        if not run_level:
            summary.issues.append(ValidationIssue(
                severity="error",
                case_path=case_path,
                message="run_level is required",
            ))
        elif run_level not in self.ALLOWED_RUN_LEVELS:
            summary.issues.append(ValidationIssue(
                severity="error",
                case_path=case_path,
                message=(
                    f"invalid run_level: {run_level}; "
                    f"allowed: {', '.join(sorted(self.ALLOWED_RUN_LEVELS))}"
                ),
            ))

    def _validate_step(
        self,
        summary: ValidationSummary,
        case_path: str,
        step_index: int,
        step: Dict[str, Any],
    ) -> None:
        if not isinstance(step, dict):
            summary.issues.append(ValidationIssue(
                severity="error",
                case_path=case_path,
                step_index=step_index,
                message="step must be a mapping",
            ))
            return

        step_name = step.get("step_name", "")
        if not step_name:
            summary.issues.append(ValidationIssue(
                severity="error",
                case_path=case_path,
                step_index=step_index,
                message="step_name is required",
            ))
            return

        if step_name not in self.handlers:
            summary.issues.append(ValidationIssue(
                severity="error",
                case_path=case_path,
                step_index=step_index,
                step_name=step_name,
                message=f"unknown step_name: {step_name}",
            ))
            return

        params = step.get("parameter") or {}
        if not isinstance(params, dict):
            summary.issues.append(ValidationIssue(
                severity="error",
                case_path=case_path,
                step_index=step_index,
                step_name=step_name,
                message="parameter must be a mapping",
            ))
            return

        verify_error = self.verify_registry.validate(step_name, step.get("verify"))
        if verify_error:
            summary.issues.append(ValidationIssue(
                severity="error" if self.strict_verify else "warning",
                case_path=case_path,
                step_index=step_index,
                step_name=step_name,
                message=verify_error,
            ))

        self._validate_step_contract(summary, case_path, step_index, step_name, params, step)

    def _validate_step_contract(
        self,
        summary: ValidationSummary,
        case_path: str,
        step_index: int,
        step_name: str,
        params: Dict[str, Any],
        step: Dict[str, Any],
    ) -> None:
        if step_name in {"start_cache", "start_cache_expect_fail"}:
            allowed_modes = {"conf", "args"} if step_name == "start_cache" else {"args"}
            mode = str(params.get("mode", "conf" if step_name == "start_cache" else "args")).lower()
            if mode not in allowed_modes:
                summary.issues.append(ValidationIssue(
                    severity="error",
                    case_path=case_path,
                    step_index=step_index,
                    step_name=step_name,
                    message=f"invalid mode: {mode}; allowed: {', '.join(sorted(allowed_modes))}",
                ))

        if step_name == "check_cache_var" and not params.get("var_name"):
            summary.issues.append(ValidationIssue(
                severity="error",
                case_path=case_path,
                step_index=step_index,
                step_name=step_name,
                message="var_name is required",
            ))

        if step_name == "check_cache_log":
            verify = step.get("verify") or {}
            if not isinstance(verify, dict) or not verify.get("pattern"):
                summary.issues.append(ValidationIssue(
                    severity="error",
                    case_path=case_path,
                    step_index=step_index,
                    step_name=step_name,
                    message="verify.pattern is required",
                ))

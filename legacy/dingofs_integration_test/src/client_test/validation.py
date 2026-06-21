"""Client testcase validation helpers.

The validator is intentionally local-only: it validates YAML structure,
registered step names, basic step contracts, and supported verify keys without
running remote commands.
"""

import re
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


class VerifySchemaRegistry:
    """Central source of supported verify keys by client step."""

    FIO_KEYS = {
        "bw_mb_min",
        "bw_mb_max",
        "iops_min",
        "iops_max",
        "lat_us_max",
    }
    DD_PERF_KEYS = {
        "bw_mb_min",
        "bw_mb_max",
        "iops_min",
        "iops_max",
    }

    CACHE_MEMBER_KEYS = {"total_count", "online_count"}
    DISK_USAGE_KEYS = {"free_ratio_max", "available_ratio_max", "used_ratio_min"}
    CACHE_DISK_DIR_RATIO_KEYS = {"expected_sizes_mb", "tolerance", "min_total_used_mb"}
    MOUNT_EXPECT_FAIL_KEYS = {"stderr_contains", "stdout_contains"}
    CLIENT_VAR_KEYS = {"expected_value"}
    CLIENT_LOG_KEYS = {"pattern"}
    CACHE_USAGE_DELTA_FIXED_KEYS = {
        "total_delta_gt",
        "total_delta_ge",
        "total_delta_lt",
        "total_delta_le",
        "total_delta_eq",
        "total_current_gt",
        "total_current_ge",
        "total_current_lt",
        "total_current_le",
        "total_current_eq",
    }

    def __init__(self, stats_keys: Iterable[str]):
        self.stats_keys = set(stats_keys)
        self._schemas: Dict[str, Set[str]] = {
            "dd_write_with_verify": set(self.stats_keys) | set(self.DD_PERF_KEYS),
            "dd_read_with_verify": set(self.stats_keys) | set(self.DD_PERF_KEYS),
            "fio_write": set(self.FIO_KEYS),
            "fio_read": set(self.FIO_KEYS),
            "fio_write_clients": set(self.FIO_KEYS),
            "fio_read_clients": set(self.FIO_KEYS),
            "fio_mixed_clients": set(self.FIO_KEYS),
            "verify_cache_member": set(self.CACHE_MEMBER_KEYS),
            "check_test_disk_usage": set(self.DISK_USAGE_KEYS),
            "check_local_disk_usage": set(self.DISK_USAGE_KEYS),
            "mount_client_expect_fail": set(self.MOUNT_EXPECT_FAIL_KEYS),
            "check_client_var": set(self.CLIENT_VAR_KEYS),
            "check_client_log": set(self.CLIENT_LOG_KEYS),
            "capture_cache_usage": set(),
            "verify_cache_usage_delta": set(self.CACHE_USAGE_DELTA_FIXED_KEYS),
            "verify_cache_disk_dir_size_ratio": set(self.CACHE_DISK_DIR_RATIO_KEYS),
            "mutate_file": set(),
            "verify_file_absent": set(),
        }

    @staticmethod
    def _is_cache_usage_delta_key(key: str) -> bool:
        if key in VerifySchemaRegistry.CACHE_USAGE_DELTA_FIXED_KEYS:
            return True
        return bool(re.fullmatch(
            r"cache\d+(?:_cache\d+)*_(?:delta|current)_(?:gt|ge|lt|le|eq)",
            str(key),
        ))

    def allowed_keys(self, step_name: str) -> Set[str]:
        return set(self._schemas.get(step_name, set()))

    def unknown_keys(self, step_name: str, verify: Optional[Dict[str, Any]]) -> Set[str]:
        if not verify:
            return set()
        if step_name == "verify_cache_usage_delta":
            return {
                key for key in verify.keys()
                if not self._is_cache_usage_delta_key(str(key))
            }
        allowed = self.allowed_keys(step_name)
        return set(verify.keys()) - allowed

    def validate(self, step_name: str, verify: Optional[Dict[str, Any]]) -> Optional[str]:
        if verify is None or verify == {}:
            return None
        if not isinstance(verify, dict):
            return "verify must be a mapping"
        unknown = self.unknown_keys(step_name, verify)
        if not unknown:
            return None
        allowed = sorted(self.allowed_keys(step_name))
        allowed_text = ", ".join(allowed) if allowed else "<none>"
        return (
            f"unsupported verify key(s): {', '.join(sorted(unknown))}; "
            f"allowed for {step_name}: {allowed_text}"
        )


class ClientCaseValidator:
    """Validate expanded client testcases against executor contracts."""

    ALLOWED_RUN_LEVELS = {"smoke", "regression", "nightly"}
    FIO_STEPS = {
        "fio_write",
        "fio_read",
        "fio_write_clients",
        "fio_read_clients",
        "fio_mixed_clients",
    }
    FIO_RUNTIME_TIMEOUT_BUFFER_SECONDS = 60
    FIO_LARGE_SIZE_GIB = 20
    FIO_VERY_LARGE_SIZE_GIB = 100
    FIO_VERY_LARGE_MIN_TIMEOUT_SECONDS = 1200
    IO_STEPS = {
        "dd_write",
        "dd_read",
        "dd_write_with_verify",
        "dd_read_with_verify",
        "fio_write",
        "fio_read",
        "fio_write_clients",
        "fio_read_clients",
        "fio_mixed_clients",
        "mutate_file",
        "verify_file_absent",
    }
    MOUNT_REQUIRED_STEPS = IO_STEPS | {
        "cleanup_client_data",
        "cleanup_clients_data",
        "drop_page_cache",
        "clear_local_cache_via_api",
        "check_client_var",
        "check_client_log",
        "kill_client",
        "smooth_upgrade_client",
        "verify_client_process_exe",
        "verify_client_exited",
    }
    CACHE_MUTATING_STEPS = {
        "start_cache",
        "stop_cache",
        "cleanup_cache_members",
        "start_isolated_cache",
        "stop_isolated_cache",
        "cleanup_isolated_cache_members",
        "set_cache_weight",
        "restore_cache_cluster",
        "clear_remote_cache_via_api",
    }

    def __init__(
        self,
        handlers: Dict[str, Any],
        verify_registry: VerifySchemaRegistry,
        strict_verify: bool = False,
        require_case_metadata: bool = False,
    ):
        self.handlers = handlers
        self.verify_registry = verify_registry
        self.strict_verify = strict_verify
        self.require_case_metadata = require_case_metadata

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

            if not test_case.case_name:
                summary.issues.append(ValidationIssue(
                    severity="error",
                    case_path=case_path,
                    message="case_name is required",
                ))
            elif test_case.case_name in seen_names:
                summary.issues.append(ValidationIssue(
                    severity="error",
                    case_path=case_path,
                    message=f"duplicate case_name also used by {seen_names[test_case.case_name]}",
                ))
            else:
                seen_names[test_case.case_name] = case_path

            if self.require_case_metadata:
                self._validate_case_metadata(summary, case_path, test_case, seen_case_ids)

            if not test_case.steps:
                summary.issues.append(ValidationIssue(
                    severity="error",
                    case_path=case_path,
                    message="steps must not be empty",
                ))
                continue

            for step_index, step in enumerate(test_case.steps, 1):
                self._validate_step(summary, case_path, step_index, step)
            self._validate_case_flow(summary, case_path, test_case)

        return summary

    def _validate_case_metadata(
        self,
        summary: ValidationSummary,
        case_path: str,
        test_case: Any,
        seen_case_ids: Dict[str, str],
    ) -> None:
        metadata = test_case.metadata or {}
        case_id = str(metadata.get("case_id", "")).strip()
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

        if not run_level:
            summary.issues.append(ValidationIssue(
                severity="error",
                case_path=case_path,
                message="run_level is required",
            ))
        elif run_level not in self.ALLOWED_RUN_LEVELS:
            allowed = ", ".join(sorted(self.ALLOWED_RUN_LEVELS))
            summary.issues.append(ValidationIssue(
                severity="error",
                case_path=case_path,
                message=f"invalid run_level: {run_level}; allowed: {allowed}",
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
        if step_name == "mount_client":
            mode = params.get("mode", "conf")
            if mode not in {"conf", "args", "basic"}:
                summary.issues.append(ValidationIssue(
                    severity="error",
                    case_path=case_path,
                    step_index=step_index,
                    step_name=step_name,
                    message=f"invalid mount mode: {mode}",
                ))

        if step_name == "mount_client_expect_fail":
            mode = params.get("mode", "conf")
            if mode not in {"conf", "args", "basic"}:
                summary.issues.append(ValidationIssue(
                    severity="error",
                    case_path=case_path,
                    step_index=step_index,
                    step_name=step_name,
                    message=f"invalid mount mode: {mode}",
                ))

        if step_name == "fio_mixed_clients":
            operations = params.get("operations")
            if not isinstance(operations, list) or not operations:
                summary.issues.append(ValidationIssue(
                    severity="error",
                    case_path=case_path,
                    step_index=step_index,
                    step_name=step_name,
                    message="operations must be a non-empty list",
                ))
                return
            for op_index, operation in enumerate(operations, 1):
                if not isinstance(operation, dict):
                    summary.issues.append(ValidationIssue(
                        severity="error",
                        case_path=case_path,
                        step_index=step_index,
                        step_name=step_name,
                        message=f"operation {op_index} must be a mapping",
                    ))
                    continue
                op_name = operation.get("op", operation.get("operation"))
                if not op_name:
                    rw_mode = str(operation.get("rw", params.get("rw", ""))).lower()
                    if "write" in rw_mode:
                        op_name = "write"
                    elif "read" in rw_mode:
                        op_name = "read"
                if op_name not in {"read", "write"}:
                    summary.issues.append(ValidationIssue(
                        severity="error",
                        case_path=case_path,
                        step_index=step_index,
                        step_name=step_name,
                        message=f"operation {op_index} op must be read or write",
                    ))
                if not operation.get("client"):
                    summary.issues.append(ValidationIssue(
                        severity="error",
                        case_path=case_path,
                        step_index=step_index,
                        step_name=step_name,
                        message=f"operation {op_index} requires client",
                    ))
                if not operation.get("filename"):
                    summary.issues.append(ValidationIssue(
                        severity="error",
                        case_path=case_path,
                        step_index=step_index,
                        step_name=step_name,
                        message=f"operation {op_index} requires filename",
                    ))

        if step_name == "check_client_var" and not params.get("var_name"):
            summary.issues.append(ValidationIssue(
                severity="error",
                case_path=case_path,
                step_index=step_index,
                step_name=step_name,
                message="var_name is required",
            ))

        if step_name == "check_client_log":
            verify = step.get("verify") or {}
            if not isinstance(verify, dict) or not verify.get("pattern"):
                summary.issues.append(ValidationIssue(
                    severity="error",
                    case_path=case_path,
                    step_index=step_index,
                    step_name=step_name,
                    message="verify.pattern is required",
                ))

        if step_name == "smooth_upgrade_client":
            mode = params.get("mode", "conf")
            if mode not in {"conf", "args", "basic"}:
                summary.issues.append(ValidationIssue(
                    severity="error",
                    case_path=case_path,
                    step_index=step_index,
                    step_name=step_name,
                    message=f"invalid mount mode: {mode}",
                ))

        if step_name in {"prepare_client_path", "cleanup_client_path"}:
            if not (params.get("path") or params.get("path_kind") or params.get("target") or params.get("kind")):
                summary.issues.append(ValidationIssue(
                    severity="error",
                    case_path=case_path,
                    step_index=step_index,
                    step_name=step_name,
                    message="path, path_kind, target, or kind is required",
                ))
            if step_name == "prepare_client_path":
                path_type = params.get("type", params.get("path_type", "directory"))
                if path_type not in {"directory", "file", "absent"}:
                    summary.issues.append(ValidationIssue(
                        severity="error",
                        case_path=case_path,
                        step_index=step_index,
                        step_name=step_name,
                        message=f"invalid path type: {path_type}",
                    ))

        if step_name == "mutate_file":
            operation = str(params.get("operation") or params.get("op") or "overwrite").strip().lower()
            if not params.get("filename"):
                summary.issues.append(ValidationIssue(
                    severity="error",
                    case_path=case_path,
                    step_index=step_index,
                    step_name=step_name,
                    message="filename is required",
                ))
            if operation not in {"overwrite", "append", "truncate", "unlink", "rename"}:
                summary.issues.append(ValidationIssue(
                    severity="error",
                    case_path=case_path,
                    step_index=step_index,
                    step_name=step_name,
                    message=f"invalid mutate operation: {operation}",
                ))
            if operation == "truncate" and not (params.get("size") or params.get("target_size")):
                summary.issues.append(ValidationIssue(
                    severity="error",
                    case_path=case_path,
                    step_index=step_index,
                    step_name=step_name,
                    message="truncate operation requires size",
                ))
            if operation == "rename" and not (params.get("target_filename") or params.get("target")):
                summary.issues.append(ValidationIssue(
                    severity="error",
                    case_path=case_path,
                    step_index=step_index,
                    step_name=step_name,
                    message="rename operation requires target_filename",
                ))

        if step_name == "verify_file_absent" and not params.get("filename"):
            summary.issues.append(ValidationIssue(
                severity="error",
                case_path=case_path,
                step_index=step_index,
                step_name=step_name,
                message="filename is required",
            ))

        if step_name in self.FIO_STEPS:
            self._validate_fio_timeout_contract(summary, case_path, step_index, step_name, params)

    def _add_timeout_policy_issue(
        self,
        summary: ValidationSummary,
        case_path: str,
        step_index: int,
        step_name: str,
        message: str,
    ) -> None:
        summary.issues.append(ValidationIssue(
            severity="error" if self.strict_verify else "warning",
            case_path=case_path,
            step_index=step_index,
            step_name=step_name,
            message=message,
        ))

    @staticmethod
    def _parse_positive_int(value: Any) -> Optional[int]:
        if value is None or value == "":
            return None
        try:
            number = int(value)
        except (TypeError, ValueError):
            return None
        return number if number > 0 else None

    @staticmethod
    def _parse_size_gib(value: Any) -> Optional[float]:
        if value is None or value == "":
            return None
        text = str(value).strip()
        match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)([A-Za-z]*)", text)
        if not match:
            return None

        number = float(match.group(1))
        unit = match.group(2).lower()
        if unit in {"", "b"}:
            return number / (1024 ** 3)
        if unit in {"k", "kb", "ki", "kib"}:
            return number / (1024 ** 2)
        if unit in {"m", "mb", "mi", "mib"}:
            return number / 1024
        if unit in {"g", "gb", "gi", "gib"}:
            return number
        if unit in {"t", "tb", "ti", "tib"}:
            return number * 1024
        return None

    def _validate_single_fio_timeout_contract(
        self,
        summary: ValidationSummary,
        case_path: str,
        step_index: int,
        step_name: str,
        params: Dict[str, Any],
        label: str = "",
    ) -> None:
        size_gib = self._parse_size_gib(params.get("size"))
        explicit_timeout = "fio_timeout" in params or "timeout" in params
        timeout_value = self._parse_positive_int(params.get("fio_timeout", params.get("timeout")))
        effective_timeout = timeout_value if timeout_value is not None else 600
        label_prefix = f"{label}: " if label else ""

        runtime = self._parse_positive_int(params.get("runtime"))
        if runtime is not None:
            min_runtime_timeout = runtime + self.FIO_RUNTIME_TIMEOUT_BUFFER_SECONDS
            if effective_timeout < min_runtime_timeout:
                self._add_timeout_policy_issue(
                    summary,
                    case_path,
                    step_index,
                    step_name,
                    f"{label_prefix}fio_timeout must be at least runtime + 60s "
                    f"(runtime={runtime}, fio_timeout={effective_timeout})",
                )

        if size_gib is None:
            return

        if size_gib >= self.FIO_LARGE_SIZE_GIB and not explicit_timeout:
            self._add_timeout_policy_issue(
                summary,
                case_path,
                step_index,
                step_name,
                f"{label_prefix}fio_timeout is required for fio size >= 20G "
                f"(size={params.get('size')})",
            )

        if size_gib >= self.FIO_VERY_LARGE_SIZE_GIB and effective_timeout < self.FIO_VERY_LARGE_MIN_TIMEOUT_SECONDS:
            self._add_timeout_policy_issue(
                summary,
                case_path,
                step_index,
                step_name,
                f"{label_prefix}fio_timeout must be >= 1200 for fio size >= 100G "
                f"(size={params.get('size')}, fio_timeout={effective_timeout})",
            )

    def _validate_fio_timeout_contract(
        self,
        summary: ValidationSummary,
        case_path: str,
        step_index: int,
        step_name: str,
        params: Dict[str, Any],
    ) -> None:
        if step_name != "fio_mixed_clients":
            self._validate_single_fio_timeout_contract(
                summary,
                case_path,
                step_index,
                step_name,
                params,
            )
            return

        common_params = {
            key: params[key]
            for key in ("size", "runtime", "fio_timeout", "timeout")
            if key in params
        }
        for op_index, operation in enumerate(params.get("operations") or [], 1):
            if not isinstance(operation, dict):
                continue
            op_params = dict(common_params)
            op_params.update({
                key: operation[key]
                for key in ("size", "runtime", "fio_timeout", "timeout")
                if key in operation
            })
            self._validate_single_fio_timeout_contract(
                summary,
                case_path,
                step_index,
                step_name,
                op_params,
                label=f"operation {op_index}",
            )

    @staticmethod
    def _is_client_io_case(case_path: str) -> bool:
        normalized = str(case_path).replace("\\", "/")
        return "/client_io/" in normalized or normalized.startswith("client_io/")

    @staticmethod
    def _as_client_list(value: Any, default: List[str]) -> List[str]:
        if value is None:
            return list(default)
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        if isinstance(value, (list, tuple, set)):
            return [str(item).strip() for item in value if str(item).strip()]
        return list(default)

    def _step_clients(self, step_name: str, params: Dict[str, Any]) -> List[str]:
        if step_name in {"mount_clients", "verify_clients", "fio_write_clients", "fio_read_clients",
                         "cleanup_clients_data", "stop_and_umount_clients"}:
            return self._as_client_list(params.get("clients"), ["fs1", "fs2"])
        if step_name == "fio_mixed_clients":
            clients = []
            for operation in params.get("operations") or []:
                if isinstance(operation, dict) and operation.get("client"):
                    clients.append(str(operation["client"]).strip())
            return clients or ["fs1"]
        return [str(params.get("client") or "fs1").strip()]

    @staticmethod
    def _case_declares_cache_mutation(metadata: Dict[str, Any]) -> bool:
        shared_cache_group = metadata.get("shared_cache_group")
        if isinstance(shared_cache_group, str):
            shared_cache_group = shared_cache_group.strip().lower() not in {"0", "false", "no", "off", ""}
        if shared_cache_group is False:
            return True
        return bool(metadata.get("cache_mutating") or metadata.get("cache_lifecycle"))

    @staticmethod
    def _truthy_param(value: Any) -> bool:
        if isinstance(value, bool):
            return value
        if value is None:
            return False
        return str(value).strip().lower() in {"1", "true", "yes", "on"}

    def _validate_case_flow(self, summary: ValidationSummary, case_path: str, test_case: Any) -> None:
        """Validate ordering and scenario-level contracts that single-step checks cannot see."""
        steps = test_case.steps or []
        metadata = test_case.metadata or {}
        client_io_case = self._is_client_io_case(case_path)
        mounted_clients: Set[str] = set()

        for step_index, step in enumerate(steps, 1):
            if not isinstance(step, dict):
                continue
            step_name = step.get("step_name", "")
            if step_name not in self.handlers:
                continue
            params = step.get("parameter") or {}
            if not isinstance(params, dict):
                continue

            if step_name == "mount_client":
                mounted_clients.update(self._step_clients(step_name, params))
                continue
            if step_name == "mount_clients":
                mounted_clients.update(self._step_clients(step_name, params))
                continue

            if not client_io_case and step_name in self.MOUNT_REQUIRED_STEPS:
                missing = [client for client in self._step_clients(step_name, params) if client not in mounted_clients]
                if missing:
                    summary.issues.append(ValidationIssue(
                        severity="error",
                        case_path=case_path,
                        step_index=step_index,
                        step_name=step_name,
                        message=f"step requires mounted client(s) before execution: {', '.join(missing)}",
                    ))

            if step_name == "stop_and_umount":
                mounted_clients.difference_update(self._step_clients(step_name, params))
            elif step_name == "stop_and_umount_clients":
                mounted_clients.difference_update(self._step_clients(step_name, params))

            if step_name in self.CACHE_MUTATING_STEPS and not self._case_declares_cache_mutation(metadata):
                summary.issues.append(ValidationIssue(
                    severity="error",
                    case_path=case_path,
                    step_index=step_index,
                    step_name=step_name,
                    message=(
                        "cache-mutating step requires shared_cache_group: false, "
                        "cache_mutating: true, or cache_lifecycle metadata"
                    ),
                ))

            if step_name == "drop_page_cache":
                for later_step in steps[step_index:]:
                    if not isinstance(later_step, dict):
                        continue
                    later_name = later_step.get("step_name", "")
                    if later_name not in self.handlers:
                        continue
                    if later_name == "dd_read_with_verify":
                        later_params = later_step.get("parameter") or {}
                        if isinstance(later_params, dict) and self._truthy_param(later_params.get("direct")):
                            summary.issues.append(ValidationIssue(
                                severity="warning",
                                case_path=case_path,
                                step_index=step_index,
                                step_name=step_name,
                                message=(
                                    "drop_page_cache is redundant before dd_read_with_verify direct=true "
                                    "and can make full-suite runs unstable"
                                ),
                            ))
                        break
                    break

            if step_name in {"dd_write_with_verify", "dd_read_with_verify"}:
                verify = step.get("verify") or {}
                checksum = params.get("checksum")
                if not verify and not checksum:
                    summary.issues.append(ValidationIssue(
                        severity="error",
                        case_path=case_path,
                        step_index=step_index,
                        step_name=step_name,
                        message="dd_*_with_verify requires verify rules or checksum",
                    ))

        for step_index, step in enumerate(steps, 1):
            if not isinstance(step, dict) or step.get("step_name") != "kill_client":
                continue
            params = step.get("parameter") or {}
            if not isinstance(params, dict):
                continue
            client = str(params.get("client") or "fs1").strip()
            has_exit_verify = False
            for later_step in steps[step_index:]:
                if not isinstance(later_step, dict) or later_step.get("step_name") != "verify_client_exited":
                    continue
                later_params = later_step.get("parameter") or {}
                if isinstance(later_params, dict) and str(later_params.get("client") or "fs1").strip() == client:
                    has_exit_verify = True
                    break
            if not has_exit_verify:
                summary.issues.append(ValidationIssue(
                    severity="error",
                    case_path=case_path,
                    step_index=step_index,
                    step_name="kill_client",
                    message=f"kill_client for {client} must be followed by verify_client_exited",
                ))

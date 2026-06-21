"""DingoFS Client Test Executor."""

import time
from typing import Any, Callable, Dict, List, Tuple

from src.config.command_utils import parse_run_as_user
from src.config.ssh_client import execute_on_host
from src.test_runner.base_executor import BaseExecutor
from src.client_test.mixins import (
    CacheGroupOpsMixin,
    CacheUsageOpsMixin,
    ClientIoGroupMixin,
    CommonMixin,
    DiagnosticsOpsMixin,
    DiskOpsMixin,
    DdIoOpsMixin,
    FioIoOpsMixin,
    MutationIoOpsMixin,
    MountOpsMixin,
    MultiClientOpsMixin,
    ProcessOpsMixin,
    SuiteLifecycleMixin,
)
from src.client_test.steps import STEP_METHODS
from src.client_test.validation import ClientCaseValidator, ValidationSummary, VerifySchemaRegistry


class ClientTestExecutor(
    SuiteLifecycleMixin,
    ClientIoGroupMixin,
    MountOpsMixin,
    DdIoOpsMixin,
    FioIoOpsMixin,
    MutationIoOpsMixin,
    MultiClientOpsMixin,
    DiskOpsMixin,
    DiagnosticsOpsMixin,
    CacheUsageOpsMixin,
    CacheGroupOpsMixin,
    ProcessOpsMixin,
    CommonMixin,
    BaseExecutor,
):
    """客户端测试执行器。

    该执行器不依赖标准环境 setup/cleanup，mount/umount 操作作为测试步骤内部完成。
    具体 step 实现拆分在 src.client_test.mixins 下，YAML step_name 通过 steps.py 统一映射。
    """

    def __init__(self, env):
        super().__init__(env)
        self.last_command = ""
        self.command_history = []
        self.ssh_user = env.ssh_user if env and env.ssh_user else None
        if env and env.run_as_user:
            _u, self.ssh_pass = parse_run_as_user(env.run_as_user)
            self.ssh_user = self.ssh_user or _u
        else:
            self.ssh_pass = None
        self.file_checksums = {}
        self.file_expected_sources = {}
        self.remote_cache_ready = False
        self.shared_cache_group_name = ""
        self._current_test_case_uses_shared_cache_group = True
        self._runtime_values = {}
        self._remote_cache_conf_cache = {}
        self._remote_cache_conf_errors = {}
        self._client_io_mount_groups = None
        self._active_client_io_mount_group = None
        self._dirty_client_io_mount_groups = set()
        self._pending_client_io_cleanup_groups = set()
        self._disk_test_resources = {}
        self._disk_runtime_tmp_dir = ""
        self.cache_usage_snapshots = {}
        self.verify_registry = VerifySchemaRegistry(self.STATS_COLUMNS)
        self._case_finalizers = []
        self._case_finalizer_keys = set()
        self._case_finalizers_enabled = False
        self._isolated_cache_contexts = {}
        self._client_cache_contexts = {}

    def execute_command(self, host: str, cmd: str, timeout: int = 300) -> Tuple[int, str, str]:
        """执行命令并记录到历史，支持 ssh_user。"""
        if host and (self.ssh_user or self.ssh_pass):
            returncode, stdout, stderr = execute_on_host(host, cmd, username=self.ssh_user or None, password=self.ssh_pass, timeout=timeout)
        else:
            returncode, stdout, stderr = super().execute_command(host, cmd, timeout)
        self.command_history.append({
            'command': cmd,
            'stdout': stdout,
            'stderr': stderr,
            'returncode': returncode,
        })
        return returncode, stdout, stderr

    def get_step_handlers(self) -> Dict[str, Callable]:
        return {
            step_name: getattr(self, method_name)
            for step_name, method_name in STEP_METHODS.items()
        }

    def get_testcase_dir(self) -> str:
        return "testcases/client_test_cases"

    def execute_step(self, step_name: str, params: Dict[str, Any], verify: Dict[str, Any]) -> Dict[str, Any]:
        """Execute one step after validating that verify keys are supported."""
        verify_error = self.verify_registry.validate(step_name, verify)
        if verify_error:
            return {
                'success': False,
                'message': verify_error,
            }
        return super().execute_step(step_name, params, verify)

    def validate_cases(self, case_paths: List[str], strict_verify: bool = False) -> ValidationSummary:
        """Validate client testcases locally without executing remote commands."""
        case_items = []
        for case_path in case_paths:
            try:
                test_case = self.load_test_case(case_path)
                case_items.append((case_path, test_case, None))
            except Exception as exc:
                case_items.append((case_path, None, str(exc)))

        validator = ClientCaseValidator(
            handlers=self.get_step_handlers(),
            verify_registry=self.verify_registry,
            strict_verify=strict_verify,
            require_case_metadata=self.get_testcase_dir() == "testcases/client_test_cases",
        )
        return validator.validate_cases(case_items)

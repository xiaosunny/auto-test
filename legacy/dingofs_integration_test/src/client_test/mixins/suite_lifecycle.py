"""Mixin implementation for ClientTestExecutor.

This module is intentionally behavior-preserving: methods were moved out of
executor.py without changing the YAML step contract.
"""

import concurrent.futures
import json
import math
import os
import posixpath
import re
import shlex
import time
import uuid
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

import allure

from src.config.logger import log_command
from src.config.models import RemoteCacheConfig
from src.test_runner import disk_resource
from src.test_runner.models import StepResult, TestCase, TestResult
from template.dingofs_command import DingoCommandTemplate

from src.client_test.mixins._shared import (
    CLIENT_DISK_RUNTIME_ROOT,
    DEFAULT_CACHE_USAGE_ZERO_TOLERANCE_BYTES,
    logger,
)


class SuiteLifecycleMixin:
    def before_suite(self, case_paths: List[str]) -> Dict[str, Any]:
        """Prepare the shared remote cache group once for normal client cases."""
        try:
            self._load_client_io_mount_groups()
        except Exception as exc:
            return {'success': False, 'message': f"Failed to load client IO mount groups: {exc}"}

        shared_cases: List[TestCase] = []
        for case_path in case_paths:
            try:
                test_case = self.load_test_case(case_path)
            except Exception as exc:
                return {'success': False, 'message': f"Failed to load testcase {case_path}: {exc}"}
            if self._case_uses_shared_cache_group(test_case):
                shared_cases.append(test_case)

        if not shared_cases:
            return {
                'success': True,
                'message': 'No testcase requires the shared remote cache group',
            }

        resolved = self._resolve_managed_remote_cache_group()
        if not resolved.get('success'):
            return resolved
        managed_group = resolved['group_name']

        validation = self._validate_shared_cache_group_refs(shared_cases, managed_group)
        if not validation.get('success', True):
            return validation

        return self._ensure_managed_remote_cache_ready(managed_group)

    def after_suite(self, result) -> Dict[str, Any]:
        """Do not stop the fixed client remote cache group by default."""
        teardown = self._teardown_active_client_io_mount_group_at_suite_end()
        if not teardown.get('success', True):
            logger.warning(f"Client IO mount group teardown failed at suite end: {teardown.get('message', '')}")

        return {
            'success': True,
            'message': 'Client remote cache group is left running by default',
            'output': teardown.get('output', '') if isinstance(teardown, dict) else '',
        }

    def run_test_case(self, case_path: str):
        """执行单个测试用例，client_io 复用组内跳过每用例挂载清理。"""
        self.file_checksums = {}
        self.file_expected_sources = {}
        self.cache_usage_snapshots = {}
        self._begin_case_finalizers(enabled=False)
        self._prepare_disk_runtime_namespace(case_path)

        test_case = self.load_test_case(case_path)
        self._current_test_case_uses_shared_cache_group = self._case_uses_shared_cache_group(test_case)
        mount_group_name = self._match_client_io_mount_group(case_path)

        if mount_group_name:
            prepare = self._prepare_managed_remote_cache_for_case(test_case.steps, test_case)
            if not prepare.get('success', True):
                return self._build_precondition_failure_result(case_path, test_case.case_name, prepare)

            mount_ready = self._ensure_client_io_mount_group_ready(mount_group_name)
            if not mount_ready.get('success', True):
                return self._build_precondition_failure_result(
                    case_path,
                    test_case.case_name,
                    mount_ready,
                    step_name='prepare_client_io_mount_group',
                    desc='准备客户端 IO 复用挂载组',
                )

            result = None
            disk_cleanup = {'success': True, 'message': 'No disk test resources'}
            try:
                result = super().run_test_case(case_path)
            finally:
                group = self._get_client_io_mount_group(mount_group_name) or {}
                dirty_after_case = False
                if result is not None:
                    dirty_after_case = self._client_io_result_requires_dirty(mount_group_name, result)
                    if dirty_after_case:
                        self._dirty_client_io_mount_groups.add(mount_group_name)
                        diagnostic_start = time.time()
                        diagnostic = self._collect_client_io_mount_group_diagnostics(
                            mount_group_name,
                            reason=result.error_message,
                        )
                        diagnostic['_duration'] = time.time() - diagnostic_start
                        self._append_client_io_aux_result(
                            result,
                            'client_io_group_diagnostics',
                            f"采集客户端 IO 复用挂载组 {mount_group_name} 的失败诊断",
                            diagnostic,
                            mark_failure=False,
                        )

                cleanup_start = time.time()
                cleanup_timeout = (
                    group.get('dirty_cleanup_timeout', 60)
                    if dirty_after_case
                    else group.get('cleanup_timeout', 600)
                )
                cleanup = self._cleanup_client_io_mount_group_after_case(
                    mount_group_name,
                    timeout=cleanup_timeout,
                )
                cleanup['_duration'] = time.time() - cleanup_start
                if result is not None:
                    self._append_client_io_cleanup_result(result, mount_group_name, cleanup)

                if cleanup.get('success'):
                    self._pending_client_io_cleanup_groups.discard(mount_group_name)
                else:
                    self._pending_client_io_cleanup_groups.add(mount_group_name)
                    dirty_after_case = True

                if dirty_after_case and group.get('teardown_dirty_after_case', True):
                    teardown_start = time.time()
                    teardown = self._teardown_client_io_mount_group(
                        mount_group_name,
                        reason='dirty group after testcase',
                    )
                    teardown['_duration'] = time.time() - teardown_start
                    if result is not None:
                        self._append_client_io_aux_result(
                            result,
                            'client_io_group_teardown',
                            f"卸载 dirty 客户端 IO 复用挂载组 {mount_group_name}",
                            teardown,
                            mark_failure=True,
                        )
                disk_cleanup = self._cleanup_disk_test_resources()
            self._apply_disk_cleanup_result(result, disk_cleanup)
            return result

        leave = self._leave_active_client_io_mount_group("running non-client-io-reuse testcase")
        if not leave.get('success', True):
            return self._build_precondition_failure_result(
                case_path,
                test_case.case_name,
                leave,
                step_name='teardown_client_io_mount_group',
                desc='退出客户端 IO 复用挂载组',
            )

        self._pre_test_cleanup()
        prepare = self._prepare_managed_remote_cache_for_case(test_case.steps, test_case)
        if not prepare.get('success', True):
            return self._build_precondition_failure_result(case_path, test_case.case_name, prepare)

        self._begin_case_finalizers(enabled=True)
        result = None
        disk_cleanup = {'success': True, 'message': 'No disk test resources'}
        try:
            result = super().run_test_case(case_path)
        finally:
            self._run_case_finalizers(result)
            disk_cleanup = self._cleanup_disk_test_resources()
        self._apply_disk_cleanup_result(result, disk_cleanup)
        return result

    def load_test_case(self, yaml_path: str) -> TestCase:
        """Load testcase and substitute client runtime placeholders."""
        test_case = super().load_test_case(yaml_path)
        replacements = self._runtime_replacements()
        test_case.desc = self._substitute_runtime_values(test_case.desc, replacements)
        test_case.steps = self._substitute_runtime_values(test_case.steps, replacements)
        test_case.metadata = self._substitute_runtime_values(test_case.metadata, replacements)
        return test_case

    def _client_testcase_root(self) -> str:
        return os.path.join(self._get_project_root(), self.get_testcase_dir())

    @staticmethod
    def _slugify(text: str) -> str:
        slug = re.sub(r'[^A-Za-z0-9_.-]+', '-', text).strip('-')
        return slug[:64] or 'case'

    def _prepare_disk_runtime_namespace(self, case_path: str) -> None:
        self._disk_test_resources.clear()
        case_slug = self._slugify(os.path.splitext(os.path.basename(case_path))[0])
        run_id = datetime.now().strftime("%Y%m%d%H%M%S") + "-" + uuid.uuid4().hex[:8]
        self._disk_runtime_tmp_dir = posixpath.join(
            CLIENT_DISK_RUNTIME_ROOT,
            f"{run_id}-{case_slug}",
        )

    def _apply_disk_cleanup_result(self, result: TestResult, cleanup: Dict[str, Any]) -> None:
        if result is None or cleanup.get('success', True):
            return

        message = f"disk cleanup failed: {cleanup.get('message', '')}"
        if result.success:
            result.success = False
            result.error_message = message
        else:
            logger.warning(f"[disk-cleanup] {message}")

    def _begin_case_finalizers(self, enabled: bool = True) -> None:
        """Start a per-case finalizer scope for resources created by step handlers."""
        self._case_finalizers = []
        self._case_finalizer_keys = set()
        self._case_finalizers_enabled = enabled

    def _register_case_finalizer(
        self,
        key: str,
        step_name: str,
        desc: str,
        callback: Callable,
        params: Dict[str, Any],
    ) -> None:
        if not self._case_finalizers_enabled:
            return
        if key in self._case_finalizer_keys:
            return
        self._case_finalizers.append({
            'key': key,
            'step_name': step_name,
            'desc': desc,
            'callback': callback,
            'params': dict(params or {}),
            'active': True,
        })
        self._case_finalizer_keys.add(key)

    def _mark_case_finalizer_done(self, key: str) -> None:
        self._case_finalizer_keys.discard(key)
        for finalizer in self._case_finalizers:
            if finalizer.get('key') == key:
                finalizer['active'] = False

    def _run_case_finalizers(self, result: TestResult) -> None:
        """Run active finalizers in reverse registration order and append results."""
        if not self._case_finalizers:
            self._case_finalizers_enabled = False
            return

        for finalizer in reversed(self._case_finalizers):
            if not finalizer.get('active', False):
                continue

            step_name = finalizer.get('step_name', 'case_finalizer')
            params = dict(finalizer.get('params') or {})
            start = time.time()
            try:
                cleanup = finalizer['callback'](params)
            except Exception as exc:
                cleanup = {
                    'success': False,
                    'message': str(exc),
                    'command': '',
                    'output': '',
                }
            cleanup['_duration'] = time.time() - start

            if cleanup.get('success', True):
                self._mark_case_finalizer_done(finalizer.get('key', ''))

            if result is None:
                continue

            result.step_results.append(StepResult(
                step_index=len(result.step_results) + 1,
                step_name=f"finalizer_{step_name}",
                desc=finalizer.get('desc', ''),
                success=cleanup.get('success', True),
                message=cleanup.get('message', ''),
                output=cleanup.get('output', ''),
                command=cleanup.get('command', ''),
                duration=cleanup.get('_duration', 0.0),
            ))
            result.end_time = datetime.now()
            if result.start_time:
                result.duration = (result.end_time - result.start_time).total_seconds()

            if cleanup.get('success', True):
                continue

            message = f"finalizer {step_name} failed: {cleanup.get('message', '')}"
            if result.success:
                result.success = False
                result.error_message = message
            elif result.error_message:
                result.error_message = f"{result.error_message}; {message}"
            else:
                result.error_message = message

        self._case_finalizers_enabled = False
        self._case_finalizers = []
        self._case_finalizer_keys = set()

    def _runtime_replacements(self) -> Dict[str, str]:
        """Return per-suite runtime values for isolated/synthetic cache cases."""
        if not self._runtime_values:
            run_id = datetime.now().strftime("%Y%m%d%H%M%S") + "-" + uuid.uuid4().hex[:8]
            port = 51000 + (int(uuid.uuid4().hex[:6], 16) % 4000)
            isolated_member_id = str(uuid.uuid4())
            self._runtime_values = {
                "${run_id}": run_id,
                "${isolated_cache_group}": f"client-empty-member-auto-{run_id}",
                "${isolated_cache_member_id}": isolated_member_id,
                "${isolated_cache_port}": str(port),
                "${nonexistent_cache_group}": f"client-nonexistent-auto-{run_id}",
            }
        return dict(self._runtime_values)

    @staticmethod
    def _substitute_runtime_values(value: Any, replacements: Dict[str, str]) -> Any:
        if isinstance(value, str):
            for old, new in replacements.items():
                value = value.replace(old, new)
            return value
        if isinstance(value, list):
            return [SuiteLifecycleMixin._substitute_runtime_values(v, replacements) for v in value]
        if isinstance(value, dict):
            return {
                k: SuiteLifecycleMixin._substitute_runtime_values(v, replacements)
                for k, v in value.items()
            }
        return value

    def _case_uses_shared_cache_group(self, test_case: TestCase) -> bool:
        return self._as_bool(
            test_case.metadata.get('shared_cache_group'),
            default=True,
        )

    def _validate_shared_cache_group_refs(
        self,
        test_cases: List[TestCase],
        managed_group: str,
    ) -> Dict[str, Any]:
        mismatches = []
        for test_case in test_cases:
            refs, self_managed_groups = self._collect_case_cache_group_refs(test_case.steps)
            for step_name, group_name in refs:
                if not group_name or group_name in self_managed_groups:
                    continue
                if group_name != managed_group:
                    mismatches.append(
                        f"{test_case.case_name or '<unnamed>'} {step_name}: --cache_group={group_name}"
                    )

        if mismatches:
            return {
                'success': False,
                'message': (
                    "Client testcase cache_group does not match env remote cache group. "
                    f"expected '{managed_group}', got {', '.join(mismatches)}"
                ),
            }
        return {'success': True, 'message': 'shared cache group refs match env'}

    def _build_precondition_failure_result(
        self,
        case_path: str,
        case_name: str,
        failure: Dict[str, Any],
        step_name: str = 'prepare_remote_cache',
        desc: str = '准备客户端远程缓存组',
    ) -> TestResult:
        start = datetime.now()
        message = failure.get('message', '')
        result = TestResult(
            case_name=case_name,
            case_path=case_path,
            success=False,
            error_message=message,
            start_time=start,
            end_time=start,
            duration=0.0,
        )
        result.step_results.append(StepResult(
            step_index=0,
            step_name=step_name,
            desc=desc,
            success=False,
            message=message,
            command=failure.get('command', ''),
            output=failure.get('output', ''),
            duration=0.0,
        ))
        return result

    def _pre_cleanup_has_runtime_residue(self, host: str, mount_path: str) -> bool:
        """Return True unless the mount path is confirmed to have no mount/process residue."""
        mount_probe_cmd = self._mount_table_cmd(mount_path)
        process_probe_cmd = (
            f"ps -ef | grep -E 'dingo-client|dingo fs mount' | grep {shlex.quote(mount_path)} "
            f"| grep -v grep"
        )
        try:
            mount_rc, mount_out, mount_err = self.execute_command(host, mount_probe_cmd, timeout=10)
            process_rc, process_out, process_err = self.execute_command(host, process_probe_cmd, timeout=10)
        except Exception as exc:
            logger.warning(
                f"[pre-cleanup] residue probe failed for {host}:{mount_path}, "
                f"falling back to cleanup: {exc}"
            )
            return True

        if mount_rc not in (0, 1) or process_rc not in (0, 1):
            logger.warning(
                f"[pre-cleanup] residue probe returned non-zero for {host}:{mount_path}, "
                f"falling back to cleanup: mount_rc={mount_rc}, process_rc={process_rc}, "
                f"stderr={mount_err}{process_err}"
            )
            return True

        return bool((mount_out or '').strip() or (process_out or '').strip())

    def _pre_test_cleanup(self):
        """清理所有客户端的残留进程和挂载点，确保用例从干净状态开始"""
        if not self.env or not self.env.clients:
            return

        cleaned = set()
        for client in self.env.clients:
            host = client.host
            mount_path = self._get_client_mount_path(client)
            dingo_tool = self._get_dingo_tool(client)

            if (host, mount_path) in cleaned:
                continue
            cleaned.add((host, mount_path))

            logger.info(f"[pre-cleanup] {host}:{mount_path}")
            if not self._pre_cleanup_has_runtime_residue(host, mount_path):
                logger.info(f"[pre-cleanup] skip: no mount/process residue for {host}:{mount_path}")
                continue

            # 1. 优先用 dingo fs umount 优雅卸载
            umount_cmd = DingoCommandTemplate.FileSystem.umount_fs.format(
                dingo_tool_path=dingo_tool,
                mount_path=mount_path,
            )
            rc, _, _ = self._execute_with_remote_timeout(host, umount_cmd, 30)

            # 2. 若卸载失败，强制 kill 进程后再 umount
            if rc != 0:
                kill_cmd = (
                    f"ps -ef | grep -E 'dingo-client|dingo fs mount' | grep '{mount_path}' "
                    f"| grep -v grep | awk '{{print $2}}' | xargs -r kill -9"
                )
                self.execute_command(host, kill_cmd)
                time.sleep(2)
                # 系统级 umount 兜底
                self._execute_with_remote_timeout(host, f"umount -l {mount_path} 2>/dev/null || true", 30)

            logger.info(f"[pre-cleanup] done: {host}:{mount_path}")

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


class ClientIoGroupMixin:
    def _load_client_io_mount_groups(self) -> Dict[str, Dict[str, Any]]:
        """Load optional client_io mount reuse groups from common config."""
        if self._client_io_mount_groups is not None:
            return self._client_io_mount_groups

        config_path = os.path.join(
            self._client_testcase_root(),
            'common',
            'client_io_mount_groups.yaml',
        )
        if not os.path.exists(config_path):
            self._client_io_mount_groups = {}
            return self._client_io_mount_groups

        import yaml
        with open(config_path, 'r', encoding='utf-8') as f:
            data = yaml.safe_load(f) or {}

        raw_groups = data.get('mount_groups') or {}
        if not isinstance(raw_groups, dict):
            raise ValueError("mount_groups must be a mapping")

        groups: Dict[str, Dict[str, Any]] = {}
        for group_name, raw_group in raw_groups.items():
            if not isinstance(raw_group, dict):
                raise ValueError(f"mount group '{group_name}' must be a mapping")

            path_prefix = str(raw_group.get('path_prefix') or '').strip().strip('/')
            if not path_prefix:
                raise ValueError(f"mount group '{group_name}' requires path_prefix")

            raw_clients = raw_group.get('clients') or []
            if isinstance(raw_clients, str):
                clients = [item.strip() for item in raw_clients.split(',') if item.strip()]
            elif isinstance(raw_clients, (list, tuple)):
                clients = [str(item).strip() for item in raw_clients if str(item).strip()]
            else:
                raise ValueError(f"mount group '{group_name}' clients must be a list or comma string")
            if not clients:
                raise ValueError(f"mount group '{group_name}' requires at least one client")

            groups[str(group_name)] = {
                'name': str(group_name),
                'path_prefix': path_prefix,
                'clients': clients,
                'reuse_existing': self._as_bool(raw_group.get('reuse_existing'), default=True),
                'keep_after_suite': self._as_bool(raw_group.get('keep_after_suite'), default=False),
                'teardown_dirty_after_case': self._as_bool(
                    raw_group.get('teardown_dirty_after_case'),
                    default=True,
                ),
                'cleanup_timeout': self._as_int(raw_group.get('cleanup_timeout'), default=600),
                'dirty_cleanup_timeout': self._as_int(raw_group.get('dirty_cleanup_timeout'), default=60),
                'diagnostic_log_tail_lines': self._as_int(
                    raw_group.get('diagnostic_log_tail_lines'),
                    default=80,
                ),
                'dirty_step_names': self._as_string_list(
                    raw_group.get('dirty_step_names'),
                    default=[
                        'fio_write',
                        'fio_read',
                        'fio_write_clients',
                        'fio_read_clients',
                    ],
                ),
                'dirty_error_patterns': self._as_string_list(
                    raw_group.get('dirty_error_patterns'),
                    default=[
                        'Software caused connection abort',
                        'Transport endpoint is not connected',
                        'Input/output error',
                        'Stale file handle',
                        'Connection reset by peer',
                        'No such device',
                    ],
                ),
            }

        self._client_io_mount_groups = groups
        logger.info(f"Loaded client IO mount groups from {config_path}: {list(groups.keys())}")
        return self._client_io_mount_groups

    def _relative_client_case_path(self, case_path: str) -> str:
        testcase_root = self._client_testcase_root()
        abs_case_path = os.path.abspath(case_path)
        try:
            rel_path = os.path.relpath(abs_case_path, testcase_root)
        except ValueError:
            rel_path = case_path
        return rel_path.replace(os.sep, '/').lstrip('./')

    def _match_client_io_mount_group(self, case_path: str) -> Optional[str]:
        groups = self._load_client_io_mount_groups()
        if not groups:
            return None

        rel_path = self._relative_client_case_path(case_path)
        matched = []
        for group_name, group in groups.items():
            prefix = group['path_prefix'].rstrip('/')
            if rel_path == prefix or rel_path.startswith(prefix + '/'):
                matched.append((len(prefix), group_name))
        if not matched:
            return None
        matched.sort(reverse=True)
        return matched[0][1]

    def _get_client_io_mount_group(self, group_name: str) -> Optional[Dict[str, Any]]:
        return self._load_client_io_mount_groups().get(group_name)

    def _run_client_io_group_setup(self, group_name: str) -> Dict[str, Any]:
        group = self._get_client_io_mount_group(group_name)
        if not group:
            return {'success': False, 'message': f"Unknown client IO mount group: {group_name}"}

        clients = group['clients']
        logger.info(f"[client-io-mount-group] setup {group_name}: clients={clients}")
        if len(clients) == 1:
            mount = self._step_mount_client({'client': clients[0]})
            if not mount.get('success'):
                return mount
            verify = self._step_verify_mount({'client': clients[0]})
        else:
            mount = self._step_mount_clients({'clients': clients})
            if not mount.get('success'):
                return mount
            verify = self._step_verify_clients({'clients': clients})

        if not verify.get('success'):
            return verify

        return {
            'success': True,
            'message': f"Client IO mount group '{group_name}' is ready",
            'output': verify.get('output', ''),
        }

    def _check_client_io_mount_group_reusable(self, group_name: str) -> Dict[str, Any]:
        group = self._get_client_io_mount_group(group_name)
        if not group:
            return {'success': False, 'message': f"Unknown client IO mount group: {group_name}"}

        checks = []
        for client_name in group['clients']:
            client = self.get_client_by_name(client_name)
            if not client:
                return {'success': False, 'message': f"Client '{client_name}' not found in env config"}

            host = client.host
            mount_path = self._get_client_mount_path(client)
            quoted_mount_path = shlex.quote(mount_path)

            mount_cmd = f"mount | grep 'on {mount_path} '"
            rc, stdout, stderr = self.execute_command(host, mount_cmd, timeout=10)
            if rc != 0 or mount_path not in stdout:
                return {
                    'success': False,
                    'message': f"{client_name} is not mounted at {host}:{mount_path}",
                    'command': mount_cmd,
                    'output': stdout + stderr,
                    'needs_teardown': bool(checks),
                }

            access_cmd = f"timeout --kill-after=5s 30s ls {quoted_mount_path}"
            rc, stdout, stderr = self.execute_command(host, access_cmd, timeout=45)
            if rc != 0:
                return {
                    'success': False,
                    'message': f"{client_name} mount point is not accessible at {host}:{mount_path}",
                    'command': access_cmd,
                    'output': stdout + stderr,
                    'needs_teardown': True,
                }

            proc_cmd = (
                f"ps -ef | grep dingo-client | grep {quoted_mount_path} | grep -v grep"
            )
            rc, stdout, stderr = self.execute_command(host, proc_cmd, timeout=10)
            if rc != 0 or not stdout.strip():
                return {
                    'success': False,
                    'message': f"{client_name} has no dingo-client process bound to {mount_path}",
                    'command': proc_cmd,
                    'output': stdout + stderr,
                    'needs_teardown': True,
                }

            if client.fs_name and client.fs_name not in stdout:
                logger.info(
                    f"[client-io-mount-group] {client_name} process check did not show fs_name "
                    f"'{client.fs_name}', reusing based on mount_path/process"
                )
            checks.append(f"{client_name}@{host}:{mount_path}")

        return {
            'success': True,
            'message': f"Reusable client IO mount group '{group_name}': {', '.join(checks)}",
            'output': '\n'.join(checks),
        }

    def _teardown_client_io_mount_group(
        self,
        group_name: str,
        reason: str = '',
    ) -> Dict[str, Any]:
        group = self._get_client_io_mount_group(group_name)
        if not group:
            return {'success': True, 'message': f"Client IO mount group '{group_name}' is not configured"}

        clients = group['clients']
        logger.info(
            f"[client-io-mount-group] teardown {group_name}: clients={clients}, reason={reason or '<none>'}"
        )
        if len(clients) == 1:
            result = self._step_stop_and_umount({'client': clients[0]})
        else:
            result = self._step_stop_and_umount_clients({'clients': clients})

        if result.get('success'):
            if self._active_client_io_mount_group == group_name:
                self._active_client_io_mount_group = None
            self._dirty_client_io_mount_groups.discard(group_name)
        else:
            self._dirty_client_io_mount_groups.add(group_name)
        return result

    def _leave_active_client_io_mount_group(self, reason: str = '') -> Dict[str, Any]:
        active = self._active_client_io_mount_group
        if not active:
            return {'success': True, 'message': 'No active client IO mount group'}
        return self._teardown_client_io_mount_group(active, reason=reason)

    def _ensure_client_io_mount_group_ready(self, group_name: str) -> Dict[str, Any]:
        group = self._get_client_io_mount_group(group_name)
        if not group:
            return {'success': False, 'message': f"Unknown client IO mount group: {group_name}"}

        active = self._active_client_io_mount_group
        if active and active != group_name:
            leave = self._teardown_client_io_mount_group(active, reason=f"switch to {group_name}")
            if not leave.get('success'):
                return leave

        if self._active_client_io_mount_group == group_name and group_name not in self._dirty_client_io_mount_groups:
            health = self._check_client_io_mount_group_reusable(group_name)
            if health.get('success'):
                cleanup = self._run_pending_client_io_cleanup(group_name)
                if not cleanup.get('success', True):
                    return cleanup
                return {'success': True, 'message': f"Client IO mount group '{group_name}' already active"}

            logger.warning(
                f"[client-io-mount-group] active group '{group_name}' failed health check: "
                f"{health.get('message', '')}; remounting"
            )
            self._dirty_client_io_mount_groups.add(group_name)

        if group_name in self._dirty_client_io_mount_groups:
            teardown = self._teardown_client_io_mount_group(group_name, reason='dirty group requires remount')
            if not teardown.get('success'):
                return teardown

        if group.get('reuse_existing', True):
            reusable = self._check_client_io_mount_group_reusable(group_name)
            if reusable.get('success'):
                self._active_client_io_mount_group = group_name
                self._dirty_client_io_mount_groups.discard(group_name)
                cleanup = self._run_pending_client_io_cleanup(group_name)
                if not cleanup.get('success', True):
                    return cleanup
                return reusable
            logger.info(
                f"[client-io-mount-group] existing group '{group_name}' is not reusable: "
                f"{reusable.get('message', '')}; mounting a fresh group"
            )
            if reusable.get('needs_teardown'):
                teardown = self._teardown_client_io_mount_group(
                    group_name,
                    reason='non-reusable existing group before setup',
                )
                if not teardown.get('success'):
                    return teardown

        setup = self._run_client_io_group_setup(group_name)
        if setup.get('success'):
            self._active_client_io_mount_group = group_name
            self._dirty_client_io_mount_groups.discard(group_name)
            cleanup = self._run_pending_client_io_cleanup(group_name)
            if not cleanup.get('success', True):
                return cleanup
        return setup

    def _cleanup_client_io_mount_group_after_case(
        self,
        group_name: str,
        timeout: Optional[int] = None,
    ) -> Dict[str, Any]:
        group = self._get_client_io_mount_group(group_name)
        if not group:
            return {'success': True, 'message': f"Client IO mount group '{group_name}' is not configured"}

        clients = group['clients']
        logger.info(f"[client-io-mount-group] per-case cleanup {group_name}: clients={clients}")
        cleanup_params: Dict[str, Any] = {}
        if timeout is not None:
            cleanup_params['timeout'] = timeout
        if len(clients) == 1:
            cleanup_params['client'] = clients[0]
            cleanup = self._step_cleanup_client_data(cleanup_params)
        else:
            cleanup_params['clients'] = clients
            cleanup = self._step_cleanup_clients_data(cleanup_params)

        if not cleanup.get('success'):
            self._dirty_client_io_mount_groups.add(group_name)
        return cleanup

    def _run_pending_client_io_cleanup(self, group_name: str) -> Dict[str, Any]:
        if group_name not in self._pending_client_io_cleanup_groups:
            return {'success': True, 'message': f"No pending cleanup for client IO mount group '{group_name}'"}

        group = self._get_client_io_mount_group(group_name) or {}
        timeout = group.get('cleanup_timeout', 600)
        logger.info(f"[client-io-mount-group] running pending cleanup for {group_name}")
        cleanup = self._cleanup_client_io_mount_group_after_case(group_name, timeout=timeout)
        if cleanup.get('success'):
            self._pending_client_io_cleanup_groups.discard(group_name)
            return {
                'success': True,
                'message': f"Pending cleanup for client IO mount group '{group_name}' completed",
                'output': cleanup.get('output', ''),
            }

        self._dirty_client_io_mount_groups.add(group_name)
        teardown = self._teardown_client_io_mount_group(group_name, reason='pending cleanup failed')
        return {
            'success': False,
            'message': (
                f"Pending cleanup for client IO mount group '{group_name}' failed: "
                f"{cleanup.get('message', '')}; teardown={teardown.get('message', '')}"
            ),
            'output': cleanup.get('output', '') + '\n' + teardown.get('output', ''),
            'command': cleanup.get('command', ''),
        }

    def _append_client_io_cleanup_result(
        self,
        result: TestResult,
        group_name: str,
        cleanup: Dict[str, Any],
    ) -> None:
        if result is None:
            return

        success = cleanup.get('success', True)
        message = cleanup.get('message', '')
        result.step_results.append(StepResult(
            step_index=len(result.step_results) + 1,
            step_name='client_io_group_cleanup',
            desc=f"清理客户端 IO 复用挂载组 {group_name} 的测试数据",
            success=success,
            message=message,
            output=cleanup.get('output', ''),
            command=cleanup.get('command', ''),
            duration=cleanup.get('_duration', 0.0),
        ))
        result.end_time = datetime.now()
        if result.start_time:
            result.duration = (result.end_time - result.start_time).total_seconds()

        if success:
            return

        cleanup_message = f"Post-case cleanup for mount group '{group_name}' failed: {message}"
        if result.success:
            result.success = False
            result.error_message = cleanup_message
        else:
            result.error_message = f"{result.error_message}; {cleanup_message}"

    def _append_client_io_aux_result(
        self,
        result: TestResult,
        step_name: str,
        desc: str,
        step_result: Dict[str, Any],
        mark_failure: bool = False,
    ) -> None:
        if result is None:
            return

        success = step_result.get('success', True)
        message = step_result.get('message', '')
        result.step_results.append(StepResult(
            step_index=len(result.step_results) + 1,
            step_name=step_name,
            desc=desc,
            success=success,
            message=message,
            output=step_result.get('output', ''),
            command=step_result.get('command', ''),
            duration=step_result.get('_duration', 0.0),
        ))
        result.end_time = datetime.now()
        if result.start_time:
            result.duration = (result.end_time - result.start_time).total_seconds()

        if success or not mark_failure:
            return

        aux_message = f"{step_name} failed: {message}"
        if result.success:
            result.success = False
            result.error_message = aux_message
        elif result.error_message:
            result.error_message = f"{result.error_message}; {aux_message}"
        else:
            result.error_message = aux_message

    def _client_io_result_requires_dirty(self, group_name: str, result: TestResult) -> bool:
        if result is None or result.success:
            return False

        group = self._get_client_io_mount_group(group_name) or {}
        dirty_steps = set(group.get('dirty_step_names') or [])
        failed_steps = [step for step in result.step_results if not step.success]
        if dirty_steps and not any(step.step_name in dirty_steps for step in failed_steps):
            return False

        text_parts = [result.error_message or '']
        for step in failed_steps:
            text_parts.extend([
                step.step_name or '',
                step.message or '',
                step.output or '',
                step.command or '',
            ])
        failure_text = '\n'.join(text_parts).lower()

        patterns = group.get('dirty_error_patterns') or []
        if not patterns:
            return bool(failed_steps)
        return any(str(pattern).lower() in failure_text for pattern in patterns)

    def _collect_client_io_mount_group_diagnostics(
        self,
        group_name: str,
        reason: str = '',
    ) -> Dict[str, Any]:
        group = self._get_client_io_mount_group(group_name)
        if not group:
            return {'success': True, 'message': f"Client IO mount group '{group_name}' is not configured"}

        output_parts = []
        commands = []
        tail_lines = max(1, int(group.get('diagnostic_log_tail_lines', 80)))
        logger.info(
            f"[client-io-mount-group] collect diagnostics for {group_name}: "
            f"reason={reason or '<none>'}"
        )

        for client_name in group['clients']:
            client = self.get_client_by_name(client_name)
            if not client:
                output_parts.append(f"===== {client_name}: client not found in env config =====")
                continue

            host = client.host
            mount_path = self._get_client_mount_path(client)
            quoted_mount_path = shlex.quote(mount_path)
            client_header = f"===== {client_name}@{host}:{mount_path} ====="
            output_parts.append(client_header)

            probe_commands = [
                ('mount', f"mount | grep 'on {mount_path} ' || true", 15),
                (
                    'process',
                    f"ps -ef | grep dingo-client | grep {quoted_mount_path} | grep -v grep || true",
                    15,
                ),
                ('access', f"timeout --kill-after=5s 10s ls {quoted_mount_path} 2>&1 || true", 20),
            ]

            log_dir = client.client_conf.get('--log_dir') or client.client_log_path
            if log_dir:
                quoted_log_dir = shlex.quote(str(log_dir))
                probe_commands.append((
                    'recent_client_logs',
                    (
                        f"find {quoted_log_dir} -maxdepth 1 -type f "
                        "\\( -name 'dingo-client*.log*' -o -name 'dingo-fuse*.log*' -o -name '*client*.log*' \\) "
                        "-printf '%T@ %p\\n' 2>/dev/null | sort -nr | head -3 | cut -d' ' -f2- "
                        f"| xargs -r tail -n {tail_lines} 2>/dev/null || true"
                    ),
                    30,
                ))

            for label, cmd, timeout in probe_commands:
                commands.append(f"{host}: {cmd}")
                try:
                    rc, stdout, stderr = self.execute_command(host, cmd, timeout=timeout)
                except Exception as exc:
                    rc, stdout, stderr = 1, '', str(exc)
                output_parts.append(f"--- {label} rc={rc} ---")
                if stdout:
                    output_parts.append(stdout.rstrip())
                if stderr:
                    output_parts.append(stderr.rstrip())

        return {
            'success': True,
            'message': f"Collected diagnostics for client IO mount group '{group_name}'",
            'command': '\n'.join(commands),
            'output': '\n'.join(output_parts),
        }

    def _teardown_active_client_io_mount_group_at_suite_end(self) -> Dict[str, Any]:
        active = self._active_client_io_mount_group
        if not active:
            return {'success': True, 'message': 'No active client IO mount group at suite end'}

        group = self._get_client_io_mount_group(active) or {}
        if group.get('keep_after_suite', False):
            logger.info(f"[client-io-mount-group] keep_after_suite=true, keeping group '{active}' mounted")
            return {'success': True, 'message': f"Client IO mount group '{active}' kept mounted"}

        teardown = self._teardown_client_io_mount_group(active, reason='suite end')
        if not teardown.get('success'):
            return teardown
        return {
            'success': True,
            'message': f"Client IO mount group '{active}' teared down at suite end",
            'output': teardown.get('output', ''),
        }


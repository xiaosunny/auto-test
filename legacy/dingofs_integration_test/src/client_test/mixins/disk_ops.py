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


class DiskOpsMixin:
    def _disk_resource_key(self, client_name: str) -> str:
        return disk_resource.disk_resource_key(client_name or 'fs1')

    def _get_disk_test_resource(
        self,
        client_name: str,
        client,
        params: Dict[str, Any] = None,
    ) -> Dict[str, Any]:
        """返回当前用例的 client disk 测试资源，默认基于运行时唯一目录自动分配路径。"""
        params = params or {}
        key = self._disk_resource_key(client_name)
        resource = self._disk_test_resources.get(key)
        if resource:
            return resource

        resource = disk_resource.build_disk_resource(
            self._disk_runtime_tmp_dir,
            key,
            client.host,
            params,
        )
        resource['client_name'] = key
        resource['client'] = client
        self._disk_test_resources[key] = resource
        return resource

    @staticmethod
    def _normalize_file_mode(mode: Any) -> str:
        if mode is None or mode == '':
            return ''
        text = str(mode).strip()
        if text.isdigit() and len(text) < 3:
            return text.zfill(3)
        return text

    def _resolve_client_test_path(
        self,
        client_name: str,
        client,
        params: Dict[str, Any],
    ) -> Tuple[bool, str, str]:
        explicit_path = str(params.get('path') or '').strip()
        if explicit_path:
            return True, explicit_path, ''

        path_kind = str(
            params.get('path_kind')
            or params.get('target')
            or params.get('kind')
            or ''
        ).strip().lower()
        if not path_kind:
            return False, '', "path or path_kind is required"

        if path_kind in {'disk_cache_dir', 'local_cache_dir', 'cache_dir'}:
            resource = self._get_disk_test_resource(client_name, client, params)
            return True, str(resource['cache_dir']), ''

        if path_kind in {'disk_mount_dir', 'local_disk_mount_dir'}:
            resource = self._get_disk_test_resource(client_name, client, params)
            return True, str(resource['mount_dir']), ''

        if path_kind in {'disk_base_dir', 'local_disk_base_dir'}:
            resource = self._get_disk_test_resource(client_name, client, params)
            return True, str(resource['base_dir']), ''

        if path_kind in {'client_conf_cache_dir', 'configured_cache_dir'}:
            cache_dir = str(client.client_conf.get('--cache_dir') or '').split(',', 1)[0].strip()
            if not cache_dir:
                return False, '', "client --cache_dir is not configured"
            return True, cache_dir, ''

        return False, '', f"unsupported path_kind: {path_kind}"

    def _is_safe_client_test_path(self, path: str) -> bool:
        normalized = posixpath.normpath(str(path or ''))
        if not normalized.startswith('/'):
            return False
        if normalized in {'/', '/tmp', '/var', '/mnt', '/home', '/root', '/usr', '/etc'}:
            return False

        runtime_root = posixpath.normpath(str(self._disk_runtime_tmp_dir or ''))
        if runtime_root and (
            normalized == runtime_root
            or normalized.startswith(runtime_root.rstrip('/') + '/')
        ):
            return True

        parts = [part for part in normalized.split('/') if part]
        if len(parts) < 3:
            return False
        return any(token in normalized for token in ('dingo', 'dingofs'))

    def _client_path_finalizer_key(self, client_name: str, path: str) -> str:
        return f"client-path:{client_name}:{posixpath.normpath(str(path))}"

    @allure.step("准备客户端本地测试路径")
    def _step_prepare_client_path(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """准备客户端侧本地路径，用于 cache/stage 权限、文件类型等负向场景。"""
        client_name = params.get('client', 'fs1')
        client = self.get_client_by_name(client_name)
        if not client:
            return {'success': False, 'message': "Client not found in env config"}

        ok, path, error = self._resolve_client_test_path(client_name, client, params)
        if not ok:
            return {'success': False, 'message': error}

        path_type = str(params.get('type') or params.get('path_type') or 'directory').strip().lower()
        mode = self._normalize_file_mode(params.get('mode'))
        clean_before = self._as_bool(params.get('clean_before'), default=False)
        quoted_path = shlex.quote(path)
        commands = []

        if clean_before:
            if not self._is_safe_client_test_path(path):
                return {
                    'success': False,
                    'message': f"Refusing to clean unsafe client path: {path}",
                }
            commands.append(f"rm -rf {quoted_path}")

        if path_type == 'directory':
            commands.append(f"mkdir -p {quoted_path}")
        elif path_type == 'file':
            parent_dir = posixpath.dirname(path) or '.'
            commands.append(f"mkdir -p {shlex.quote(parent_dir)}")
            commands.append(f": > {quoted_path}")
        elif path_type == 'absent':
            if not self._is_safe_client_test_path(path):
                return {
                    'success': False,
                    'message': f"Refusing to remove unsafe client path: {path}",
                }
            commands.append(f"rm -rf {quoted_path}")
        else:
            return {'success': False, 'message': f"unsupported path type: {path_type}"}

        if mode:
            commands.append(f"chmod {shlex.quote(mode)} {quoted_path}")

        cmd = " && ".join(commands)
        self.last_command = cmd
        rc, stdout, stderr = self.execute_command(client.host, cmd, timeout=int(params.get('timeout', 30)))
        if rc != 0:
            return {
                'success': False,
                'message': f"Failed to prepare client path {path}: {stderr or stdout}",
                'command': cmd,
                'output': stdout + stderr,
            }

        if self._as_bool(params.get('register_cleanup'), default=True):
            restore_mode = self._normalize_file_mode(params.get('restore_mode') or ('700' if path_type == 'directory' else '600'))
            remove_on_cleanup = self._as_bool(params.get('remove_on_cleanup'), default=False)
            self._register_case_finalizer(
                key=self._client_path_finalizer_key(client_name, path),
                step_name='cleanup_client_path',
                desc=f"恢复客户端本地测试路径 {path}",
                callback=self._step_cleanup_client_path,
                params={
                    'client': client_name,
                    'path': path,
                    'mode': restore_mode,
                    'remove': remove_on_cleanup,
                },
            )

        return {
            'success': True,
            'message': f"Client path prepared: {client.host}:{path}",
            'command': cmd,
            'output': stdout,
        }

    @allure.step("清理客户端本地测试路径")
    def _step_cleanup_client_path(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """恢复或移除 prepare_client_path 修改过的客户端本地路径。"""
        client_name = params.get('client', 'fs1')
        client = self.get_client_by_name(client_name)
        if not client:
            return {'success': False, 'message': "Client not found in env config"}

        ok, path, error = self._resolve_client_test_path(client_name, client, params)
        if not ok:
            return {'success': False, 'message': error}

        mode = self._normalize_file_mode(params.get('mode') or params.get('restore_mode'))
        remove = self._as_bool(params.get('remove'), default=False)
        quoted_path = shlex.quote(path)
        commands = []

        if mode:
            commands.append(
                f"if [ -e {quoted_path} ]; then "
                f"chmod {shlex.quote(mode)} {quoted_path} 2>/dev/null || "
                f"sudo -n chmod {shlex.quote(mode)} {quoted_path}; "
                f"fi"
            )

        if remove:
            if not self._is_safe_client_test_path(path):
                return {
                    'success': False,
                    'message': f"Refusing to remove unsafe client path: {path}",
                }
            commands.append(f"rm -rf {quoted_path}")

        if not commands:
            return {
                'success': True,
                'message': f"No cleanup requested for client path: {client.host}:{path}",
                'output': path,
            }

        cmd = " && ".join(commands)
        self.last_command = cmd
        rc, stdout, stderr = self.execute_command(client.host, cmd, timeout=int(params.get('timeout', 30)))
        if rc != 0:
            return {
                'success': False,
                'message': f"Failed to cleanup client path {path}: {stderr or stdout}",
                'command': cmd,
                'output': stdout + stderr,
            }

        self._mark_case_finalizer_done(self._client_path_finalizer_key(client_name, path))
        return {
            'success': True,
            'message': f"Client path cleaned: {client.host}:{path}",
            'command': cmd,
            'output': stdout,
        }

    def _build_client_disk_cleanup_cmd(self, client) -> str:
        mount_path = self._get_client_mount_path(client)
        quoted_mount = shlex.quote(mount_path)
        return (
            f"ps -ef | grep -E 'dingo-client|dingo fs mount' | grep {quoted_mount} "
            f"| grep -v grep | awk '{{print $2}}' | xargs -r kill -9 2>/dev/null || true; "
            f"umount -l {quoted_mount} 2>/dev/null || true"
        )

    def _cleanup_disk_test_resources(self) -> Dict[str, Any]:
        """幂等清理所有 client disk 测试资源，供 run_test_case finally 兜底调用。"""
        resources = list(self._disk_test_resources.values())
        if not resources:
            return {'success': True, 'message': 'No disk test resources'}

        errors = []
        for resource in resources:
            result = self._cleanup_disk_test_resource(resource)
            if not result.get('success', True):
                errors.append(result.get('message', 'unknown cleanup error'))

        self._disk_test_resources.clear()
        if errors:
            return {'success': False, 'message': '; '.join(errors)}
        return {'success': True, 'message': f"Cleaned {len(resources)} disk test resource(s)"}

    def _cleanup_disk_test_resource(self, resource: Dict[str, Any]) -> Dict[str, Any]:
        host = resource.get('host', '')
        client = resource.get('client')
        mount_dir = str(resource.get('mount_dir', '') or '')

        if not host:
            return {'success': True, 'message': 'No disk host recorded'}

        kill_cmd = ''
        if client:
            kill_cmd = self._build_client_disk_cleanup_cmd(client)
        commands = disk_resource.build_cleanup_commands(resource, kill_cmd=kill_cmd)

        outputs = []
        errors = []
        for cmd in commands:
            rc, stdout, stderr = self.execute_command(host, cmd, timeout=60)
            outputs.append(stdout + stderr)
            if rc != 0:
                errors.append(f"{cmd} (rc={rc}): {stderr or stdout}")

        if errors:
            return {
                'success': False,
                'message': f"Failed to clean disk resource {host}:{mount_dir}: {'; '.join(errors)}",
                'output': '\n'.join(outputs),
            }

        logger.info(f"[cleanup-disk] Client test disk removed on {host}:{mount_dir}")
        return {'success': True, 'message': f"Client test disk cleaned up on {host}:{mount_dir}"}

    @allure.step("创建客户端测试磁盘（loop 设备）")
    def _step_setup_test_disk(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """在客户端主机上创建小型 loop 设备用于本地 cache/stage 磁盘容量测试。"""
        client_name = params.get('client', 'fs1')
        client = self.get_client_by_name(client_name)
        if not client:
            return {'success': False, 'message': "Client not found in env config"}

        host = client.host
        size_mb = params.get('size_mb', 500)
        resource = self._get_disk_test_resource(client_name, client, params)
        mount_dir = resource['mount_dir']

        logger.info(f"[setup-test-disk] Creating {size_mb}MB loop device on {host}:{mount_dir}")

        cleanup_result = self._cleanup_disk_test_resource(resource)
        if not cleanup_result.get('success', True):
            return cleanup_result

        quoted_mount = shlex.quote(mount_dir)
        process_user = self.ssh_user or self.run_as_user
        cmds, loop_cmd = disk_resource.build_setup_commands(resource, size_mb, ssh_user=process_user or '')
        for cmd in cmds:
            rc, stdout, stderr = self.execute_command(host, cmd, timeout=30)
            if rc != 0:
                return {
                    'success': False,
                    'message': f"Failed: {cmd} (rc={rc}): {stderr}",
                    'command': cmd,
                    'output': stdout + stderr,
                }
            if cmd == loop_cmd:
                resource['loop_dev'] = stdout.strip().splitlines()[-1] if stdout.strip() else ''

        rc, out, stderr = self.execute_command(host, f"df -h {quoted_mount}", timeout=30)
        if rc != 0:
            return {
                'success': False,
                'message': f"Failed to verify test disk mount: {stderr or out}",
                'command': f"df -h {quoted_mount}",
                'output': out + stderr,
            }
        logger.info(f"[setup-test-disk] Client disk ready: {out.strip()}")
        return {
            'success': True,
            'message': f"{size_mb}MB loop device mounted at {host}:{mount_dir}",
            'output': out,
        }

    @allure.step("填充客户端测试磁盘到目标使用率")
    def _step_fill_test_disk(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """向客户端测试磁盘填充数据，使本地 cache/stage 所在文件系统达到目标剩余空间。"""
        client_name = params.get('client', 'fs1')
        client = self.get_client_by_name(client_name)
        if not client:
            return {'success': False, 'message': "Client not found in env config"}

        host = client.host
        resource = self._get_disk_test_resource(client_name, client, params)
        mount_dir = str(params.get('mount_dir') or resource['mount_dir'])
        target_pct = int(params.get('target_pct', 91))
        fill_file = params.get('fill_file', 'fill_data')
        quoted_mount = shlex.quote(mount_dir)

        rc, out, stderr = self.execute_command(host, f"df -B1 {quoted_mount} | tail -1", timeout=30)
        if rc != 0:
            return {
                'success': False,
                'message': f"Failed to get disk info: {stderr or out}",
                'command': f"df -B1 {quoted_mount} | tail -1",
                'output': out + stderr,
            }

        total_bytes, used_bytes, available_bytes = disk_resource.parse_df_b1_line(out)
        current_pct = int(used_bytes * 100 / total_bytes)

        if current_pct >= target_pct:
            logger.info(f"[fill-disk] Already at {current_pct}%, target={target_pct}%, no fill needed")
            return {'success': True, 'message': f"Disk already at {current_pct}% (target={target_pct}%)"}

        min_free_mb = int(params.get('min_free_mb', 15))
        free_space_ratio = float(params.get('free_space_ratio', 0.0))

        if free_space_ratio > 0:
            sv_cmd = disk_resource.build_statvfs_command(mount_dir)
            rc_sv, sv_out, _ = self.execute_command(host, sv_cmd, timeout=10)
            if rc_sv == 0:
                fill_bytes = disk_resource.calculate_fill_bytes_from_statvfs(
                    sv_out,
                    free_space_ratio=free_space_ratio,
                    min_free_mb=min_free_mb,
                )
                logger.info(f"[fill-disk] statvfs: {sv_out.strip()} -> fill {fill_bytes//1024//1024}MB")
            else:
                fill_bytes = disk_resource.calculate_fill_bytes_from_df(
                    total_bytes,
                    available_bytes,
                    min_free_mb=min_free_mb,
                    free_space_ratio=free_space_ratio,
                )
        else:
            fill_bytes = disk_resource.calculate_fill_bytes_from_df(
                total_bytes,
                available_bytes,
                min_free_mb=min_free_mb,
                target_pct=target_pct,
            )

        if fill_bytes <= 0:
            logger.info("[fill-disk] Disk already at or beyond target, no fill needed")
            return {'success': True, 'message': f"Disk at {current_pct}% (no fill needed)"}

        fill_mb = max(1, math.ceil(fill_bytes / (1024 * 1024)))
        cmd = disk_resource.build_fill_command(mount_dir, fill_file, fill_mb)
        self.last_command = cmd
        logger.info(
            f"[fill-disk] Filling {fill_mb}MB on {host}:{mount_dir} "
            f"(current={current_pct}%, target={target_pct}%, min_free={min_free_mb}MB)"
        )
        rc_fill, fill_stdout, fill_stderr = self.execute_command(host, cmd, timeout=120)
        if rc_fill != 0:
            return {
                'success': False,
                'message': f"Failed to fill disk: {fill_stderr or fill_stdout}",
                'command': cmd,
                'output': fill_stdout + fill_stderr,
            }

        _, out2, _ = self.execute_command(host, f"df -h {quoted_mount} | tail -1", timeout=30)
        logger.info(f"[fill-disk] After fill: {out2.strip()}")
        return {
            'success': True,
            'message': f"Disk filled to ~{target_pct}%: {out2.strip()}",
            'command': cmd,
            'output': out2,
        }

    @allure.step("验证客户端测试磁盘使用率")
    def _step_check_test_disk_usage(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """验证执行器分配的测试磁盘确实达到目标剩余空间比例。"""
        client_name = params.get('client', 'fs1')
        client = self.get_client_by_name(client_name)
        if not client:
            return {'success': False, 'message': "Client not found in env config"}

        resource = self._get_disk_test_resource(client_name, client, params)
        mount_dir = str(params.get('mount_dir') or resource['mount_dir'])
        host = client.host
        cmd = disk_resource.build_statvfs_command(mount_dir)
        self.last_command = cmd

        rc, stdout, stderr = self.execute_command(host, cmd, timeout=10)
        if rc != 0:
            return {
                'success': False,
                'message': f"Failed to read test disk statvfs: {stderr or stdout}",
                'command': cmd,
                'output': stdout + stderr,
            }

        try:
            f_blocks, f_bfree, f_bavail, f_frsize = map(int, stdout.strip().split())
        except ValueError as exc:
            return {
                'success': False,
                'message': f"Failed to parse statvfs output: {exc}",
                'command': cmd,
                'output': stdout,
            }

        total_bytes = f_blocks * f_frsize
        free_bytes = f_bfree * f_frsize
        available_bytes = f_bavail * f_frsize
        free_ratio = f_bfree / f_blocks if f_blocks else 0.0
        available_ratio = f_bavail / f_blocks if f_blocks else 0.0
        used_ratio = 1.0 - free_ratio

        check = verify or {}
        free_ratio_max = check.get('free_ratio_max', params.get('free_ratio_max'))
        available_ratio_max = check.get('available_ratio_max', params.get('available_ratio_max'))
        used_ratio_min = check.get('used_ratio_min', params.get('used_ratio_min'))

        failures = []
        if free_ratio_max is not None and free_ratio > float(free_ratio_max):
            failures.append(f"free_ratio={free_ratio:.4f} > {float(free_ratio_max):.4f}")
        if available_ratio_max is not None and available_ratio > float(available_ratio_max):
            failures.append(f"available_ratio={available_ratio:.4f} > {float(available_ratio_max):.4f}")
        if used_ratio_min is not None and used_ratio < float(used_ratio_min):
            failures.append(f"used_ratio={used_ratio:.4f} < {float(used_ratio_min):.4f}")

        summary = (
            f"mount={mount_dir}, total={total_bytes}, free={free_bytes}, available={available_bytes}, "
            f"free_ratio={free_ratio:.4f}, available_ratio={available_ratio:.4f}, used_ratio={used_ratio:.4f}"
        )
        if failures:
            return {
                'success': False,
                'message': "Test disk usage check failed: " + '; '.join(failures),
                'command': cmd,
                'output': summary,
            }

        return {
            'success': True,
            'message': "Test disk usage verified",
            'command': cmd,
            'output': summary,
        }

    @allure.step("清理客户端测试磁盘")
    def _step_cleanup_test_disk(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """卸载并移除客户端测试用 loop 设备。"""
        client_name = params.get('client', 'fs1')
        client = self.get_client_by_name(client_name)
        if not client:
            return {'success': False, 'message': "Client not found in env config"}

        key = self._disk_resource_key(client_name)
        resource = self._disk_test_resources.get(key)
        if not resource:
            resource = self._get_disk_test_resource(client_name, client, params)

        result = self._cleanup_disk_test_resource(resource)
        self._disk_test_resources.pop(key, None)
        return result

    # ── 缓存管理步骤 ──────────────────────────────────────────────────────────

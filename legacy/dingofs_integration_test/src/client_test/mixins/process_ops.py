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


class ProcessOpsMixin:
    def _get_smooth_upgrade_target_client_binary(self, client) -> str:
        return (
            getattr(client, 'smooth_upgrade_target_client_binary', '')
            or getattr(self.env, 'smooth_upgrade_target_client_binary', '')
        )

    def _build_direct_client_mount_command(
        self,
        client_name: str,
        client,
        params: Dict[str, Any],
        target_binary: str,
    ) -> Dict[str, Any]:
        """Build a direct dingo-client command for smooth upgrade."""
        mode = params.get('mode', 'conf')
        params = self._with_disk_resource_default(params, client_name, client)
        params = self._with_shared_cache_group_default(params, mode)
        daemonize = str(params.get('daemonize', True)).lower()

        if mode == 'conf':
            conf_file = params.get('conf_file', '') or client.client_conf_path
            if not conf_file:
                return {'success': False, 'message': "conf_file is required for mode=conf"}
            override = params.get('override_args') or {}
            override_str = self._build_args_str(override)
            extra_args = f"--conf {conf_file}"
            if override_str:
                extra_args += f" {override_str}"
        elif mode == 'args':
            args_dict = params.get('args') or (client.client_conf if client.client_conf else {})
            override = params.get('override_args') or {}
            if override:
                args_dict = dict(args_dict)
                args_dict.update(override)
            extra_args = self._build_args_str(args_dict)
        elif mode == 'basic':
            extra_args = ''
        else:
            return {'success': False, 'message': f"Unknown mount mode: {mode}. Use conf / args / basic"}

        meta_url = f"mds://{self.mds_addr}/{client.fs_name}"
        parts = [shlex.quote(target_binary), meta_url, self._get_client_mount_path(client)]
        if extra_args:
            parts.append(extra_args)
        parts.append(f"--daemonize={daemonize}")
        return {
            'success': True,
            'command': ' '.join(parts),
            'extra_args': extra_args,
        }

    @allure.step("平滑升级客户端进程")
    def _step_smooth_upgrade_client(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """Run a target dingo-client binary against an existing mount.

        This step intentionally does not unmount, kill, or clean up the mounted
        client. DingoFS smooth upgrade is triggered by starting the target
        dingo-client binary with the same meta-url and mount point.
        """
        client_name = params.get('client', 'fs1')
        client = self.get_client_by_name(client_name)
        if not client:
            return {'success': False, 'message': "Client not found in env config"}

        target_binary = str(
            params.get('target_client_binary')
            or params.get('dingo_client_path')
            or params.get('client_binary_path')
            or self._get_smooth_upgrade_target_client_binary(client)
            or ''
        ).strip()
        if not target_binary:
            return {'success': False, 'message': "target_client_binary is required"}

        host = client.host
        mount_path = self._get_client_mount_path(client)

        verify_exists = self._as_bool(params.get('verify_exists'), default=True)
        if verify_exists:
            exists_cmd = f"test -x {shlex.quote(target_binary)}"
            rc, stdout, stderr = self.execute_command(host, exists_cmd, timeout=int(params.get('check_timeout', 30)))
            if rc != 0:
                return {
                    'success': False,
                    'message': f"target_client_binary is not executable on {host}: {target_binary}",
                    'command': exists_cmd,
                    'output': stdout + stderr,
                }

        if self._as_bool(params.get('require_mounted'), default=True):
            mount_cmd = self._mount_table_cmd(mount_path)
            rc, stdout, stderr = self.execute_command(host, mount_cmd, timeout=10)
            if rc != 0 or mount_path not in stdout:
                return {
                    'success': False,
                    'message': f"Client must be mounted before smooth upgrade: {host}:{mount_path}",
                    'command': mount_cmd,
                    'output': stdout + stderr,
                }

        built = self._build_direct_client_mount_command(client_name, client, params, target_binary)
        if not built.get('success'):
            return built

        upgrade_cmd = built['command']
        self.last_command = upgrade_cmd
        timeout = int(params.get('timeout', 120))
        logger.info(f"[smooth-upgrade] Running target dingo-client on {host}: {upgrade_cmd}")
        rc, stdout, stderr = self._execute_with_remote_timeout(host, upgrade_cmd, timeout, timeout + 30)
        log_command(logger, upgrade_cmd, f"rc={rc}")
        if rc != 0:
            return {
                'success': False,
                'message': f"Smooth upgrade command failed (rc={rc}): {stderr}",
                'command': upgrade_cmd,
                'output': stdout + stderr,
            }

        return {
            'success': True,
            'message': f"Smooth upgrade command accepted for {host}:{mount_path}",
            'command': upgrade_cmd,
            'output': stdout,
        }

    @allure.step("验证客户端进程二进制路径")
    def _step_verify_client_process_exe(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """Verify the running dingo-client process is backed by an expected exe."""
        client_name = params.get('client', 'fs1')
        client = self.get_client_by_name(client_name)
        if not client:
            return {'success': False, 'message': "Client not found in env config"}

        expected = str(
            params.get('expected_exe_path')
            or params.get('target_client_binary')
            or params.get('dingo_client_path')
            or self._get_smooth_upgrade_target_client_binary(client)
            or ''
        ).strip()
        if not expected:
            return {'success': False, 'message': "expected_exe_path is required"}

        host = client.host
        mount_path = self._get_client_mount_path(client)
        timeout = int(params.get('timeout', 60))
        interval = max(0.1, float(params.get('interval', 2)))
        attempts = max(1, int(math.ceil(timeout / interval)))

        expected_resolved = expected
        if self._as_bool(params.get('resolve_expected'), default=True):
            resolve_cmd = f"readlink -f {shlex.quote(expected)}"
            rc, stdout, _ = self.execute_command(host, resolve_cmd, timeout=10)
            if rc == 0 and stdout.strip():
                expected_resolved = stdout.splitlines()[0].strip()

        pid_cmd = self._client_process_cmd(mount_path, pid_only=True)
        last_output = ''
        last_paths: List[str] = []
        self.last_command = pid_cmd

        for attempt in range(attempts):
            rc, pid_stdout, pid_stderr = self.execute_command(host, pid_cmd, timeout=10)
            pids = [pid for pid in pid_stdout.split() if pid.strip()]
            last_output = pid_stdout + pid_stderr
            if rc == 0 and pids:
                paths = []
                for pid in pids:
                    exe_cmd = f"readlink -f /proc/{shlex.quote(pid)}/exe"
                    exe_rc, exe_stdout, exe_stderr = self.execute_command(host, exe_cmd, timeout=10)
                    if exe_rc == 0 and exe_stdout.strip():
                        paths.extend(line.strip() for line in exe_stdout.splitlines() if line.strip())
                    else:
                        last_output += exe_stdout + exe_stderr
                last_paths = paths
                if expected_resolved in paths:
                    if self._as_bool(params.get('verify_mount'), default=True):
                        mount_cmd = self._mount_table_cmd(mount_path)
                        mount_rc, mount_stdout, mount_stderr = self.execute_command(host, mount_cmd, timeout=10)
                        if mount_rc != 0 or mount_path not in mount_stdout:
                            return {
                                'success': False,
                                'message': f"Client process exe matched but mount is not present: {host}:{mount_path}",
                                'command': mount_cmd,
                                'output': mount_stdout + mount_stderr,
                            }
                    return {
                        'success': True,
                        'message': f"dingo-client exe matched expected path: {expected_resolved}",
                        'command': pid_cmd,
                        'output': '\n'.join(paths),
                    }

            if attempt < attempts - 1:
                time.sleep(interval)

        actual = ', '.join(last_paths) if last_paths else '<none>'
        return {
            'success': False,
            'message': (
                f"dingo-client exe did not match expected path after {timeout}s: "
                f"expected={expected_resolved}, actual={actual}"
            ),
            'command': pid_cmd,
            'output': last_output or actual,
        }

    @allure.step("向客户端进程发送信号")
    def _step_kill_client(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """向 dingo-client 进程发送信号（默认 SIGTERM=15）

        参数:
            client: 客户端名称，默认 fs1
            signal: 信号数字，默认 15 (SIGTERM)
        """
        client = self.get_client_by_name(params.get('client', 'fs1'))
        if not client:
            return {'success': False, 'message': "Client not found in env config"}

        host = client.host
        mount_path = self._get_client_mount_path(client)
        signal_num = params.get('signal', 15)

        pid_cmd = self._client_process_cmd(mount_path, pid_only=True)
        rc, pid_stdout, pid_stderr = self.execute_command(host, pid_cmd, timeout=10)
        pids = [pid for pid in pid_stdout.split() if pid.strip()]
        if rc != 0 or not pids:
            return {
                'success': False,
                'message': f"No dingo-client process found for {host}:{mount_path}",
                'command': pid_cmd,
                'output': pid_stdout + pid_stderr,
            }

        kill_cmd = (
            f"{pid_cmd} | xargs -r kill -{signal_num}"
        )
        self.last_command = kill_cmd
        logger.info(
            f"[kill-client] Sending signal {signal_num} to dingo-client on "
            f"{host}:{mount_path}, pids={','.join(pids)}"
        )

        rc, stdout, stderr = self.execute_command(host, kill_cmd)
        if rc != 0 and stderr.strip():
            return {
                'success': False,
                'message': f"Failed to send signal (rc={rc}): {stderr}",
                'command': kill_cmd,
                'output': stdout + stderr,
            }

        logger.info(f"[kill-client] Signal {signal_num} sent to dingo-client on {host}:{mount_path}")
        return {
            'success': True,
            'message': f"Signal {signal_num} sent to dingo-client on {host}:{mount_path}, pids={','.join(pids)}",
            'command': kill_cmd,
            'output': stdout,
        }

    @allure.step("验证客户端进程已退出")
    def _step_verify_client_exited(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """验证 dingo-client 进程已退出且挂载点已卸载

        参数:
            client:  客户端名称，默认 fs1
            timeout: 最大等待秒数，默认 30
        """
        client = self.get_client_by_name(params.get('client', 'fs1'))
        if not client:
            return {'success': False, 'message': "Client not found in env config"}

        host = client.host
        mount_path = self._get_client_mount_path(client)
        timeout = params.get('timeout', 30)

        check_cmd = self._client_process_cmd(mount_path)
        mount_cmd = self._mount_table_cmd(mount_path)
        self.last_command = f"{check_cmd}; {mount_cmd}"
        proc_stdout = ''
        mount_stdout = ''

        for attempt in range(max(1, timeout // 3)):
            time.sleep(3)
            _, proc_stdout, proc_stderr = self.execute_command(host, check_cmd, timeout=10)
            mount_rc, mount_stdout, mount_stderr = self.execute_command(host, mount_cmd, timeout=10)
            process_gone = not proc_stdout.strip()
            mount_gone = mount_rc != 0 or mount_path not in mount_stdout
            if process_gone and mount_gone:
                logger.info(
                    f"[verify-exited] dingo-client exited and mount point unmounted on "
                    f"{host}:{mount_path} (attempt {attempt + 1})"
                )
                return {
                    'success': True,
                    'message': f"dingo-client exited and mount point unmounted on {host}:{mount_path}",
                    'command': self.last_command,
                    'output': proc_stdout + proc_stderr + mount_stdout + mount_stderr,
                }
            logger.info(
                f"[verify-exited] waiting for exit/unmount "
                f"(attempt {attempt + 1}/{max(1, timeout // 3)}): "
                f"process_gone={process_gone}, mount_gone={mount_gone}"
            )

        return {
            'success': False,
            'message': (
                f"dingo-client process or mount point still present after {timeout}s "
                f"on {host}:{mount_path}"
            ),
            'command': self.last_command,
            'output': proc_stdout + mount_stdout,
        }

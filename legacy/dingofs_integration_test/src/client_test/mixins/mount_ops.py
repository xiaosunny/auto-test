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


class MountOpsMixin:
    def _mount_cache_dir_arg(self, params: Dict[str, Any], client, mode: str) -> str:
        override = params.get('override_args') or {}
        if override.get('--cache_dir'):
            return str(override.get('--cache_dir'))
        if params.get('cache_dir') or params.get('--cache_dir'):
            return str(params.get('cache_dir') or params.get('--cache_dir'))
        if mode == 'args':
            args_dict = params.get('args') or (client.client_conf if client.client_conf else {})
            if args_dict.get('--cache_dir'):
                return str(args_dict.get('--cache_dir'))
        return ''

    def _ensure_mount_cache_dirs(self, host: str, raw_cache_dir: str, timeout: int = 30) -> Tuple[bool, str, str]:
        dirs = self._cache_dir_paths_from_arg(raw_cache_dir) if raw_cache_dir else []
        outputs = []
        for cache_dir in dirs:
            mkdir_cmd = f"mkdir -p {shlex.quote(cache_dir)}"
            rc, stdout, stderr = self.execute_command(host, mkdir_cmd, timeout=timeout)
            outputs.append(stdout + stderr)
            if rc != 0:
                return False, mkdir_cmd, stdout + stderr
        return True, '', ''.join(outputs)

    @allure.step("清理客户端本地 cache_dir")
    def _step_cleanup_client_cache_dirs(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        client_name = params.get('client', 'fs1')
        client = self.get_client_by_name(client_name)
        if not client:
            return {'success': False, 'message': "Client not found in env config"}

        raw_cache_dir = params.get('cache_dir') or params.get('--cache_dir') or ''
        dirs = self._cache_dir_paths_from_arg(raw_cache_dir)
        if not dirs:
            return {'success': True, 'message': "No client cache dirs to clean"}

        outputs = []
        for cache_dir in dirs:
            if not self._is_safe_client_test_path(cache_dir):
                return {
                    'success': False,
                    'message': f"Refusing to remove unsafe client cache dir: {cache_dir}",
                    'output': '\n'.join(outputs),
                }
            cmd = f"rm -rf {shlex.quote(cache_dir)}"
            rc, stdout, stderr = self.execute_command(client.host, cmd, timeout=int(params.get('timeout', 60)))
            outputs.append(stdout + stderr)
            if rc != 0:
                return {
                    'success': False,
                    'message': f"Failed to remove client cache dir {cache_dir}: {stderr or stdout}",
                    'command': cmd,
                    'output': '\n'.join(outputs),
                }

        return {
            'success': True,
            'message': f"Client cache dirs cleaned: {', '.join(dirs)}",
            'command': "rm -rf <client_cache_dirs>",
            'output': '\n'.join(outputs),
        }

    def _do_mount(self, host: str, dingo_tool: str, mds_addr: str, fs_name: str,
                  mount_path: str, extra_args: str, daemonize: str) -> Dict[str, Any]:
        """公共挂载执行逻辑：创建目录、执行挂载命令、等待验证"""
        mkdir_cmd = DingoCommandTemplate.Linux.create_dir.format(path=mount_path)
        self.execute_command(host, mkdir_cmd)

        parts = [dingo_tool, f"fs mount mds://{mds_addr}/{fs_name}", mount_path]
        if extra_args:
            parts.append(extra_args)
        parts.append(f"--daemonize={daemonize}")
        cmd = ' '.join(parts)
        mount_timeout = 120

        self.last_command = cmd
        logger.info(f"Mounting client on {host}: {cmd}")

        def run_mount_once() -> Tuple[int, str, str]:
            return self._execute_with_remote_timeout(host, cmd, mount_timeout, mount_timeout + 30)

        def cleanup_failed_mount() -> None:
            self._execute_with_remote_timeout(host, f"umount -l {mount_path} 2>/dev/null || true", 30)
            kill_cmd = (
                f"ps -ef | grep -E 'dingo-client|dingo fs mount' | grep '{mount_path}' "
                f"| grep -v grep | awk '{{print $2}}' | xargs -r kill -9 2>/dev/null || true"
            )
            self.execute_command(host, kill_cmd, timeout=30)

        def verify_mount_state(attempts: int = 10) -> Optional[Dict[str, Any]]:
            verify_cmd = f"df -h {mount_path} 2>&1"
            mount_check_cmd = f"mount | grep 'on {mount_path} ' || true"
            for attempt in range(attempts):
                time.sleep(3)
                try:
                    _, mount_out, _ = self.execute_command(host, mount_check_cmd, timeout=10)
                except TimeoutError as e:
                    logger.warning(f"Mount table check timed out on {host}: {e}")
                    mount_out = ''
                if mount_path in mount_out:
                    logger.info(f"Mount verified by mount table: {mount_out.strip()}")
                    return {
                        'success': True,
                        'message': 'Client mounted successfully',
                        'command': cmd,
                        'output': mount_out,
                    }

                try:
                    rc2, stdout2, _ = self.execute_command(host, verify_cmd, timeout=10)
                    if rc2 == 0 and mount_path in stdout2:
                        logger.info(f"Mount verified: {stdout2.strip()}")
                        return {
                            'success': True,
                            'message': 'Client mounted successfully',
                            'command': cmd,
                            'output': stdout2,
                        }
                except TimeoutError as e:
                    logger.warning(f"df mount check timed out on {host}: {e}")
                logger.info(f"Waiting for mount point (attempt {attempt + 1}/{attempts})...")
            return None

        rc, stdout, stderr = run_mount_once()
        log_command(logger, cmd, f"rc={rc}, stdout={stdout}, stderr={stderr}")

        if rc != 0:
            mounted = verify_mount_state(attempts=1)
            if mounted:
                return mounted

            # 重试一次：清理残留状态后重新挂载
            logger.warning(f"Mount failed (rc={rc}), retrying after cleanup...")
            cleanup_failed_mount()
            time.sleep(3)
            rc, stdout, stderr = run_mount_once()
            log_command(logger, cmd, f"retry rc={rc}, stdout={stdout}, stderr={stderr}")
            if rc != 0:
                mounted = verify_mount_state(attempts=1)
                if mounted:
                    return mounted

                cleanup_failed_mount()
                return {
                    'success': False,
                    'message': f"Mount command failed (rc={rc}): {stderr}",
                    'command': cmd,
                    'output': stdout + stderr,
                }

        mounted = verify_mount_state(attempts=5)
        if mounted:
            return mounted

        cleanup_failed_mount()
        return {
            'success': False,
            'message': f"Mount point {mount_path} not found after mounting",
            'command': cmd,
            'output': '',
        }

    @allure.step("挂载客户端")
    def _step_mount_client(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """统一客户端挂载入口，通过 mode 区分启动方式

        参数:
            client:        客户端名称，如 fs1，默认 fs1
            mode:          启动方式，conf（默认）/ args / basic
            daemonize:     是否后台运行，默认 true

            mode=conf 专用：
                conf_file:     配置文件路径（必填）
                override_args: 覆盖参数字典，追加在 --conf 之后，命令行优先级更高

            mode=args 专用：
                args:          参数字典 {--flag: value}；不指定则使用 env client_conf

            mode=basic：无额外参数
        """
        client_name = params.get('client', 'fs1')
        client = self.get_client_by_name(client_name)
        if not client:
            return {'success': False, 'message': "Client not found in env config"}

        host = client.host
        mount_path = self._get_client_mount_path(client)
        fs_name = client.fs_name
        mds_addr = self.mds_addr
        dingo_tool = self._get_dingo_tool(client)
        daemonize = str(params.get('daemonize', True)).lower()
        mode = params.get('mode', 'conf')
        params = self._with_disk_resource_default(params, client_name, client)
        params = self._with_shared_cache_group_default(params, mode)
        disk_cache_dir = params.get('_disk_cache_dir', '')
        if disk_cache_dir:
            mkdir_cmd = f"mkdir -p {shlex.quote(disk_cache_dir)}"
            rc, stdout, stderr = self.execute_command(host, mkdir_cmd, timeout=30)
            if rc != 0:
                return {
                    'success': False,
                    'message': f"Failed to create local disk cache dir {disk_cache_dir}: {stderr or stdout}",
                    'command': mkdir_cmd,
                    'output': stdout + stderr,
                }

        raw_cache_dir = self._mount_cache_dir_arg(params, client, mode)
        ok, failed_cmd, output = self._ensure_mount_cache_dirs(host, raw_cache_dir)
        if not ok:
            return {
                'success': False,
                'message': f"Failed to create local cache dir from --cache_dir: {output}",
                'command': failed_cmd,
                'output': output,
            }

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

        result = self._do_mount(host, dingo_tool, mds_addr, fs_name, mount_path, extra_args, daemonize)
        if not result.get('success') and raw_cache_dir and self._as_bool(params.get('cleanup_cache_dirs'), default=False):
            self._step_cleanup_client_cache_dirs({
                'client': client_name,
                'cache_dir': raw_cache_dir,
            })
        if result.get('success'):
            if raw_cache_dir:
                self._client_cache_contexts[client_name] = {'--cache_dir': raw_cache_dir}
            if raw_cache_dir and self._as_bool(params.get('cleanup_cache_dirs'), default=False):
                self._register_case_finalizer(
                    key=f"client-cache-dirs:{client_name}:{raw_cache_dir}",
                    step_name='cleanup_client_cache_dirs',
                    desc=f"用例结束时清理客户端本地 cache_dir {client_name}",
                    callback=self._step_cleanup_client_cache_dirs,
                    params={
                        'client': client_name,
                        'cache_dir': raw_cache_dir,
                    },
                )
            self._register_case_finalizer(
                key=f"mount:{client_name}",
                step_name='stop_and_umount',
                desc=f"用例结束时卸载客户端 {client_name}",
                callback=self._step_stop_and_umount,
                params={'client': client_name},
            )
        return result

    # ── 向后兼容 wrapper ────────────────────────────────────────────────────────

    @allure.step("通过配置文件挂载客户端")
    def _step_mount_client_with_conf(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        return self._step_mount_client(dict(params, mode='conf'), verify)

    @allure.step("通过命令行参数挂载客户端")
    def _step_mount_client_with_args(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        return self._step_mount_client(dict(params, mode='args'), verify)

    @allure.step("无参数挂载客户端")
    def _step_mount_client_basic(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        return self._step_mount_client(dict(params, mode='basic'), verify)

    @allure.step("验证挂载点可访问")
    def _step_verify_mount(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """验证挂载点可正常访问

        参数:
            client: 客户端名称，如 fs1
        """
        client_name = params.get('client', 'fs1')
        client = self.get_client_by_name(client_name)
        if not client:
            return {'success': False, 'message': "Client not found in env config"}

        host = client.host
        mount_path = self._get_client_mount_path(client)

        cmd = (
            f"mount | grep 'on {mount_path} ' "
            f"&& timeout --kill-after=5s 30s ls {mount_path}"
        )
        self.last_command = cmd
        try:
            rc, stdout, stderr = self.execute_command(host, cmd, timeout=45)
        except TimeoutError as e:
            return {
                'success': False,
                'message': f"Mount verification timed out: {e}",
                'command': cmd,
                'output': '',
            }
        log_command(logger, cmd, f"rc={rc}")

        if rc != 0:
            return {
                'success': False,
                'message': f"Mount verification failed: {stderr}",
                'command': cmd,
                'output': stdout + stderr,
            }

        return {'success': True, 'message': 'Mount point accessible', 'command': cmd, 'output': stdout}

    @allure.step("清理客户端测试数据")
    def _step_cleanup_client_data(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """清理单个客户端在挂载点下的专属测试数据目录内容。

        只清理 /mount/clientN/ 下的内容，保留 clientN 目录本身。
        """
        client_name = params.get('client', 'fs1')
        client = self.get_client_by_name(client_name)
        if not client:
            return {'success': False, 'message': "Client not found in env config"}

        host = client.host
        mount_path = self._get_client_mount_path(client).rstrip('/')
        data_dir = self._get_client_data_dir(client, client_name).rstrip('/')

        expected_prefix = mount_path + '/'
        if not mount_path or not data_dir.startswith(expected_prefix) or data_dir == mount_path:
            return {
                'success': False,
                'message': f"Unsafe cleanup path: mount_path={mount_path}, data_dir={data_dir}",
            }

        quoted_data_dir = shlex.quote(data_dir)
        cleanup_cmd = (
            f"cd /tmp && mkdir -p {quoted_data_dir} && "
            f"find {quoted_data_dir} -mindepth 1 -maxdepth 1 -exec rm -rf -- {{}} +"
        )
        sudo_cleanup_cmd = (
            f"cd /tmp && sudo -n mkdir -p {quoted_data_dir} && "
            f"sudo -n find {quoted_data_dir} -mindepth 1 -maxdepth 1 -exec rm -rf -- {{}} +"
        )
        self.last_command = cleanup_cmd
        logger.info(f"[cleanup-data] Clearing {host}:{data_dir}")
        rc, stdout, stderr = self.execute_command(host, cleanup_cmd, timeout=params.get('timeout', 600))
        if rc != 0:
            logger.warning(
                f"[cleanup-data] Normal cleanup failed for {host}:{data_dir}, "
                f"trying sudo -n fallback: {stderr}"
            )
            self.last_command = sudo_cleanup_cmd
            sudo_rc, sudo_stdout, sudo_stderr = self.execute_command(
                host,
                sudo_cleanup_cmd,
                timeout=params.get('timeout', 600),
            )
            if sudo_rc == 0:
                cleanup_cmd = sudo_cleanup_cmd
                stdout = stdout + sudo_stdout
                stderr = stderr + sudo_stderr
            else:
                output = (
                    "normal cleanup output:\n"
                    f"{stdout}{stderr}\n"
                    "sudo fallback output:\n"
                    f"{sudo_stdout}{sudo_stderr}"
                )
                return {
                    'success': False,
                    'message': (
                        f"Failed to cleanup data dir {data_dir}; "
                        f"normal rc={rc}, sudo fallback rc={sudo_rc}: {sudo_stderr or stderr}"
                    ),
                    'command': sudo_cleanup_cmd,
                    'output': output,
                }

        verify_cmd = f"cd /tmp && find {quoted_data_dir} -mindepth 1 -maxdepth 1 -print -quit 2>/dev/null"
        sudo_verify_cmd = (
            f"cd /tmp && sudo -n find {quoted_data_dir} "
            f"-mindepth 1 -maxdepth 1 -print -quit 2>/dev/null"
        )
        rc2, remaining, stderr2 = self.execute_command(host, verify_cmd, timeout=60)
        if rc2 != 0:
            logger.warning(
                f"[cleanup-data] Normal cleanup verification failed for {host}:{data_dir}, "
                f"trying sudo -n fallback: {stderr2}"
            )
            sudo_rc2, sudo_remaining, sudo_stderr2 = self.execute_command(host, sudo_verify_cmd, timeout=60)
            if sudo_rc2 != 0:
                output = (
                    "normal verify output:\n"
                    f"{remaining}{stderr2}\n"
                    "sudo fallback verify output:\n"
                    f"{sudo_remaining}{sudo_stderr2}"
                )
                return {
                    'success': False,
                    'message': (
                        f"Failed to verify cleanup for {data_dir}; "
                        f"normal rc={rc2}, sudo fallback rc={sudo_rc2}: {sudo_stderr2 or stderr2}"
                    ),
                    'command': sudo_verify_cmd,
                    'output': output,
                }
            verify_cmd = sudo_verify_cmd
            remaining = sudo_remaining

        if remaining.strip():
            return {
                'success': False,
                'message': f"Data dir is not empty after cleanup: {data_dir}",
                'command': verify_cmd,
                'output': remaining,
            }

        return {
            'success': True,
            'message': f"Client data cleaned: {host}:{data_dir}",
            'command': cleanup_cmd,
            'output': data_dir,
        }

    @allure.step("关闭客户端进程并卸载挂载点")
    def _step_stop_and_umount(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """强制终止客户端进程并执行 umount

        参数:
            client: 客户端名称，如 fs1
        """
        client = self.get_client_by_name(params.get('client', 'fs1'))
        if not client:
            return {'success': False, 'message': "Client not found in env config"}

        host = client.host
        mount_path = self._get_client_mount_path(client)
        dingo_tool = self._get_dingo_tool(client)

        # 先尝试 umount（优雅卸载）
        umount_cmd = DingoCommandTemplate.FileSystem.umount_fs.format(
            dingo_tool_path=dingo_tool,
            mount_path=mount_path,
        )
        self.last_command = umount_cmd
        logger.info(f"Unmounting {mount_path} on {host}")
        rc, stdout, stderr = self._execute_with_remote_timeout(host, umount_cmd, 60)
        log_command(logger, umount_cmd, f"rc={rc}")

        if rc != 0:
            # 已经不在 /etc/mtab 中，说明已卸载，视为成功
            if 'not found in' in stderr and 'mtab' in stderr:
                logger.info(f"Mount point {mount_path} already unmounted")
            else:
                logger.warning(f"Graceful umount failed (rc={rc}): {stderr}, trying force kill...")
                # 强制终止进程后再 umount。dingo fs mount 拉起后的常驻进程是 dingo-client，
                # 不能只按 dingo 工具路径匹配，否则异常挂载场景下会漏杀。
                stop_cmd = f"{self._client_process_cmd(mount_path, pid_only=True)} | xargs -r kill -9 2>/dev/null || true"
                self.execute_command(host, stop_cmd)
                time.sleep(2)
                rc, stdout, stderr = self._execute_with_remote_timeout(host, umount_cmd, 60)
                if rc != 0 and 'not found in' not in stderr:
                    return {
                        'success': False,
                        'message': f"Umount failed after force kill (rc={rc}): {stderr}",
                        'command': umount_cmd,
                        'output': stdout + stderr,
                    }

        # 等待 dingo-client 进程完全退出（umount -l 是懒卸载，进程需要 flush 后才退出）
        wait_cmd = f"ps -ef | grep dingo-client | grep '{mount_path}' | grep -v grep"
        for attempt in range(15):
            time.sleep(2)
            _, proc_out, _ = self.execute_command(host, wait_cmd)
            if not proc_out.strip():
                break
            logger.info(f"Waiting for dingo-client to exit (attempt {attempt + 1}/15)...")
        else:
            # 超时仍未退出，强制 kill（直接按进程名+挂载点搜索，不依赖 dingo_tool_path）
            logger.warning(f"dingo-client still running after umount, force killing...")
            force_kill_cmd = (
                f"ps -ef | grep 'dingo-client' | grep '{mount_path}' "
                f"| grep -v grep | awk '{{print $2}}' | xargs -r kill -9 2>/dev/null || true"
            )
            self.execute_command(host, force_kill_cmd)
            time.sleep(2)

        logger.info(f"Client stopped and unmounted: {mount_path}")
        client_name = params.get('client', 'fs1')
        self._client_cache_contexts.pop(client_name, None)
        self._mark_case_finalizer_done(f"mount:{client_name}")
        return {
            'success': True,
            'message': 'Client stopped and unmounted successfully',
            'command': umount_cmd,
            'output': stdout,
        }

    # ── 磁盘容量测试步骤 ─────────────────────────────────────────────────────

    @allure.step("挂载客户端（期望失败）")
    def _step_mount_client_expect_fail(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """挂载客户端，期望启动失败，用于验证非法参数的错误处理

        使用 --daemonize false（前台运行）捕获同步错误输出，
        若挂载意外成功则卸载并标记测试失败。

        参数（与 mount_client 相同）:
            client, mode, conf_file, override_args, args

        verify 规则（在 YAML verify 字段中定义）:
            stderr_contains: "xxx"  — 错误输出中包含指定字符串
            stdout_contains: "xxx"  — 标准输出中包含指定字符串
        """
        client = self.get_client_by_name(params.get('client', 'fs1'))
        if not client:
            return {'success': False, 'message': "Client not found in env config"}

        host = client.host
        mount_path = self._get_client_mount_path(client)
        fs_name = client.fs_name
        mds_addr = self.mds_addr
        dingo_tool = self._get_dingo_tool(client)
        mode = params.get('mode', 'conf')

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
            extra_args = self._build_args_str(args_dict)
        elif mode == 'basic':
            extra_args = ''
        else:
            return {'success': False, 'message': f"Unknown mount mode: {mode}. Use conf / args / basic"}

        self.execute_command(host, f"mkdir -p {mount_path}")

        # 前台运行（--daemonize false）以便同步捕获错误输出
        parts = [dingo_tool, f"fs mount mds://{mds_addr}/{fs_name}", mount_path]
        if extra_args:
            parts.append(extra_args)
        parts.append("--daemonize=false")
        cmd = ' '.join(parts)

        self.last_command = cmd
        logger.info(f"[mount-expect-fail] Trying mount on {host}: {cmd}")
        rc, stdout, stderr = self.execute_command(host, cmd, timeout=30)
        output = stdout + stderr
        logger.info(f"[mount-expect-fail] rc={rc}, output={output[:500]}")

        # 等待一下再确认挂载状态
        time.sleep(3)
        _, df_out, _ = self.execute_command(host, f"df -h {mount_path} 2>&1")
        actually_mounted = mount_path in df_out

        if actually_mounted:
            logger.warning(f"[mount-expect-fail] Mount unexpectedly succeeded, cleaning up...")
            self.execute_command(host, f"umount -l {mount_path} 2>/dev/null || true")
            kill_cmd = (
                f"ps -ef | grep dingo-client | grep '{mount_path}' "
                f"| grep -v grep | awk '{{print $2}}' | xargs -r kill -9 2>/dev/null || true"
            )
            self.execute_command(host, kill_cmd)
            return {
                'success': False,
                'message': f"Mount was expected to fail but succeeded on {host}:{mount_path}",
                'command': cmd,
                'output': output,
            }

        # 挂载失败（符合预期），校验 verify 规则
        verify_dict = verify or {}
        verify_results = []
        all_passed = True

        stderr_contains = verify_dict.get('stderr_contains')
        if stderr_contains:
            found = stderr_contains.lower() in output.lower()
            status = "PASS" if found else "FAIL"
            verify_results.append(f"  stderr_contains '{stderr_contains}': {'found' if found else 'NOT found'} → {status}")
            logger.info(f"[mount-expect-fail] stderr_contains '{stderr_contains}': {'found' if found else 'NOT found'}")
            if not found:
                all_passed = False

        stdout_contains = verify_dict.get('stdout_contains')
        if stdout_contains:
            found = stdout_contains.lower() in output.lower()
            status = "PASS" if found else "FAIL"
            verify_results.append(f"  stdout_contains '{stdout_contains}': {'found' if found else 'NOT found'} → {status}")
            logger.info(f"[mount-expect-fail] stdout_contains '{stdout_contains}': {'found' if found else 'NOT found'}")
            if not found:
                all_passed = False

        verify_summary = '\n'.join(verify_results) if verify_results else 'mount failed as expected (no string verify)'

        if not all_passed:
            return {
                'success': False,
                'message': f"Mount failed as expected but output check failed:\n{verify_summary}",
                'command': cmd,
                'output': output[:2000],
            }

        return {
            'success': True,
            'message': f"Mount failed as expected:\n{verify_summary}",
            'command': cmd,
            'output': output[:2000],
        }

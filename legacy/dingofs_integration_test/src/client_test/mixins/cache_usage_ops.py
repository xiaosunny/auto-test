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


class CacheUsageOpsMixin:
    @staticmethod
    def _parse_cache_flag_value(flag_name: str, raw: str) -> Optional[str]:
        """Best-effort parser for brpc/gflags flag query responses."""
        if raw is None:
            return None

        text = str(raw)
        quoted_value = re.search(r'\bvalue=["\']([^"\']+)["\']', text, re.IGNORECASE)
        if quoted_value:
            return quoted_value.group(1).strip()

        text = re.sub(r"<[^>]+>", " ", text)
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            return None

        flag_pattern = re.escape(str(flag_name or ""))
        for pattern in (
            rf"(?:^|\s)(?:--?)?{flag_pattern}(?:\s*\([^)]*\))?\s*\|\s*([^\s|]+)",
            rf"(?:^|\s)(?:--?)?{flag_pattern}\s*[:=]\s*([^\s,;]+)",
            r"(?:^|\s)value\s*[:=]\s*([^\s,;]+)",
            r"(?:^|\s)current(?:_value)?\s*[:=]\s*([^\s,;]+)",
        ):
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                return match.group(1).strip().strip('"\'')

        if re.fullmatch(r"-?\d+(?:\.\d+)?", text):
            return text
        return None

    def _read_cache_flag_value(
        self,
        host: str,
        flag_url: str,
        flag_name: str,
        fallback: Any,
        command_outputs: List[str],
        node_label: str,
        log_prefix: str,
    ) -> str:
        query_cmd = f"curl -fsS --max-time 5 {shlex.quote(f'{flag_url}/{flag_name}')}"
        rc, stdout, stderr = self.execute_command(host, query_cmd, timeout=10)
        command_outputs.append(f"$ {query_cmd}\n{stdout}{stderr}")
        if rc != 0:
            logger.warning(
                f"[{log_prefix}] Failed to read {flag_name} on {node_label} "
                f"(rc={rc}), fallback={fallback}"
            )
            return str(fallback)

        value = self._parse_cache_flag_value(flag_name, stdout)
        if value is None:
            logger.warning(
                f"[{log_prefix}] Failed to parse {flag_name} on {node_label}, "
                f"fallback={fallback}, raw={stdout[:120]!r}"
            )
            return str(fallback)

        logger.info(f"[{log_prefix}] Original {flag_name} on {node_label}: {value}")
        return value

    @allure.step("清理本地缓存")
    def _step_clear_local_cache(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """清理客户端本地缓存目录内容

        参数:
            client:    客户端名称，如 fs1
            cache_dir: 缓存目录（可选，默认从 mount args 的 --cache_dir 或 env 的 client_conf 中获取）
        """
        client = self.get_client_by_name(params.get('client', 'fs1'))
        if not client:
            return {'success': False, 'message': "Client not found in env config"}

        host = client.host
        cache_dir = params.get('cache_dir') or client.client_conf.get('--cache_dir', '')
        if not cache_dir:
            return {'success': False, 'message': "No cache_dir configured for this client"}

        # 支持逗号分隔的多目录
        dirs = [d.strip() for d in cache_dir.split(',') if d.strip()]
        cleared = []
        for d in dirs:
            cmd = f"rm -rf {d}/* 2>/dev/null; echo cleared"
            self.last_command = cmd
            logger.info(f"Clearing local cache on {host}: {d}")
            self.execute_command(host, cmd)
            cleared.append(f"{host}:{d}")

        return {
            'success': True,
            'message': f"Local cache cleared: {', '.join(cleared)}",
            'command': f"rm -rf <cache_dirs>/*",
            'output': ', '.join(cleared),
        }

    @allure.step("清理远程缓存")
    def _step_clear_remote_cache(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """清理所有远程缓存节点的缓存目录内容

        参数:
            无必填参数，自动使用 env.remote_caches 中各节点的 --cache_dir
        """
        if not self.env or not self.env.remote_caches:
            return {'success': False, 'message': "No remote caches configured in env"}

        cleared = []
        for cache_config in self.env.remote_caches:
            host = cache_config.host
            cache_dir = cache_config.remote_cache_conf.get('--cache_dir', '')
            if not cache_dir:
                logger.warning(f"No cache_dir for remote cache on {host}, skipping")
                continue

            # 支持逗号分隔的多目录
            dirs = [d.strip() for d in cache_dir.split(',') if d.strip()]
            for d in dirs:
                cmd = f"rm -rf {d}/* 2>/dev/null; echo cleared"
                logger.info(f"Clearing remote cache on {host}: {d}")
                self.execute_command(host, cmd)
                cleared.append(f"{host}:{d}")

        if not cleared:
            return {'success': False, 'message': "No remote cache dirs found to clear"}

        return {
            'success': True,
            'message': f"Remote cache cleared: {', '.join(cleared)}",
            'command': f"rm -rf <remote_cache_dirs>/*",
            'output': ', '.join(cleared),
        }

    @allure.step("清理内核页缓存")
    def _step_drop_page_cache(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """清理客户端主机的内核页缓存，强制后续读取走 FUSE 层

        参数:
            client: 客户端名称，如 fs1
        """
        client = self.get_client_by_name(params.get('client', 'fs1'))
        if not client:
            return {'success': False, 'message': "Client not found in env config"}

        host = client.host
        timeout_s = int(params.get('timeout', 60))
        cmd = "sh -c 'sync && echo 3 | sudo -n tee /proc/sys/vm/drop_caches > /dev/null'"
        logger.info(f"Dropping page cache on {host}")
        rc, stdout, stderr = self._execute_with_remote_timeout(host, cmd, timeout_s, timeout_s + 30)
        if rc != 0:
            return {'success': False, 'message': f"Failed to drop page cache: {stderr}",
                    'command': cmd, 'output': stdout + stderr}

        return {'success': True, 'message': f'Page cache dropped on {host}', 'command': cmd}

    @allure.step("通过API清理客户端本地缓存")
    def _step_clear_local_cache_via_api(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """通过客户端 HTTP API 清理本地磁盘缓存

        流程：
        1. 设置 cache_expire_s=1（立即过期）
        2. 设置 cache_cleanup_expire_interval_ms=10（加速清理）
        3. 轮询 disk_cache_*_used_bytes 直到全部为 0
        4. 恢复 cache_expire_s 和 cleanup_interval 为修改前原值

        参数:
            client:          客户端名称，如 fs1
            timeout:         最大等待秒数，默认 60
            expire_default:  原值读取失败时使用的 cache_expire_s 兜底值，默认 259200
            cleanup_interval_default: 原值读取失败时使用的 cleanup interval 兜底值，默认 1000
            zero_tolerance_bytes: 清理后 used_bytes 容差，默认 1MB，支持 1MB/10MB 等单位
        """
        client = self.get_client_by_name(params.get('client', 'fs1'))
        if not client:
            return {'success': False, 'message': "Client not found in env config"}

        host = client.host
        listen_ip = params.get('listen_ip') or params.get('ip') or host
        port = params.get('listen_port') or params.get('port') or client.client_conf.get('--vfs_dummy_server_port', '10003')
        timeout_s = int(params.get('timeout', 60))
        expire_default = params.get('expire_default', 259200)
        cleanup_interval_default = params.get('cleanup_interval_default', 1000)
        zero_tolerance = self._parse_bytes_threshold(params.get(
            'zero_tolerance_bytes',
            DEFAULT_CACHE_USAGE_ZERO_TOLERANCE_BYTES,
        ))
        flag_url = f"http://{listen_ip}:{port}/flags"
        vars_url = f"http://{listen_ip}:{port}/vars"
        node_label = f"{listen_ip}:{port}"
        command_outputs = []
        total_used = -1
        node_error = None
        node_command = ''

        class _LocalCacheClearError(Exception):
            pass

        original_expire = self._read_cache_flag_value(
            host, flag_url, 'cache_expire_s', expire_default,
            command_outputs, node_label, 'clear-cache-api',
        )
        original_interval = self._read_cache_flag_value(
            host, flag_url, 'cache_cleanup_expire_interval_ms', cleanup_interval_default,
            command_outputs, node_label, 'clear-cache-api',
        )

        try:
            set_expire_cmd = f"curl -fsS --max-time 5 {shlex.quote(f'{flag_url}/cache_expire_s?setvalue=1')}"
            node_command = set_expire_cmd
            rc, stdout, stderr = self.execute_command(host, set_expire_cmd, timeout=10)
            command_outputs.append(f"$ {set_expire_cmd}\n{stdout}{stderr}")
            if rc != 0:
                node_error = f"Failed to set cache_expire_s on {node_label} (rc={rc})"
                raise _LocalCacheClearError

            set_interval_cmd = (
                f"curl -fsS --max-time 5 "
                f"{shlex.quote(f'{flag_url}/cache_cleanup_expire_interval_ms?setvalue=10')}"
            )
            node_command = set_interval_cmd
            rc, stdout, stderr = self.execute_command(host, set_interval_cmd, timeout=10)
            command_outputs.append(f"$ {set_interval_cmd}\n{stdout}{stderr}")
            if rc != 0:
                node_error = f"Failed to set cache cleanup interval on {node_label} (rc={rc})"
                raise _LocalCacheClearError
            logger.info(f"[clear-cache-api] Set cache_expire_s=1, cleanup_interval=10ms on {node_label}")

            elapsed = 0
            while elapsed < timeout_s:
                time.sleep(5)
                elapsed += 5
                query_cmd = f"curl -fsS --max-time 5 {shlex.quote(f'{vars_url}/*disk_cache*used_bytes*')}"
                node_command = query_cmd
                rc, raw, stderr = self.execute_command(host, query_cmd, timeout=10)
                command_outputs.append(f"$ {query_cmd}\n{raw}{stderr}")
                if rc != 0:
                    node_error = f"Failed to query local cache usage on {node_label} (rc={rc})"
                    break

                ok, total_used, parsed = self._parse_cache_used_bytes_vars(raw)
                if not ok:
                    node_error = f"Failed to parse local cache usage on {node_label}: {parsed}"
                    break

                logger.info(
                    f"[clear-cache-api] {node_label} cache used: {total_used} bytes "
                    f"(elapsed: {elapsed}s, tolerance={zero_tolerance})"
                )
                if total_used <= zero_tolerance:
                    break
            else:
                node_error = (
                    f"Cache not cleared within {timeout_s}s on {node_label}, "
                    f"remaining={total_used}, tolerance={zero_tolerance}"
                )
        except _LocalCacheClearError:
            pass
        finally:
            restore_expire_cmd = (
                f"curl -fsS --max-time 5 "
                f"{shlex.quote(f'{flag_url}/cache_expire_s?setvalue={original_expire}')}"
            )
            restore_interval_cmd = (
                f"curl -fsS --max-time 5 "
                f"{shlex.quote(f'{flag_url}/cache_cleanup_expire_interval_ms?setvalue={original_interval}')}"
            )
            restore_rc1, restore_out1, restore_err1 = self.execute_command(host, restore_expire_cmd, timeout=10)
            restore_rc2, restore_out2, restore_err2 = self.execute_command(host, restore_interval_cmd, timeout=10)
            command_outputs.append(f"$ {restore_expire_cmd}\n{restore_out1}{restore_err1}")
            command_outputs.append(f"$ {restore_interval_cmd}\n{restore_out2}{restore_err2}")
            if restore_rc1 != 0 or restore_rc2 != 0:
                restore_error = (
                    f"Failed to restore cache cleanup flags on {node_label} "
                    f"(rc={restore_rc1},{restore_rc2})"
                )
                node_error = f"{node_error}; {restore_error}" if node_error else restore_error
                node_command = restore_interval_cmd if restore_rc2 != 0 else restore_expire_cmd

        if node_error:
            logger.warning(f"[clear-cache-api] {node_error}")
            return {
                'success': False,
                'message': node_error,
                'command': node_command,
                'output': "\n".join(command_outputs),
            }

        usage_summary = f"{node_label} used_bytes={total_used} tolerance={zero_tolerance}"
        logger.info(
            f"[clear-cache-api] Restored flags on {node_label}: "
            f"cache_expire_s={original_expire}, "
            f"cache_cleanup_expire_interval_ms={original_interval}; {usage_summary}"
        )

        return {
            'success': True,
            'message': f'Cache cleared via API on {node_label}, used_bytes={total_used}',
            'command': f'curl <client>/flags/cache_expire_s?setvalue=1 -> poll -> restore',
            'output': "\n".join(command_outputs + [usage_summary]),
        }

    def _cache_endpoint(self, cache_name: str, params: Dict[str, Any] = None) -> Tuple[Optional[RemoteCacheConfig], str, str, str]:
        params = params or {}
        cache = self._get_cache_by_name(cache_name)
        if not cache:
            return None, "", "", ""
        runtime_conf = getattr(self, "_isolated_cache_contexts", {}).get(cache_name) or {}
        conf = dict(self._get_effective_remote_cache_conf(cache))
        conf.update(runtime_conf)
        ip = str(params.get("ip") or params.get("listen_ip") or conf.get("--listen_ip") or cache.host)
        port = str(params.get("port") or params.get("listen_port") or conf.get("--listen_port") or "9300")
        return cache, cache.host, ip, port

    def _cache_usage_cache_names(self, params: Dict[str, Any] = None) -> List[str]:
        params = params or {}
        raw_caches = params.get('caches')
        if raw_caches is None and params.get('cache'):
            raw_caches = params.get('cache')
        if raw_caches is not None:
            return self._as_string_list(raw_caches)
        if self.env and self.env.remote_caches:
            return [f"cache{index + 1}" for index in range(len(self.env.remote_caches))]
        return []

    @staticmethod
    def _parse_cache_used_bytes_vars(raw: str) -> Tuple[bool, int, str]:
        total = 0
        matched = []
        for line in raw.splitlines():
            if "used_bytes" not in line or ":" not in line:
                continue
            key, value = line.rsplit(":", 1)
            try:
                used = int(value.strip())
            except ValueError:
                continue
            matched.append(f"{key.strip()}: {used}")
            total += used

        if not matched:
            return False, 0, "no disk_cache used_bytes vars found"
        return True, total, "\n".join(matched)

    def _query_cache_used_bytes_strict(
        self,
        host: str,
        ip: str,
        port: str,
        timeout: int = 10,
    ) -> Tuple[bool, int, str, str]:
        vars_url = f"http://{ip}:{port}/vars/*disk_cache*used_bytes*"
        cmd = f"curl -fsS --max-time 5 {shlex.quote(vars_url)}"
        rc, stdout, stderr = self.execute_command(host, cmd, timeout=timeout)
        output = stdout + stderr
        if rc != 0:
            return False, 0, cmd, output

        ok, total, parsed = self._parse_cache_used_bytes_vars(stdout)
        if not ok:
            return False, 0, cmd, f"{output}\n{parsed}"
        return True, total, cmd, output

    @staticmethod
    def _parse_cache_used_bytes_by_disk(raw: str) -> Tuple[bool, Dict[int, int], str]:
        usage: Dict[int, int] = {}
        for line in raw.splitlines():
            if "used_bytes" not in line or ":" not in line:
                continue
            key, value = line.rsplit(":", 1)
            match = re.search(r"disk_cache[_-](\d+).*used_bytes", key)
            if not match:
                continue
            try:
                used = int(value.strip())
            except ValueError:
                continue
            index = int(match.group(1))
            usage[index] = usage.get(index, 0) + used

        if not usage:
            return False, {}, "no disk_cache_N used_bytes vars found"
        parsed = "\n".join(
            f"disk_cache_{index}_used_bytes: {usage[index]}"
            for index in sorted(usage)
        )
        return True, usage, parsed

    @staticmethod
    def _parse_cache_dir_sizes_mb(cache_dir: Any) -> List[float]:
        sizes = []
        for item in str(cache_dir or '').split(','):
            text = item.strip()
            if not text or ':' not in text:
                continue
            _, raw_size = text.rsplit(':', 1)
            try:
                sizes.append(float(str(raw_size).strip()))
            except ValueError:
                return []
        return sizes

    @staticmethod
    def _parse_numeric_list(value: Any) -> List[float]:
        if value is None or value == '':
            return []
        raw_items = value.split(',') if isinstance(value, str) else value
        if not isinstance(raw_items, (list, tuple)):
            return []
        sizes = []
        for item in raw_items:
            try:
                sizes.append(float(str(item).strip()))
            except ValueError:
                return []
        return sizes

    def _expected_cache_dir_sizes_mb(
        self,
        params: Dict[str, Any],
        verify: Dict[str, Any],
        cache_conf: Dict[str, Any],
    ) -> List[float]:
        explicit = (
            params.get('expected_sizes_mb')
            or params.get('sizes_mb')
            or (verify or {}).get('expected_sizes_mb')
        )
        sizes = self._parse_numeric_list(explicit)
        if sizes:
            return sizes
        return self._parse_cache_dir_sizes_mb(
            params.get('cache_dir')
            or params.get('--cache_dir')
            or cache_conf.get('--cache_dir')
        )

    def _evaluate_cache_disk_dir_ratio(
        self,
        usage_by_disk: Dict[int, int],
        expected_sizes_mb: List[float],
        tolerance: float,
        min_total_used_mb: float,
    ) -> Tuple[bool, str]:
        expected_count = len(expected_sizes_mb)
        indexes = sorted(usage_by_disk)
        if expected_count == 0:
            return False, "expected_sizes_mb is required or --cache_dir must include path:size entries"
        if len(indexes) != expected_count:
            return (
                False,
                f"disk cache count mismatch: actual={len(indexes)} indexes={indexes}, "
                f"expected={expected_count}",
            )
        if any(size <= 0 for size in expected_sizes_mb):
            return False, f"expected_sizes_mb must be positive: {expected_sizes_mb}"

        total_used = sum(usage_by_disk.values())
        min_total_used = float(min_total_used_mb) * 1024 * 1024
        if total_used < min_total_used:
            return (
                False,
                f"total_used={total_used / 1024 / 1024:.1f}MB < "
                f"min_total_used={float(min_total_used_mb):.1f}MB",
            )
        if any(usage_by_disk[index] <= 0 for index in indexes):
            zero_indexes = [index for index in indexes if usage_by_disk[index] <= 0]
            return False, f"cache dir used_bytes must be positive, zero indexes={zero_indexes}"

        total_size = sum(expected_sizes_mb)
        lines = []
        all_passed = True
        for position, index in enumerate(indexes):
            expected_ratio = expected_sizes_mb[position] / total_size
            actual_ratio = usage_by_disk[index] / total_used
            deviation = abs(actual_ratio - expected_ratio)
            passed = deviation <= tolerance
            all_passed = all_passed and passed
            lines.append(
                f"disk_cache_{index} size_mb={expected_sizes_mb[position]:.0f} "
                f"used={usage_by_disk[index] / 1024 / 1024:.1f}MB "
                f"ratio={actual_ratio:.3f} expected_ratio={expected_ratio:.3f} "
                f"deviation={deviation:.3f} -> {'PASS' if passed else 'FAIL'}"
            )

        summary = "\n".join(lines)
        return all_passed, summary

    @staticmethod
    def _client_bvar_port(client, params: Dict[str, Any]) -> str:
        client_conf = client.client_conf or {}
        return str(
            params.get('listen_port')
            or params.get('port')
            or client_conf.get('--vfs_dummy_server_port')
            or client_conf.get('vfs.dummy_server.port')
            or '10003'
        )

    @staticmethod
    def _cache_dir_arg_for_ratio(params: Dict[str, Any], cache_conf: Dict[str, Any]) -> str:
        return str(
            params.get('cache_dir')
            or params.get('--cache_dir')
            or cache_conf.get('--cache_dir')
            or ''
        )

    def _query_cache_dir_used_bytes_by_du(
        self,
        host: str,
        cache_dirs: List[str],
        timeout: int = 60,
    ) -> Tuple[bool, Dict[int, int], str, str]:
        usage: Dict[int, int] = {}
        commands = []
        outputs = []
        for index, cache_dir in enumerate(cache_dirs):
            cmd = f"du -sb {shlex.quote(cache_dir)}"
            commands.append(cmd)
            rc, stdout, stderr = self.execute_command(host, cmd, timeout=timeout)
            outputs.append(f"$ {cmd}\n{stdout}{stderr}")
            if rc != 0:
                return False, usage, '\n'.join(commands), '\n'.join(outputs)
            try:
                usage[index] = int(stdout.strip().split()[0])
            except (IndexError, ValueError):
                return False, usage, '\n'.join(commands), '\n'.join(outputs)

        parsed = "\n".join(
            f"cache_dir_{index}_du_bytes: {usage[index]}"
            for index in sorted(usage)
        )
        return True, usage, '\n'.join(commands), '\n'.join(outputs + [parsed])

    @allure.step("验证多个 cache_dir 按 size 比例分布")
    def _step_verify_cache_disk_dir_size_ratio(
        self,
        params: Dict[str, Any],
        verify: Dict[str, Any] = None,
    ) -> Dict[str, Any]:
        target = str(params.get('target') or params.get('source') or '').strip().lower()
        if not target:
            target = 'client' if params.get('client') else 'cache'

        if target in {'client', 'local', 'local_cache'}:
            client_name = params.get('client', 'fs1')
            client = self.get_client_by_name(client_name)
            if not client:
                return {'success': False, 'message': "Client not found in env config"}
            cache_conf = dict(client.client_conf or {})
            cache_conf.update(getattr(self, "_client_cache_contexts", {}).get(client_name) or {})
            expected_sizes_mb = self._expected_cache_dir_sizes_mb(params, verify or {}, cache_conf)
            host = client.host
            listen_ip = str(params.get('listen_ip') or params.get('ip') or host)
            listen_port = self._client_bvar_port(client, params)
            endpoint_label = f"client {client_name} {listen_ip}:{listen_port}"
        else:
            cache_name = params.get('cache', 'cache1')
            cache = self._get_cache_by_name(cache_name)
            if not cache:
                return {'success': False, 'message': f"Cache '{cache_name}' not found in env config"}

            runtime_conf = getattr(self, "_isolated_cache_contexts", {}).get(cache_name) or {}
            cache_conf = dict(self._get_effective_remote_cache_conf(cache))
            cache_conf.update(runtime_conf)
            expected_sizes_mb = self._expected_cache_dir_sizes_mb(params, verify or {}, cache_conf)
            host = cache.host
            listen_ip = str(params.get('listen_ip') or params.get('ip') or cache_conf.get('--listen_ip') or cache.host)
            listen_port = str(params.get('listen_port') or params.get('port') or cache_conf.get('--listen_port') or '9300')
            endpoint_label = f"cache {params.get('cache', 'cache1')} {listen_ip}:{listen_port}"

        if not expected_sizes_mb:
            return {
                'success': False,
                'message': "expected_sizes_mb is required or cache --cache_dir must use path:size format",
            }

        timeout_s = int(params.get('timeout', 60))
        poll_interval = max(1, int(params.get('poll_interval', 5)))
        tolerance = float(params.get('tolerance', (verify or {}).get('tolerance', 0.15)))
        min_total_used_mb = float(params.get('min_total_used_mb', (verify or {}).get('min_total_used_mb', 1)))
        cache_dir_arg = self._cache_dir_arg_for_ratio(params, cache_conf)
        cache_dirs = self._cache_dir_paths_from_arg(cache_dir_arg) if cache_dir_arg else []
        allow_client_du_fallback = (
            target in {'client', 'local', 'local_cache'}
            and len(cache_dirs) == len(expected_sizes_mb)
        )
        vars_url = f"http://{listen_ip}:{listen_port}/vars/*disk_cache*used_bytes*"
        cmd = f"curl -fsS --max-time 5 {shlex.quote(vars_url)}"
        self.last_command = cmd

        deadline = time.time() + timeout_s
        last_output = ''
        last_summary = ''
        while True:
            rc, stdout, stderr = self.execute_command(host, cmd, timeout=10)
            last_output = stdout + stderr
            parsed_ok = False
            usage_by_disk: Dict[int, int] = {}
            if rc == 0:
                parsed_ok, usage_by_disk, parsed = self._parse_cache_used_bytes_by_disk(stdout)
                if parsed_ok:
                    passed, summary = self._evaluate_cache_disk_dir_ratio(
                        usage_by_disk,
                        expected_sizes_mb,
                        tolerance,
                        min_total_used_mb,
                    )
                    last_summary = summary
                    if passed:
                        logger.info(
                            f"[cache-dir-ratio] verified on {endpoint_label} "
                            f"(tolerance={tolerance}):\n{summary}"
                        )
                        return {
                            'success': True,
                            'message': (
                                f"Cache disk dir size ratio verified on {endpoint_label} "
                                f"(tolerance={tolerance}):\n{summary}"
                            ),
                            'command': cmd,
                            'output': f"{parsed}\n{summary}",
                        }
                else:
                    last_summary = parsed
            else:
                last_summary = f"Failed to query cache disk usage (rc={rc})"

            if allow_client_du_fallback and (not parsed_ok or len(usage_by_disk) != len(expected_sizes_mb)):
                du_ok, du_usage, du_cmd, du_output = self._query_cache_dir_used_bytes_by_du(
                    host,
                    cache_dirs,
                    timeout=60,
                )
                last_output = (last_output + "\n" + du_output).strip()
                if du_ok:
                    passed, summary = self._evaluate_cache_disk_dir_ratio(
                        du_usage,
                        expected_sizes_mb,
                        tolerance,
                        min_total_used_mb,
                    )
                    last_summary = summary
                    if passed:
                        logger.info(
                            f"[cache-dir-ratio] verified by cache dir usage on {endpoint_label} "
                            f"(tolerance={tolerance}):\n{summary}"
                        )
                        return {
                            'success': True,
                            'message': (
                                f"Cache disk dir size ratio verified by cache dir usage on {endpoint_label} "
                                f"(tolerance={tolerance}):\n{summary}"
                            ),
                            'command': f"{cmd}\n{du_cmd}",
                            'output': du_output + "\n" + summary,
                        }
                else:
                    last_summary = f"{last_summary}\nFailed to query cache dir usage by du:\n{du_output}"

            if time.time() >= deadline:
                break
            logger.info(f"[cache-dir-ratio] not satisfied yet, retrying: {last_summary}")
            time.sleep(poll_interval)

        logger.warning(
            f"[cache-dir-ratio] verify failed on {endpoint_label} "
            f"(tolerance={tolerance}):\n{last_summary}"
        )
        return {
            'success': False,
            'message': (
                f"Cache disk dir size ratio verify failed on {endpoint_label} "
                f"after {timeout_s}s (tolerance={tolerance}):\n{last_summary}"
            ),
            'command': cmd,
            'output': last_output + "\n" + last_summary,
        }

    def _collect_cache_usage(
        self,
        params: Dict[str, Any] = None,
        cache_names: List[str] = None,
    ) -> Dict[str, Any]:
        params = params or {}
        if not self.env or not self.env.remote_caches:
            return {'success': False, 'message': "No remote caches configured in env"}

        names = cache_names or self._cache_usage_cache_names(params)
        if not names:
            return {'success': False, 'message': "No cache names specified for cache usage collection"}

        timeout = int(params.get('query_timeout', 10))
        usages = {}
        total_used = 0
        commands = []
        outputs = []

        for cache_name in names:
            endpoint_params = params if len(names) == 1 else {}
            cache, host, ip, port = self._cache_endpoint(cache_name, endpoint_params)
            if not cache:
                return {'success': False, 'message': f"Cache '{cache_name}' not found"}

            ok, used_bytes, cmd, output = self._query_cache_used_bytes_strict(host, ip, port, timeout=timeout)
            commands.append(cmd)
            outputs.append(f"$ {cmd}\n{output}")
            if not ok:
                return {
                    'success': False,
                    'message': f"Failed to query used_bytes for {cache_name} ({ip}:{port})",
                    'command': cmd,
                    'output': "\n".join(outputs),
                }

            usages[cache_name] = {
                'used_bytes': used_bytes,
                'host': host,
                'ip': ip,
                'port': port,
            }
            total_used += used_bytes

        snapshot = {
            'captured_at': datetime.now().isoformat(timespec='seconds'),
            'total': total_used,
            'caches': usages,
        }
        summary = self._format_cache_usage_snapshot(snapshot)
        return {
            'success': True,
            'message': summary,
            'snapshot': snapshot,
            'command': " && ".join(commands),
            'output': "\n".join(outputs + [summary]),
        }

    @staticmethod
    def _format_cache_usage_snapshot(snapshot: Dict[str, Any]) -> str:
        caches = snapshot.get('caches') or {}
        parts = [
            f"{name}={info.get('used_bytes', 0)}"
            for name, info in sorted(caches.items())
        ]
        return f"total={snapshot.get('total', 0)}; " + ", ".join(parts)

    @staticmethod
    def _parse_bytes_threshold(value: Any) -> int:
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, (int, float)):
            return int(value)

        text = str(value).strip()
        if not text:
            return 0
        match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)\s*([KMG]?B?|[kmg]?b?)?", text)
        if not match:
            return int(float(text))
        number = float(match.group(1))
        unit = (match.group(2) or '').lower()
        if unit in ('g', 'gb'):
            number *= 1024 ** 3
        elif unit in ('m', 'mb'):
            number *= 1024 ** 2
        elif unit in ('k', 'kb'):
            number *= 1024
        return int(number)

    @staticmethod
    def _compare_usage_value(actual: int, op: str, expected: int) -> bool:
        if op == 'gt':
            return actual > expected
        if op == 'ge':
            return actual >= expected
        if op == 'lt':
            return actual < expected
        if op == 'le':
            return actual <= expected
        if op == 'eq':
            return actual == expected
        return False

    @staticmethod
    def _cache_usage_subject_value(snapshot: Dict[str, Any], subjects: List[str]) -> Optional[int]:
        if subjects == ['total']:
            return int(snapshot.get('total', 0))

        caches = snapshot.get('caches') or {}
        total = 0
        for subject in subjects:
            info = caches.get(subject)
            if info is None:
                return None
            total += int(info.get('used_bytes', 0))
        return total

    def _evaluate_cache_usage_delta(
        self,
        before_snapshot: Optional[Dict[str, Any]],
        after_snapshot: Dict[str, Any],
        verify: Dict[str, Any],
    ) -> Tuple[bool, str]:
        lines = []
        all_passed = True

        for key, expected_raw in (verify or {}).items():
            parts = str(key).split('_')
            if len(parts) < 3:
                lines.append(f"{key}: invalid verify key -> FAIL")
                all_passed = False
                continue

            op = parts[-1]
            metric = parts[-2]
            subjects = parts[:-2]
            expected = self._parse_bytes_threshold(expected_raw)

            after_value = self._cache_usage_subject_value(after_snapshot, subjects)
            if after_value is None:
                lines.append(f"{key}: missing subject {'_'.join(subjects)} -> FAIL")
                all_passed = False
                continue

            if metric == 'current':
                actual = after_value
            elif metric == 'delta':
                if before_snapshot is None:
                    lines.append(f"{key}: before snapshot is required for delta checks -> FAIL")
                    all_passed = False
                    continue
                before_value = self._cache_usage_subject_value(before_snapshot, subjects)
                if before_value is None:
                    lines.append(f"{key}: missing subject {'_'.join(subjects)} in before snapshot -> FAIL")
                    all_passed = False
                    continue
                actual = after_value - before_value
            else:
                lines.append(f"{key}: invalid metric {metric} -> FAIL")
                all_passed = False
                continue

            passed = self._compare_usage_value(actual, op, expected)
            status = "PASS" if passed else "FAIL"
            lines.append(f"{key}: actual={actual}, expect={op} {expected} -> {status}")
            all_passed = all_passed and passed

        if not lines:
            lines.append(self._format_cache_usage_snapshot(after_snapshot))
        return all_passed, "\n".join(lines)

    @allure.step("记录远程缓存节点 used_bytes 快照")
    def _step_capture_cache_usage(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        snapshot_name = str(params.get('snapshot') or params.get('name') or 'default')
        result = self._collect_cache_usage(params)
        if not result.get('success', True):
            return result

        self.cache_usage_snapshots[snapshot_name] = result['snapshot']
        return {
            'success': True,
            'message': f"Captured cache usage snapshot '{snapshot_name}': {result['message']}",
            'command': result.get('command', ''),
            'output': result.get('output', ''),
        }

    @allure.step("验证远程缓存节点 used_bytes 增量")
    def _step_verify_cache_usage_delta(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        verify_dict = verify or {}
        before_name = params.get('before')
        after_name = params.get('after', 'now')
        timeout_s = int(params.get('timeout', 30))
        poll_interval = max(1, int(params.get('poll_interval', 5)))

        before_snapshot = None
        if before_name:
            before_snapshot = self.cache_usage_snapshots.get(str(before_name))
            if before_snapshot is None:
                return {'success': False, 'message': f"Cache usage snapshot not found: {before_name}"}

        cache_names = self._cache_usage_cache_names(params)
        if before_snapshot and not params.get('caches') and not params.get('cache'):
            cache_names = list((before_snapshot.get('caches') or {}).keys())

        if after_name != 'now':
            after_snapshot = self.cache_usage_snapshots.get(str(after_name))
            if after_snapshot is None:
                return {'success': False, 'message': f"Cache usage snapshot not found: {after_name}"}
            all_passed, summary = self._evaluate_cache_usage_delta(before_snapshot, after_snapshot, verify_dict)
            return {
                'success': all_passed,
                'message': "Cache usage delta verified" if all_passed else f"Cache usage delta verify failed:\n{summary}",
                'output': summary,
            }

        deadline = time.time() + max(1, timeout_s)
        last_result = {}
        last_summary = ''
        while True:
            collect_params = dict(params)
            last_result = self._collect_cache_usage(collect_params, cache_names=cache_names)
            if not last_result.get('success', True):
                return last_result

            after_snapshot = last_result['snapshot']
            all_passed, last_summary = self._evaluate_cache_usage_delta(before_snapshot, after_snapshot, verify_dict)
            if all_passed:
                snapshot_name = params.get('snapshot')
                if snapshot_name:
                    self.cache_usage_snapshots[str(snapshot_name)] = after_snapshot
                return {
                    'success': True,
                    'message': f"Cache usage delta verified:\n{last_summary}",
                    'command': last_result.get('command', ''),
                    'output': last_result.get('output', '') + "\n" + last_summary,
                }

            if time.time() >= deadline:
                break
            logger.info(f"[cache-usage-delta] not satisfied yet, retrying: {last_summary}")
            time.sleep(poll_interval)

        return {
            'success': False,
            'message': f"Cache usage delta verify failed after {timeout_s}s:\n{last_summary}",
            'command': last_result.get('command', ''),
            'output': last_result.get('output', '') + "\n" + last_summary,
        }

    @allure.step("通过API清理远程缓存节点缓存")
    def _step_clear_remote_cache_via_api(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """通过远程缓存节点 HTTP API 清理缓存数据

        原理与 clear_local_cache_via_api 相同，但请求目标是各缓存节点的 listen_ip:listen_port。

        参数:
            timeout:         最大等待秒数，默认 120
            expire_default:  原值读取失败时使用的 cache_expire_s 兜底值，默认 259200
            cleanup_interval_default: 原值读取失败时使用的 cleanup interval 兜底值，默认 1000
        """
        if not self.env or not self.env.remote_caches:
            return {'success': False, 'message': "No remote caches configured in env"}

        timeout_s = int(params.get('timeout', 120))
        expire_default = params.get('expire_default', 259200)
        cleanup_interval_default = params.get('cleanup_interval_default', 1000)
        zero_tolerance = self._parse_bytes_threshold(params.get(
            'zero_tolerance_bytes',
            DEFAULT_CACHE_USAGE_ZERO_TOLERANCE_BYTES,
        ))
        cleared_usage = []

        class _CacheClearNodeError(Exception):
            pass

        for cache_config in self.env.remote_caches:
            host = cache_config.host
            conf = self._get_effective_remote_cache_conf(cache_config)
            listen_ip = str(conf.get('--listen_ip') or host)
            listen_port = str(conf.get('--listen_port') or '9300')
            flag_url = f"http://{listen_ip}:{listen_port}/flags"
            vars_url = f"http://{listen_ip}:{listen_port}/vars"
            node_label = f"{listen_ip}:{listen_port}"
            command_outputs = []
            total_used = -1
            node_error = None
            node_command = ''

            original_expire = self._read_cache_flag_value(
                host, flag_url, 'cache_expire_s', expire_default,
                command_outputs, node_label, 'clear-remote-api',
            )
            original_interval = self._read_cache_flag_value(
                host, flag_url, 'cache_cleanup_expire_interval_ms', cleanup_interval_default,
                command_outputs, node_label, 'clear-remote-api',
            )

            try:
                set_expire_cmd = f"curl -fsS --max-time 5 {shlex.quote(f'{flag_url}/cache_expire_s?setvalue=1')}"
                node_command = set_expire_cmd
                rc, stdout, stderr = self.execute_command(host, set_expire_cmd, timeout=10)
                command_outputs.append(f"$ {set_expire_cmd}\n{stdout}{stderr}")
                if rc != 0:
                    node_error = f"Failed to set cache_expire_s on {node_label} (rc={rc})"
                    raise _CacheClearNodeError

                set_interval_cmd = (
                    f"curl -fsS --max-time 5 "
                    f"{shlex.quote(f'{flag_url}/cache_cleanup_expire_interval_ms?setvalue=10')}"
                )
                node_command = set_interval_cmd
                rc, stdout, stderr = self.execute_command(host, set_interval_cmd, timeout=10)
                command_outputs.append(f"$ {set_interval_cmd}\n{stdout}{stderr}")
                if rc != 0:
                    node_error = f"Failed to set cache cleanup interval on {node_label} (rc={rc})"
                    raise _CacheClearNodeError
                logger.info(f"[clear-remote-api] Set cache_expire_s=1, cleanup_interval=10ms on {node_label}")

                elapsed = 0
                while elapsed < timeout_s:
                    time.sleep(5)
                    elapsed += 5
                    query_cmd = f"curl -fsS --max-time 5 {shlex.quote(f'{vars_url}/*disk_cache*used_bytes*')}"
                    node_command = query_cmd
                    rc, raw, stderr = self.execute_command(host, query_cmd, timeout=10)
                    command_outputs.append(f"$ {query_cmd}\n{raw}{stderr}")
                    if rc != 0:
                        node_error = f"Failed to query cache usage on {node_label} (rc={rc})"
                        break

                    ok, total_used, parsed = self._parse_cache_used_bytes_vars(raw)
                    if not ok:
                        node_error = f"Failed to parse cache usage on {node_label}: {parsed}"
                        break

                    logger.info(
                        f"[clear-remote-api] {node_label} cache used: {total_used} bytes "
                        f"(elapsed: {elapsed}s, tolerance={zero_tolerance})"
                    )
                    if total_used <= zero_tolerance:
                        break
                else:
                    node_error = (
                        f"Cache not cleared within {timeout_s}s on {node_label}, "
                        f"remaining={total_used}, tolerance={zero_tolerance}"
                    )
            except _CacheClearNodeError:
                pass
            finally:
                restore_expire_cmd = (
                    f"curl -fsS --max-time 5 "
                    f"{shlex.quote(f'{flag_url}/cache_expire_s?setvalue={original_expire}')}"
                )
                restore_interval_cmd = (
                    f"curl -fsS --max-time 5 "
                    f"{shlex.quote(f'{flag_url}/cache_cleanup_expire_interval_ms?setvalue={original_interval}')}"
                )
                restore_rc1, restore_out1, restore_err1 = self.execute_command(host, restore_expire_cmd, timeout=10)
                restore_rc2, restore_out2, restore_err2 = self.execute_command(host, restore_interval_cmd, timeout=10)
                command_outputs.append(f"$ {restore_expire_cmd}\n{restore_out1}{restore_err1}")
                command_outputs.append(f"$ {restore_interval_cmd}\n{restore_out2}{restore_err2}")
                if restore_rc1 != 0 or restore_rc2 != 0:
                    restore_error = (
                        f"Failed to restore cache cleanup flags on {node_label} "
                        f"(rc={restore_rc1},{restore_rc2})"
                    )
                    node_error = f"{node_error}; {restore_error}" if node_error else restore_error
                    node_command = restore_interval_cmd if restore_rc2 != 0 else restore_expire_cmd

            if node_error:
                logger.warning(f"[clear-remote-api] {node_error}")
                return {
                    'success': False,
                    'message': node_error,
                    'command': node_command,
                    'output': "\n".join(command_outputs),
                }

            usage_summary = f"{node_label} used_bytes={total_used} tolerance={zero_tolerance}"
            cleared_usage.append(usage_summary)
            logger.info(
                f"[clear-remote-api] Restored flags on {node_label}: "
                f"cache_expire_s={original_expire}, "
                f"cache_cleanup_expire_interval_ms={original_interval}; {usage_summary}"
            )

        return {
            'success': True,
            'message': f"Remote cache cleared via API: {', '.join(cleared_usage)}",
            'command': f'curl <listen_ip:port>/flags/cache_expire_s?setvalue=1 → poll → restore',
            'output': '\n'.join(cleared_usage),
        }

    # ── 远程缓存节点生命周期 ──────────────────────────────────────────────────

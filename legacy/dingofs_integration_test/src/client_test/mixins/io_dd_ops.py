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


class DdIoOpsMixin:
    STATS_COLUMNS = [
        'usage_cpu', 'usage_mem', 'usage_rbuf', 'usage_wbuf',
        'fuse_ops', 'fuse_lat', 'fuse_read', 'fuse_write',
        'blockcache_load', 'blockcache_stage', 'blockcache_cache',
        'object_get', 'object_get_ops', 'object_get_lat',
        'object_put', 'object_put_ops', 'object_put_lat',
        'remotecache_load', 'remotecache_stage', 'remotecache_cache', 'remotecache_hit',
    ]

    @allure.step("dd写入数据到挂载点")
    def _step_dd_write(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """使用 dd 向挂载点写入数据

        参数:
            client:   客户端名称，如 fs1
            filename: 写入文件名（相对于客户端数据目录，如 /mount/client1），默认 test_write.dat
            bs:       块大小，默认 1M
            count:    块数量，默认 100
        """
        client_name = params.get('client', 'fs1')
        client = self.get_client_by_name(client_name)
        if not client:
            return {'success': False, 'message': "Client not found in env config"}

        host = client.host
        filename = params.get('filename', 'test_write.dat')
        bs = params.get('bs', '1M')
        count = params.get('count', 100)

        file_path = self._build_client_file_path(client, client_name, filename)
        rc_mkdir, mkdir_stdout, mkdir_stderr = self._ensure_remote_parent_dir(host, file_path)
        if rc_mkdir != 0:
            return {
                'success': False,
                'message': f"Failed to create data directory for {file_path}: {mkdir_stderr}",
                'command': f"mkdir -p {os.path.dirname(file_path)}",
                'output': mkdir_stdout + mkdir_stderr,
            }

        cmd = f"dd if=/dev/zero of={file_path} bs={bs} count={count} conv=fsync 2>&1"
        self.last_command = cmd
        logger.info(f"dd write on {host}: {cmd}")

        rc, stdout, stderr = self.execute_command(host, cmd, timeout=600)
        output = stdout + stderr
        log_command(logger, cmd, f"rc={rc}, output={output.strip()}")

        if rc != 0:
            return {
                'success': False,
                'message': f"dd write failed (rc={rc}): {stderr}",
                'command': cmd,
                'output': output,
            }

        # 检查输出中包含传输信息（dd 正常完成标志）
        if 'bytes' not in output and 'copied' not in output:
            logger.warning(f"dd output does not contain expected transfer info: {output}")

        return {'success': True, 'message': 'dd write successful', 'command': cmd, 'output': output}

    @allure.step("dd从挂载点读取数据")
    def _step_dd_read(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """使用 dd 从挂载点读取数据并验证可读

        参数:
            client:   客户端名称，如 fs1
            filename: 读取文件名（相对于客户端数据目录，如 /mount/client1），默认 test_write.dat
            bs:       块大小，默认 1M
        """
        client_name = params.get('client', 'fs1')
        client = self.get_client_by_name(client_name)
        if not client:
            return {'success': False, 'message': "Client not found in env config"}

        host = client.host
        filename = params.get('filename', 'test_write.dat')
        bs = params.get('bs', '1M')

        file_path = self._build_client_file_path(client, client_name, filename)
        dd_timeout = params.get('timeout', 300)
        cmd = f"timeout {dd_timeout} dd if={file_path} of=/dev/null bs={bs} 2>&1"
        self.last_command = cmd
        logger.info(f"dd read on {host}: {cmd}")

        rc, stdout, stderr = self.execute_command(host, cmd, timeout=dd_timeout + 30)
        output = stdout + stderr
        log_command(logger, cmd, f"rc={rc}, output={output.strip()}")

        if rc != 0:
            return {
                'success': False,
                'message': f"dd read failed (rc={rc}): {stderr}",
                'command': cmd,
                'output': output,
            }

        if 'bytes' not in output and 'copied' not in output:
            logger.warning(f"dd output does not contain expected transfer info: {output}")

        return {'success': True, 'message': 'dd read successful', 'command': cmd, 'output': output}

    # ── dd + stats 验证步骤 ────────────────────────────────────────────────────

    # stats 输出列名映射（与 dingo fs stats --schema ufbor -v 的列顺序对应）
    @staticmethod
    def _parse_size_value(val: str) -> float:
        """解析 stats 中的大小值（如 '50M', '1024K', '0', '100.0%'）为数值"""
        val = val.strip()
        if val.endswith('%'):
            return float(val[:-1])
        if val.endswith('G'):
            return float(val[:-1]) * 1024 * 1024 * 1024
        if val.endswith('M'):
            return float(val[:-1]) * 1024 * 1024
        if val.endswith('K'):
            return float(val[:-1]) * 1024
        try:
            return float(val)
        except ValueError:
            return 0

    @staticmethod
    def _format_size(val: float) -> str:
        """将字节数格式化为可读字符串"""
        if val == 0:
            return '0'
        if val >= 1024 * 1024:
            return f"{val / (1024 * 1024):.0f}M"
        if val >= 1024:
            return f"{val / 1024:.0f}K"
        return str(int(val))

    @staticmethod
    def _parse_byte_size(value: Any) -> float:
        """Parse dd-style byte sizes such as 4k, 1M, and 2G."""
        text = str(value).strip()
        match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)([A-Za-z]*)", text)
        if not match:
            return 0
        number = float(match.group(1))
        unit = match.group(2).lower()
        multipliers = {
            "": 1,
            "b": 1,
            "k": 1024,
            "kb": 1024,
            "ki": 1024,
            "kib": 1024,
            "m": 1024 ** 2,
            "mb": 1024 ** 2,
            "mi": 1024 ** 2,
            "mib": 1024 ** 2,
            "g": 1024 ** 3,
            "gb": 1024 ** 3,
            "gi": 1024 ** 3,
            "gib": 1024 ** 3,
        }
        return number * multipliers.get(unit, 0)

    @staticmethod
    def _parse_dd_transfer_metrics(output: str, bs: Any) -> Dict[str, float]:
        """Parse dd transfer output into average bandwidth and operation rate."""
        match = re.search(
            r"(?P<bytes>\d+)\s+bytes.*?copied,\s*"
            r"(?P<seconds>[0-9]+(?:\.[0-9]+)?)\s*s",
            output,
            re.S,
        )
        if not match:
            return {}

        bytes_copied = float(match.group("bytes"))
        seconds = float(match.group("seconds"))
        if seconds <= 0:
            return {}

        block_size = DdIoOpsMixin._parse_byte_size(bs)
        iops = bytes_copied / block_size / seconds if block_size > 0 else 0.0
        return {
            "bytes": bytes_copied,
            "seconds": seconds,
            "bw_mb": bytes_copied / seconds / (1024 * 1024),
            "iops": iops,
        }

    @staticmethod
    def _parse_stats_peak(stats_output: str) -> Dict[str, str]:
        """从 stats 输出中汇总所有 I/O 活跃行的指标值

        遍历所有数据行，找到 fuse_read 或 fuse_write 不为 0 的行。
        对吞吐量类指标求和，对比率类指标（如 hit）取最后有效值。
        """
        columns = DdIoOpsMixin.STATS_COLUMNS
        # 比率类字段：取最后值而非求和
        rate_fields = {'remotecache_hit', 'usage_cpu', 'usage_mem'}
        # 非数值字段：取最后值
        skip_sum = rate_fields | {'usage_cpu', 'usage_mem'}

        totals = {}
        last_rate = {}
        found_active = False

        for line in stats_output.strip().splitlines():
            line = line.strip()
            if not line or line.startswith('-') or 'cpu' in line:
                continue
            values = line.replace('|', ' ').split()
            if len(values) < len(columns):
                continue
            row = dict(zip(columns, values))
            if row.get('fuse_read', '0') == '0' and row.get('fuse_write', '0') == '0':
                continue

            found_active = True
            for col in columns:
                val_str = row.get(col, '0')
                if col in rate_fields:
                    last_rate[col] = val_str
                elif col not in skip_sum:
                    totals[col] = totals.get(col, 0) + DdIoOpsMixin._parse_size_value(val_str)

        if not found_active:
            return {}

        # 组装结果：吞吐量字段格式化，比率字段保留原值
        result = {}
        for col in columns:
            if col in rate_fields:
                result[col] = last_rate.get(col, '0')
            elif col in skip_sum:
                result[col] = last_rate.get(col, '0')
            else:
                result[col] = DdIoOpsMixin._format_size(totals.get(col, 0))
        return result

    @staticmethod
    def _check_expect(actual: str, expect: str) -> bool:
        """检查实际值是否满足期望条件

        expect 格式:
            ">0"     — 实际值 > 0（非零）
            "=0"     — 实际值 == 0
            "<=4M"   — 实际字节数 <= 4M，支持 K/M/G 和百分比值
            "100.0%" — 精确匹配字符串
        """
        actual = actual.strip()
        expect = expect.strip()
        if expect == ">0":
            return actual != '0' and actual != '0.0%'
        if expect == "=0":
            return actual == '0' or actual == '0.0%'
        match = re.fullmatch(
            r"(<=|>=|<|>|==|=)\s*([0-9]+(?:\.[0-9]+)?(?:[KkMmGg%])?)",
            expect,
        )
        if match:
            op, expected_raw = match.groups()
            actual_value = DdIoOpsMixin._parse_size_value(actual)
            expected_value = DdIoOpsMixin._parse_size_value(expected_raw.upper())
            if op in ("=", "=="):
                return actual_value == expected_value
            if op == "<=":
                return actual_value <= expected_value
            if op == ">=":
                return actual_value >= expected_value
            if op == "<":
                return actual_value < expected_value
            if op == ">":
                return actual_value > expected_value
        # 精确匹配
        return actual == expect

    def _should_collect_dd_stats(self, params: Dict[str, Any], verify: Dict[str, Any]) -> bool:
        """Return whether dd_with_verify should collect dingo fs stats."""
        if verify:
            return True
        if 'stats_count' in params:
            return True
        if self._as_bool(params.get('print_stats'), default=False):
            return True
        if self._as_bool(params.get('force_stats'), default=False):
            return True
        return False

    def _do_dd_checksum_fast(self, params: Dict[str, Any], is_write: bool) -> Dict[str, Any]:
        """Fast path for checksum-only dd verification without dingo fs stats."""
        client_name = params.get('client', 'fs1')
        client = self.get_client_by_name(client_name)
        if not client:
            return {'success': False, 'message': "Client not found in env config"}

        host = client.host
        filename = params.get('filename', 'test_write.dat')
        bs = params.get('bs', '1M')
        count = params.get('count', 100)
        file_path = self._build_client_file_path(client, client_name, filename)
        checksum_key = self._checksum_key(params)
        checksum_source_path = ''
        write_checksum_sha256 = ''
        bs_arg = shlex.quote(str(bs))
        count_arg = shlex.quote(str(count))
        file_path_arg = shlex.quote(file_path)

        def cleanup_checksum_source():
            if checksum_source_path:
                self.execute_command(
                    host,
                    f"rm -f {shlex.quote(checksum_source_path)} 2>/dev/null",
                    timeout=30,
                )

        if is_write:
            requested_source = params.get('data_source') or '/dev/urandom'
            checksum_source_path = f"/tmp/dingofs_dd_checksum_{uuid.uuid4().hex}.dat"
            create_source_cmd = (
                f"dd if={shlex.quote(str(requested_source))} "
                f"of={shlex.quote(checksum_source_path)} "
                f"bs={bs_arg} count={count_arg} 2>&1"
            )
            rc_source, source_stdout, source_stderr = self.execute_command(
                host, create_source_cmd, timeout=600
            )
            source_output = source_stdout + source_stderr
            if rc_source != 0:
                cleanup_checksum_source()
                return {
                    'success': False,
                    'message': (
                        f"Failed to prepare checksum source {checksum_source_path} "
                        f"(rc={rc_source}): {source_stderr}"
                    ),
                    'command': create_source_cmd,
                    'output': source_output,
                }

            ok, write_checksum_sha256, checksum_cmd, checksum_output = self._calculate_remote_sha256(
                host, checksum_source_path
            )
            if not ok:
                cleanup_checksum_source()
                return {
                    'success': False,
                    'message': f"Failed to calculate sha256 for checksum source {checksum_source_path}",
                    'command': checksum_cmd,
                    'output': checksum_output,
                }

            rc_mkdir, mkdir_stdout, mkdir_stderr = self._ensure_remote_parent_dir(host, file_path)
            if rc_mkdir != 0:
                cleanup_checksum_source()
                return {
                    'success': False,
                    'message': f"Failed to create data directory for {file_path}: {mkdir_stderr}",
                    'command': f"mkdir -p {os.path.dirname(file_path)}",
                    'output': mkdir_stdout + mkdir_stderr,
                }

            direct_flag = "oflag=direct " if self._as_bool(params.get('direct'), default=False) else ""
            dd_cmd = (
                f"LC_ALL=C dd if={shlex.quote(checksum_source_path)} of={file_path_arg} "
                f"bs={bs_arg} count={count_arg} {direct_flag}conv=fdatasync 2>&1"
            )
        else:
            direct_flag = "iflag=direct " if self._as_bool(params.get('direct'), default=False) else ""
            dd_cmd = f"LC_ALL=C dd if={file_path_arg} of=/dev/null bs={bs_arg} {direct_flag}2>&1"

        self.last_command = dd_cmd
        logger.info(f"{'dd write' if is_write else 'dd read'} checksum fast path on {host}: {dd_cmd}")
        try:
            rc, stdout, stderr = self.execute_command(host, dd_cmd, timeout=600)
            dd_output = stdout + stderr
        finally:
            cleanup_checksum_source()

        if rc != 0:
            action = 'write' if is_write else 'read'
            return {
                'success': False,
                'message': f"dd {action} failed (rc={rc}): {stderr}",
                'command': dd_cmd,
                'output': dd_output,
            }

        dd_metrics = self._parse_dd_transfer_metrics(dd_output, bs)
        if dd_metrics:
            logger.info(
                "[dd-result] bw=%.1fMB/s, iops=%.1f, elapsed=%.2fs, bytes=%d",
                dd_metrics["bw_mb"],
                dd_metrics["iops"],
                dd_metrics["seconds"],
                int(dd_metrics["bytes"]),
            )

        checksum_summary = ''
        if is_write:
            if not write_checksum_sha256:
                return {
                    'success': False,
                    'message': f"No checksum source sha256 recorded for {checksum_key}",
                    'command': dd_cmd,
                    'output': dd_output,
                }
            self.file_checksums[checksum_key] = write_checksum_sha256
            checksum_summary = (
                f"\n\nChecksum:\n"
                f"  key: {checksum_key}\n"
                f"  sha256: {write_checksum_sha256}"
            )
            logger.info(f"[checksum] recorded {checksum_key}: {write_checksum_sha256}")
            self.execute_command(host, "sync", timeout=60)
        else:
            ok, actual_sha256, checksum_cmd, checksum_output = self._calculate_remote_sha256(host, file_path)
            if not ok:
                return {
                    'success': False,
                    'message': f"Failed to calculate sha256 for {file_path}",
                    'command': checksum_cmd,
                    'output': checksum_output,
                }
            expected_sha256 = params.get('expected_sha256') or self.file_checksums.get(checksum_key)
            if not expected_sha256:
                return {
                    'success': False,
                    'message': f"No expected sha256 found for checksum key: {checksum_key}",
                    'command': checksum_cmd,
                    'output': checksum_output,
                }

            passed = actual_sha256 == expected_sha256
            status = "PASS" if passed else "FAIL"
            checksum_summary = (
                f"\n\nChecksum verify:\n"
                f"  key: {checksum_key}\n"
                f"  sha256: actual={actual_sha256}, expected={expected_sha256} → {status}"
            )
            logger.info(
                f"[checksum] {checksum_key}: actual={actual_sha256}, "
                f"expected={expected_sha256} → {status}"
            )
            if not passed:
                return {
                    'success': False,
                    'message': f"Checksum verification failed for {checksum_key}",
                    'command': checksum_cmd,
                    'output': checksum_output + checksum_summary,
                }

        action = 'write' if is_write else 'read'
        return {
            'success': True,
            'message': f'dd {action} checksum verify passed',
            'command': dd_cmd,
            'output': dd_output + '\n\nDD/checksum fast path' + checksum_summary,
        }

    def _do_dd_with_stats(self, params: Dict[str, Any], verify: Dict[str, Any],
                          is_write: bool) -> Dict[str, Any]:
        """执行 dd 读/写并同步采集 stats，最后按 verify 规则校验数据流路径"""
        verify_dict = verify or {}
        if self._checksum_enabled(params.get('checksum')) and not self._should_collect_dd_stats(params, verify_dict):
            return self._do_dd_checksum_fast(params, is_write)

        client_name = params.get('client', 'fs1')
        client = self.get_client_by_name(client_name)
        if not client:
            return {'success': False, 'message': "Client not found in env config"}

        host = client.host
        mount_path = self._get_client_mount_path(client)
        dingo_tool = self._get_dingo_tool(client)
        filename = params.get('filename', 'test_write.dat')
        bs = params.get('bs', '1M')
        count = params.get('count', 100)
        stats_count = params.get('stats_count', 30)
        file_path = self._build_client_file_path(client, client_name, filename)
        checksum = params.get('checksum')
        checksum_enabled = self._checksum_enabled(checksum)
        checksum_key = self._checksum_key(params)
        checksum_source_path = ''
        write_checksum_sha256 = ''
        bs_arg = shlex.quote(str(bs))
        count_arg = shlex.quote(str(count))
        file_path_arg = shlex.quote(file_path)

        def cleanup_checksum_source():
            if checksum_source_path:
                self.execute_command(
                    host,
                    f"rm -f {shlex.quote(checksum_source_path)} 2>/dev/null",
                    timeout=30,
                )

        if is_write and checksum_enabled:
            requested_source = params.get('data_source') or '/dev/urandom'
            checksum_source_path = f"/tmp/dingofs_dd_checksum_{uuid.uuid4().hex}.dat"
            create_source_cmd = (
                f"dd if={shlex.quote(str(requested_source))} "
                f"of={shlex.quote(checksum_source_path)} "
                f"bs={bs_arg} count={count_arg} 2>&1"
            )
            rc_source, source_stdout, source_stderr = self.execute_command(
                host, create_source_cmd, timeout=600
            )
            source_output = source_stdout + source_stderr
            if rc_source != 0:
                cleanup_checksum_source()
                return {
                    'success': False,
                    'message': (
                        f"Failed to prepare checksum source {checksum_source_path} "
                        f"(rc={rc_source}): {source_stderr}"
                    ),
                    'command': create_source_cmd,
                    'output': source_output,
                }

            ok, write_checksum_sha256, checksum_cmd, checksum_output = self._calculate_remote_sha256(
                host, checksum_source_path
            )
            if not ok:
                cleanup_checksum_source()
                return {
                    'success': False,
                    'message': f"Failed to calculate sha256 for checksum source {checksum_source_path}",
                    'command': checksum_cmd,
                    'output': checksum_output,
                }

        # 1. kill 残留 stats 进程
        self.execute_command(host, "pkill -f 'dingo fs stats' 2>/dev/null || true")

        # 2. 等待后台 I/O 静默（mount 后客户端可能在后台加载远程缓存数据，产生噪声）
        settle_cmd = f"{dingo_tool} fs stats {mount_path} -c 2 -i 1s --schema ufbor -v 2>/dev/null"
        for settle_attempt in range(5):
            _, settle_out, _ = self.execute_command(host, settle_cmd, timeout=10)
            settle_peak = self._parse_stats_peak(settle_out)
            if not settle_peak:
                logger.info("[stats] Background I/O settled")
                break
            logger.info(
                f"[stats-settling] Active I/O detected (attempt {settle_attempt + 1}/5): "
                f"fuse_read={settle_peak.get('fuse_read', '0')}, "
                f"fuse_write={settle_peak.get('fuse_write', '0')}"
            )
            time.sleep(3)
        else:
            logger.warning("[stats-settling] Background I/O still active after 5 attempts, proceeding anyway")

        # 3. 启动新的 stats 采集
        import random
        stats_file = f'/tmp/dingofs_stats_verify_{random.randint(10000,99999)}.log'
        stats_cmd = f"{dingo_tool} fs stats {mount_path} -c {stats_count} -i 1s --schema ufbor -v"
        bg_cmd = f"nohup {stats_cmd} > {stats_file} 2>&1 &"
        self.execute_command(host, bg_cmd)
        time.sleep(3)

        # 4. 执行 dd（写入使用 conv=fdatasync 确保数据经过 FUSE 层刷盘，延长写入时间以便 stats 采样）
        #    读取支持 direct=true 参数，使用 iflag=direct 绕过内核页缓存直接走 FUSE 层
        if is_write:
            rc_mkdir, mkdir_stdout, mkdir_stderr = self._ensure_remote_parent_dir(host, file_path)
            if rc_mkdir != 0:
                cleanup_checksum_source()
                return {
                    'success': False,
                    'message': f"Failed to create data directory for {file_path}: {mkdir_stderr}",
                    'command': f"mkdir -p {os.path.dirname(file_path)}",
                    'output': mkdir_stdout + mkdir_stderr,
                }
            data_source = checksum_source_path or params.get('data_source') or '/dev/zero'
            direct_flag = "oflag=direct " if self._as_bool(params.get('direct'), default=False) else ""
            dd_cmd = (
                f"LC_ALL=C dd if={shlex.quote(str(data_source))} of={file_path_arg} "
                f"bs={bs_arg} count={count_arg} {direct_flag}conv=fdatasync 2>&1"
            )
        else:
            direct_flag = "iflag=direct " if self._as_bool(params.get('direct'), default=False) else ""
            dd_cmd = f"LC_ALL=C dd if={file_path_arg} of=/dev/null bs={bs_arg} {direct_flag}2>&1"

        self.last_command = dd_cmd
        logger.info(f"{'dd write' if is_write else 'dd read'} on {host}: {dd_cmd}")
        try:
            rc, stdout, stderr = self.execute_command(host, dd_cmd, timeout=600)
            dd_output = stdout + stderr
        finally:
            cleanup_checksum_source()

        if rc != 0:
            action = 'write' if is_write else 'read'
            return {
                'success': False,
                'message': f"dd {action} failed (rc={rc}): {stderr}",
                'command': dd_cmd,
                'output': dd_output,
            }

        dd_metrics = self._parse_dd_transfer_metrics(dd_output, bs)
        if dd_metrics:
            logger.info(
                "[dd-result] bw=%.1fMB/s, iops=%.1f, elapsed=%.2fs, bytes=%d",
                dd_metrics["bw_mb"],
                dd_metrics["iops"],
                dd_metrics["seconds"],
                int(dd_metrics["bytes"]),
            )

        # 5. 写入后执行 sync，确保数据完全刷入存储层
        if is_write:
            self.execute_command(host, "sync", timeout=60)

        # 6. 等待 stats 采集到 I/O 数据（需覆盖完整采样周期 + 异步操作如 fill_group_cache）
        time.sleep(8)

        # 7. 读取 stats 输出并清理临时文件
        _, stats_raw, _ = self.execute_command(host, f"cat {stats_file} 2>/dev/null")
        self.execute_command(host, f"rm -f {stats_file} 2>/dev/null")
        peak = self._parse_stats_peak(stats_raw)

        if self._as_bool(params.get('print_stats'), default=False):
            logger.info("[stats-raw]\n%s", stats_raw.rstrip())

        logger.info(f"Stats peak values: {peak}")

        checksum_summary = ''
        if checksum_enabled:
            if is_write:
                actual_sha256 = write_checksum_sha256
                if not actual_sha256:
                    return {
                        'success': False,
                        'message': f"No checksum source sha256 recorded for {checksum_key}",
                        'command': dd_cmd,
                        'output': dd_output,
                    }
                self.file_checksums[checksum_key] = actual_sha256
                checksum_summary = (
                    f"\n\nChecksum:\n"
                    f"  key: {checksum_key}\n"
                    f"  sha256: {actual_sha256}"
                )
                logger.info(f"[checksum] recorded {checksum_key}: {actual_sha256}")
            else:
                ok, actual_sha256, checksum_cmd, checksum_output = self._calculate_remote_sha256(host, file_path)
                if not ok:
                    return {
                        'success': False,
                        'message': f"Failed to calculate sha256 for {file_path}",
                        'command': checksum_cmd,
                        'output': checksum_output,
                    }
                expected_sha256 = params.get('expected_sha256') or self.file_checksums.get(checksum_key)
                if not expected_sha256:
                    return {
                        'success': False,
                        'message': f"No expected sha256 found for checksum key: {checksum_key}",
                        'command': checksum_cmd,
                        'output': checksum_output,
                    }

                passed = actual_sha256 == expected_sha256
                status = "PASS" if passed else "FAIL"
                checksum_summary = (
                    f"\n\nChecksum verify:\n"
                    f"  key: {checksum_key}\n"
                    f"  sha256: actual={actual_sha256}, expected={expected_sha256} → {status}"
                )
                logger.info(
                    f"[checksum] {checksum_key}: actual={actual_sha256}, "
                    f"expected={expected_sha256} → {status}"
                )
                if not passed:
                    return {
                        'success': False,
                        'message': f"Checksum verification failed for {checksum_key}",
                        'command': checksum_cmd,
                        'output': checksum_output + checksum_summary,
                    }

        # 8. 校验 verify 规则
        verify_results = []
        all_passed = True

        perf_keys = {"bw_mb_min", "bw_mb_max", "iops_min", "iops_max"}
        for key, expect in verify_dict.items():
            if key in perf_keys:
                if not dd_metrics:
                    actual = "unparsed"
                    passed = False
                else:
                    try:
                        expect_val = float(expect)
                    except (TypeError, ValueError):
                        expect_val = math.nan

                    if key.startswith("bw_mb"):
                        actual_value = dd_metrics["bw_mb"]
                        actual = f"{actual_value:.1f}MB/s"
                    else:
                        actual_value = dd_metrics["iops"]
                        actual = f"{actual_value:.1f}"

                    if math.isnan(expect_val):
                        passed = False
                    elif key.endswith("_max"):
                        passed = actual_value <= expect_val
                    else:
                        passed = actual_value >= expect_val
            else:
                actual = peak.get(key, '0')
                passed = self._check_expect(actual, str(expect))

            status = "PASS" if passed else "FAIL"
            verify_results.append(f"  {key}: actual={actual}, expect={expect} → {status}")
            if not passed:
                all_passed = False
            logger.info(f"[verify] {key}: actual={actual}, expect={expect} → {status}")

        verify_summary = '\n'.join(verify_results) if verify_results else 'no verify rules'

        if not all_passed:
            return {
                'success': False,
                'message': f"dd verify failed:\n{verify_summary}",
                'command': dd_cmd,
                'output': dd_output + '\n\nDD/stats verify:\n' + verify_summary + checksum_summary,
            }

        action = 'write' if is_write else 'read'
        return {
            'success': True,
            'message': f'dd {action} + stats verify passed',
            'command': dd_cmd,
            'output': dd_output + '\n\nDD/stats verify:\n' + verify_summary + checksum_summary,
        }

    @allure.step("dd写入并验证数据流路径")
    def _step_dd_write_with_verify(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """dd 写入 + stats 数据流验证

        参数（同 dd_write）:
            client, filename, bs, count
            filename: 相对于客户端数据目录，如 fs1 写入 /mount/client1/
            stats_count: stats 采集秒数（默认 30）
            checksum:    sha256/true 时，写入非零随机数据并记录 SHA256

        verify 规则（在 YAML 的 verify 字段中定义）:
            object_put: ">0"          — S3 写入 > 0
            remotecache_cache: ">0"   — 远程缓存写入 > 0
            blockcache_cache: "=0"    — 本地缓存写入 = 0
        """
        return self._do_dd_with_stats(params, verify, is_write=True)

    @allure.step("dd读取并验证数据流路径")
    def _step_dd_read_with_verify(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """dd 读取 + stats 数据流验证

        参数（同 dd_read）:
            client, filename, bs
            filename: 相对于客户端数据目录，如 fs1 读取 /mount/client1/
            stats_count: stats 采集秒数（默认 30）
            checksum:    sha256/true 时，计算 SHA256 并与写入阶段记录值对比

        verify 规则（在 YAML 的 verify 字段中定义）:
            remotecache_load: ">0"    — 从远程缓存读取 > 0
            remotecache_hit: "100.0%" — 远程缓存命中率 100%
            object_get: "=0"          — 不从 S3 读取
            blockcache_load: "=0"     — 不从本地缓存读取
        """
        return self._do_dd_with_stats(params, verify, is_write=False)

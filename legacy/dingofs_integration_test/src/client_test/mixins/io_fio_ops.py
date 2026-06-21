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


class FioIoOpsMixin:
    def _do_fio(self, params: Dict[str, Any], verify: Dict[str, Any],
                is_write: bool) -> Dict[str, Any]:
        """执行 fio 并解析 JSON 输出，按 verify 规则校验 bw/iops/lat

        参数:
            client:   客户端名称
            filename: 文件名（相对于客户端数据目录，如 /mount/client1）
            size:     文件大小，如 100M、1G
            bs:       块大小，如 4k、1M
            rw:       I/O 模式（read/write/randread/randwrite）
            numjobs:  并发数，默认 1
            runtime:  限时秒数，0 表示写完/读完即停，默认 0
            fio_timeout: fio 命令 SSH 等待超时，默认 600 秒

        verify 规则:
            bw_mb_min / bw_mb_max: 带宽范围（MB/s）
            iops_min / iops_max:   IOPS 范围
            lat_us_max:            最大平均延迟（微秒）
        """
        import json as _json

        client_name = params.get('client', 'fs1')
        client = self.get_client_by_name(client_name)
        if not client:
            return {'success': False, 'message': "Client not found in env config"}

        host = client.host
        filename = params.get('filename', 'test_fio.dat')
        size = params.get('size', '100M')
        bs = params.get('bs', '1M')
        rw = params.get('rw', 'write' if is_write else 'read')
        numjobs = params.get('numjobs', 1)
        runtime = params.get('runtime', 0)
        direct = 1 if self._as_bool(params.get('direct'), default=True) else 0
        retries = max(1, int(params.get('retries', 1)))
        retry_delay = float(params.get('retry_delay', 5))
        fio_timeout = max(1, int(params.get('fio_timeout', params.get('timeout', 600))))

        file_path = self._build_client_file_path(client, client_name, filename)
        if is_write:
            rc_mkdir, mkdir_stdout, mkdir_stderr = self._ensure_remote_parent_dir(host, file_path)
            if rc_mkdir != 0:
                return {
                    'success': False,
                    'message': f"Failed to create data directory for {file_path}: {mkdir_stderr}",
                    'command': f"mkdir -p {os.path.dirname(file_path)}",
                    'output': mkdir_stdout + mkdir_stderr,
                }

        # 构造 fio 命令（默认参考 JuiceFS: direct=1, ioengine=psync, output-format=json）
        parts = [
            f"fio --name=test --filename={file_path} --size={size} --bs={bs}",
            f"--rw={rw} --numjobs={numjobs} --ioengine=psync --direct={direct}",
            "--group_reporting --output-format=json",
        ]
        if is_write and self._as_bool(params.get('end_fsync'), default=True):
            parts.append("--end_fsync=1")
        if runtime and int(runtime) > 0:
            parts.append(f"--runtime={runtime} --time_based")

        # 数据一致性校验：verify_data=md5 时，写入嵌入校验头，读取自动校验
        verify_data = params.get('verify_data')
        if verify_data:
            parts.append(f"--verify={verify_data}")
            if is_write:
                parts.append("--do_verify=0")  # 写入时只嵌入校验头，不验证
            else:
                parts.append("--do_verify=1")  # 读取时校验数据完整性

        fio_cmd = ' '.join(parts)
        self.last_command = fio_cmd
        logger.info(f"fio {'write' if is_write else 'read'} on {host} (timeout={fio_timeout}s): {fio_cmd}")

        stdout = ''
        stderr = ''
        for attempt in range(retries):
            rc, stdout, stderr = self.execute_command(host, fio_cmd, timeout=fio_timeout)
            if rc == 0:
                break
            if attempt < retries - 1:
                logger.warning(
                    f"fio {'write' if is_write else 'read'} failed on {host} "
                    f"(attempt {attempt + 1}/{retries}, rc={rc}); retrying after {retry_delay}s: {stderr}"
                )
                self.execute_command(host, "sync", timeout=120)
                time.sleep(retry_delay)

        if rc != 0:
            return {
                'success': False,
                'message': f"fio failed (rc={rc}): {stderr}",
                'command': fio_cmd,
                'output': stdout + stderr,
            }

        if is_write and self._as_bool(params.get('post_write_sync'), default=False):
            self.execute_command(host, "sync", timeout=120)

        settle_seconds = float(params.get('settle_seconds', 0))
        if is_write and settle_seconds > 0:
            logger.info(f"Waiting {settle_seconds}s for fio write to settle on {host}")
            time.sleep(settle_seconds)

        # 解析 JSON 输出
        try:
            result = _json.loads(stdout)
            job = result['jobs'][0]
            rw_key = 'write' if is_write else 'read'
            bw_bytes = job[rw_key]['bw_bytes']
            iops = job[rw_key]['iops']
            lat_ns = job[rw_key]['lat_ns']['mean']

            bw_mb = bw_bytes / (1024 * 1024)
            lat_us = lat_ns / 1000
            logger.info(f"[fio-result] bw={bw_mb:.1f}MB/s, iops={iops:.1f}, lat={lat_us:.0f}us")
        except (KeyError, ValueError, _json.JSONDecodeError) as e:
            return {
                'success': False,
                'message': f"Failed to parse fio JSON output: {e}",
                'command': fio_cmd,
                'output': stdout[:2000],
            }

        # 校验 verify 规则
        verify_dict = verify or {}
        verify_results = []
        all_passed = True

        for key, expect in verify_dict.items():
            expect_val = float(expect)
            if key == 'bw_mb_max':
                passed = bw_mb <= expect_val
                actual_str = f"{bw_mb:.1f}MB/s"
            elif key == 'bw_mb_min':
                passed = bw_mb >= expect_val
                actual_str = f"{bw_mb:.1f}MB/s"
            elif key == 'iops_max':
                passed = iops <= expect_val
                actual_str = f"{iops:.1f}"
            elif key == 'iops_min':
                passed = iops >= expect_val
                actual_str = f"{iops:.1f}"
            elif key == 'lat_us_max':
                passed = lat_us <= expect_val
                actual_str = f"{lat_us:.0f}us"
            else:
                continue

            status = "PASS" if passed else "FAIL"
            verify_results.append(f"  {key}: actual={actual_str}, expect={expect} → {status}")
            if not passed:
                all_passed = False
            logger.info(f"[verify] {key}: actual={actual_str}, expect={expect} → {status}")

        verify_summary = '\n'.join(verify_results) if verify_results else 'no verify rules'

        if not all_passed:
            return {
                'success': False,
                'message': f"fio verify failed:\n{verify_summary}",
                'command': fio_cmd,
                'output': f"bw={bw_mb:.1f}MB/s, iops={iops:.1f}, lat={lat_us:.0f}us\n{verify_summary}",
            }

        action = 'write' if is_write else 'read'
        return {
            'success': True,
            'message': f'fio {action} verify passed (bw={bw_mb:.1f}MB/s, iops={iops:.1f})',
            'command': fio_cmd,
            'output': f"bw={bw_mb:.1f}MB/s, iops={iops:.1f}, lat={lat_us:.0f}us\n{verify_summary}",
        }

    @allure.step("fio写入")
    def _step_fio_write(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """fio 写入（参考 JuiceFS fio benchmark: direct=1, ioengine=psync, end_fsync=1）"""
        return self._do_fio(params, verify, is_write=True)

    @allure.step("fio读取")
    def _step_fio_read(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """fio 读取（参考 JuiceFS fio benchmark: direct=1, ioengine=psync）"""
        return self._do_fio(params, verify, is_write=False)

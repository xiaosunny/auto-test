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


class DiagnosticsOpsMixin:
    @allure.step("验证客户端 vars 值")
    def _step_check_client_var(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """通过客户端 HTTP vars API 查询并验证指定变量。"""
        client_name = params.get('client', 'fs1')
        client = self.get_client_by_name(client_name)
        if not client:
            return {'success': False, 'message': "Client not found in env config"}

        host = client.host
        listen_ip = params.get('listen_ip') or params.get('ip') or host
        listen_port = (
            params.get('listen_port')
            or params.get('port')
            or client.client_conf.get('--vfs_dummy_server_port', '10003')
        )
        var_name = params.get('var_name', '')
        timeout = int(params.get('timeout', 30))

        if not var_name:
            return {'success': False, 'message': "var_name is required"}

        verify_dict = verify or {}
        expected = str(verify_dict.get('expected_value', ''))
        vars_url = f"http://{listen_ip}:{listen_port}/vars/{var_name}"
        cmd = f"curl -s {shlex.quote(vars_url)}"
        self.last_command = cmd

        value = ''
        stdout = ''
        for attempt in range(max(1, timeout // 3)):
            time.sleep(3)
            rc, stdout, stderr = self.execute_command(host, cmd, timeout=10)
            if rc != 0:
                logger.info(f"[check-client-var] curl failed (attempt {attempt + 1}): {stderr}")
                continue
            value = stdout.strip().split(':')[-1].strip() if ':' in stdout else stdout.strip()
            logger.info(f"[check-client-var] {var_name} = {value!r} (attempt {attempt + 1})")

            if expected and value == expected:
                return {
                    'success': True,
                    'message': f"{var_name} = {value} (expected={expected})",
                    'command': cmd,
                    'output': stdout,
                }
            if not expected and value:
                return {'success': True, 'message': f"{var_name} = {value}", 'command': cmd, 'output': stdout}

        return {
            'success': False,
            'message': f"{var_name} = {value!r}, expected={expected!r} after {timeout}s",
            'command': cmd,
            'output': stdout,
        }

    @allure.step("验证客户端日志包含指定内容")
    def _step_check_client_log(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """在客户端日志中搜索指定模式。"""
        client_name = params.get('client', 'fs1')
        client = self.get_client_by_name(client_name)
        if not client:
            return {'success': False, 'message': "Client not found in env config"}

        host = client.host
        log_dir = params.get('log_dir') or client.client_conf.get('--log_dir') or client.client_log_path
        if not log_dir:
            return {'success': False, 'message': "log_dir not configured"}

        verify_dict = verify or {}
        pattern = verify_dict.get('pattern', '')
        if not pattern:
            return {'success': False, 'message': "pattern is required in verify"}

        timeout = int(params.get('timeout', 30))
        quoted_log_dir = shlex.quote(str(log_dir))
        quoted_pattern = shlex.quote(str(pattern))
        files_expr = (
            f"find {quoted_log_dir} -maxdepth 1 -type f "
            "\\( -name 'dingo-client*.log*' -o -name 'dingo-fuse*.log*' -o -name '*client*.log*' \\) "
            "-print 2>/dev/null"
        )
        cmd = f"{files_expr} | xargs -r grep -E -l {quoted_pattern} 2>/dev/null | head -1"
        self.last_command = cmd

        for attempt in range(max(1, timeout // 3)):
            time.sleep(3)
            rc, stdout, _ = self.execute_command(host, cmd, timeout=10)
            if rc == 0 and stdout.strip():
                get_cmd = f"{files_expr} | xargs -r grep -E {quoted_pattern} 2>/dev/null | tail -1"
                _, last_match, _ = self.execute_command(host, get_cmd, timeout=10)
                logger.info(f"[check-client-log] Pattern '{pattern}' found: {last_match.strip()}")
                return {
                    'success': True,
                    'message': f"Log pattern found: {last_match.strip()}",
                    'command': cmd,
                    'output': last_match,
                }
            logger.info(f"[check-client-log] Pattern '{pattern}' not found yet (attempt {attempt + 1})")

        return {
            'success': False,
            'message': f"Pattern '{pattern}' not found in logs after {timeout}s",
            'command': cmd,
        }


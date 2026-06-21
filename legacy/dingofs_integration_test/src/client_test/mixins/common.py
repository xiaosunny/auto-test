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


class CommonMixin:
    def _get_client_mount_path(self, client) -> str:
        """返回客户端挂载路径（直接使用 mount_path，不附加后缀）"""
        return client.mount_path

    def _get_dingo_tool(self, client) -> str:
        return client.dingo_tool_path or self.dingo_tool_path

    def _step_restore_client_dingo_tool_path(
        self,
        params: Dict[str, Any],
        verify: Dict[str, Any] = None,
    ) -> Dict[str, Any]:
        """Restore a client's dingo tool path after a version-switch test."""
        client_name = params.get('client', 'fs1')
        client = self.get_client_by_name(client_name)
        if not client:
            return {'success': False, 'message': "Client not found in env config"}

        originals = getattr(self, "_client_original_dingo_tool_paths", {})
        if client_name not in originals:
            return {
                'success': True,
                'message': f"No saved dingo tool path for {client_name}; nothing to restore",
            }

        original = originals.pop(client_name)
        client.dingo_tool_path = original
        effective = self._get_dingo_tool(client)
        return {
            'success': True,
            'message': f"Restored {client_name} dingo_tool_path to {effective}",
        }

    def _step_set_client_dingo_tool_path(
        self,
        params: Dict[str, Any],
        verify: Dict[str, Any] = None,
    ) -> Dict[str, Any]:
        """Override the dingo CLI path used by later mount/umount steps.

        This is intended for client upgrade cases where the test mounts with an
        old tool path, gracefully unmounts, switches to a new tool path, and
        remounts to verify compatibility.
        """
        client_name = params.get('client', 'fs1')
        client = self.get_client_by_name(client_name)
        if not client:
            return {'success': False, 'message': "Client not found in env config"}

        requested = str(
            params.get('dingo_tool_path')
            or params.get('path')
            or ''
        ).strip()
        if not requested:
            return {'success': False, 'message': "dingo_tool_path is required"}

        if requested in {'${env_dingo_tool_path}', 'env'}:
            requested = self.dingo_tool_path
        if not requested:
            return {'success': False, 'message': "resolved dingo_tool_path is empty"}

        verify_exists = self._as_bool(params.get('verify_exists'), default=True)
        if verify_exists:
            host = client.host
            cmd = f"test -x {shlex.quote(requested)}"
            rc, stdout, stderr = self.execute_command(host, cmd, timeout=int(params.get('timeout', 30)))
            if rc != 0:
                return {
                    'success': False,
                    'message': f"dingo_tool_path is not executable on {host}: {requested}",
                    'command': cmd,
                    'output': stdout + stderr,
                }

        originals = getattr(self, "_client_original_dingo_tool_paths", None)
        if originals is None:
            originals = {}
            self._client_original_dingo_tool_paths = originals
        originals.setdefault(client_name, client.dingo_tool_path)

        old_effective = self._get_dingo_tool(client)
        client.dingo_tool_path = requested
        self._register_case_finalizer(
            key=f"client-dingo-tool-path:{client_name}",
            step_name='restore_client_dingo_tool_path',
            desc=f"用例结束时恢复客户端 {client_name} dingo_tool_path",
            callback=self._step_restore_client_dingo_tool_path,
            params={'client': client_name},
        )
        return {
            'success': True,
            'message': (
                f"Updated {client_name} dingo_tool_path: "
                f"{old_effective} -> {requested}"
            ),
        }

    @staticmethod
    def _get_client_data_subdir(client_name: str) -> str:
        """返回客户端在挂载点下的数据目录名：fs1 -> client1。"""
        name = str(client_name or 'fs1')
        if name.startswith('fs') and name[2:].isdigit():
            return f"client{name[2:]}"
        return name

    def _get_client_data_dir(self, client, client_name: str) -> str:
        """返回客户端专属数据目录，避免多个客户端写入挂载点根目录。"""
        return os.path.join(self._get_client_mount_path(client), self._get_client_data_subdir(client_name))

    def _build_client_file_path(self, client, client_name: str, filename: str) -> str:
        """将用例中的文件名解析到客户端专属数据目录下。"""
        relative_name = str(filename or 'test_write.dat').lstrip('/')
        return os.path.join(self._get_client_data_dir(client, client_name), relative_name)

    def _ensure_remote_parent_dir(self, host: str, file_path: str) -> Tuple[int, str, str]:
        """确保远端目标文件父目录存在。"""
        parent_dir = os.path.dirname(file_path)
        if not parent_dir:
            return 0, '', ''
        return self.execute_command(host, f"mkdir -p {parent_dir}", timeout=60)

    def _execute_with_remote_timeout(
        self,
        host: str,
        cmd: str,
        timeout_seconds: int,
        ssh_timeout: int = None,
    ) -> Tuple[int, str, str]:
        """用远端 timeout 包裹可能卡住的命令，并兜底处理 SSH 超时。"""
        wrapped_cmd = f"timeout --kill-after=10s {timeout_seconds}s {cmd}"
        try:
            return self.execute_command(host, wrapped_cmd, timeout=ssh_timeout or timeout_seconds + 30)
        except TimeoutError as e:
            return 124, '', str(e)

    @staticmethod
    def _client_process_cmd(mount_path: str, pid_only: bool = False) -> str:
        """Build a dingo-client process probe scoped to one mount path."""
        quoted_mount = shlex.quote(str(mount_path))
        base = f"ps -ef | grep dingo-client | grep {quoted_mount} | grep -v grep"
        if pid_only:
            return f"{base} | awk '{{print $2}}'"
        return base

    @staticmethod
    def _mount_table_cmd(mount_path: str) -> str:
        quoted_mount = shlex.quote(f"on {mount_path} ")
        return f"mount | grep {quoted_mount}"

    @staticmethod
    def _format_arg_value(v) -> str:
        """将 Python 值转换为命令行参数字符串
        True/False → true/false，None → 空字符串，其余转 str
        """
        if v is True:
            return 'true'
        if v is False:
            return 'false'
        if v is None:
            return ''
        return str(v)

    @staticmethod
    def _as_bool(v, default: bool = False) -> bool:
        """将 YAML/命令参数中的布尔值规范化为 bool。"""
        if v is None:
            return default
        if isinstance(v, bool):
            return v
        if isinstance(v, (int, float)):
            return bool(v)
        return str(v).strip().lower() not in ('0', 'false', 'no', 'off', '')

    @staticmethod
    def _as_int(v, default: int = 0) -> int:
        if v is None or v == '':
            return default
        try:
            return int(v)
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _as_string_list(v, default: Optional[List[str]] = None) -> List[str]:
        if v is None:
            return list(default or [])
        if isinstance(v, str):
            return [item.strip() for item in v.split(',') if item.strip()]
        if isinstance(v, (list, tuple, set)):
            return [str(item).strip() for item in v if str(item).strip()]
        return list(default or [])

    @staticmethod
    def _build_args_str(args_dict: dict) -> str:
        """将参数字典拼接为命令行字符串，跳过值为 None 的项"""
        parts = []
        for k, v in args_dict.items():
            formatted = CommonMixin._format_arg_value(v)
            parts.append(f'{k}={formatted}')
        return ' '.join(parts)

    def _with_disk_resource_default(self, params: Dict[str, Any], client_name: str, client) -> Dict[str, Any]:
        """Inject the runtime-unique local disk cache dir for disk-resource cases."""
        if not self._as_bool(params.get('disk_resource') or params.get('use_disk_resource'), default=False):
            return params

        resource = self._get_disk_test_resource(client_name, client, params)
        override = dict(params.get('override_args') or {})
        override.setdefault('--cache_dir', resource['cache_dir'])

        updated = dict(params)
        updated['override_args'] = override
        updated['_disk_cache_dir'] = resource['cache_dir']
        return updated

    def _with_shared_cache_group_default(self, params: Dict[str, Any], mode: str) -> Dict[str, Any]:
        """Inject env shared cache group when a normal testcase does not specify one."""
        if not self._current_test_case_uses_shared_cache_group or mode == 'basic':
            return params

        override = dict(params.get('override_args') or {})
        args = params.get('args') or {}
        if '--cache_group' in override or '--cache_group' in args:
            return params

        group_name = self.shared_cache_group_name
        if not group_name:
            resolved = self._resolve_managed_remote_cache_group()
            if not resolved.get('success'):
                return params
            group_name = resolved.get('group_name', '')
            self.shared_cache_group_name = group_name

        if group_name:
            updated = dict(params)
            override['--cache_group'] = group_name
            updated['override_args'] = override
            return updated
        return params

    @staticmethod
    def _checksum_enabled(value) -> bool:
        """是否启用文件校验和验证，目前支持 sha256。"""
        if value is None:
            return False
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in ('1', 'true', 'yes', 'on', 'sha256')

    @staticmethod
    def _checksum_key(params: Dict[str, Any]) -> str:
        """返回跨步骤保存校验和的 key。默认按文件名匹配，也可由 YAML 显式指定。"""
        return params.get('checksum_key') or params.get('filename', 'test_write.dat')

    def _calculate_remote_sha256(self, host: str, file_path: str) -> Tuple[bool, str, str, str]:
        """在远端计算文件 SHA256。"""
        checksum_cmd = f"sha256sum {shlex.quote(file_path)}"
        rc, stdout, stderr = self.execute_command(host, checksum_cmd, timeout=600)
        output = stdout + stderr
        if rc != 0:
            return False, '', checksum_cmd, output

        parts = stdout.strip().split()
        if not parts:
            return False, '', checksum_cmd, output

        return True, parts[0], checksum_cmd, output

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


class MultiClientOpsMixin:
    @allure.step("并发挂载多个客户端")
    def _step_mount_clients(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """并发挂载多个客户端"""
        clients = params.get('clients', ['fs1', 'fs2'])
        override_args = params.get('override_args', None)
        mode = params.get('mode', 'conf')

        def mount_single(client_name: str) -> Dict[str, Any]:
            client_params = {
                'client': client_name,
                'override_args': override_args,
                'mode': mode
            }
            return self._step_mount_client(client_params, verify)

        with concurrent.futures.ThreadPoolExecutor(max_workers=len(clients)) as executor:
            futures = {executor.submit(mount_single, client): client for client in clients}
            results = {}
            for future in concurrent.futures.as_completed(futures):
                client = futures[future]
                try:
                    results[client] = future.result()
                except Exception as e:
                    results[client] = {'success': False, 'message': str(e)}

        failed = [c for c, r in results.items() if not r.get('success', False)]
        if failed:
            return {
                'success': False,
                'message': f"Failed to mount clients: {failed}",
                'details': results
            }
        return {
            'success': True,
            'message': f"All {len(clients)} clients mounted successfully",
            'details': results
        }

    @allure.step("并发验证多个客户端挂载点")
    def _step_verify_clients(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """并发验证多个客户端挂载点"""
        clients = params.get('clients', ['fs1', 'fs2'])

        def verify_single(client_name: str) -> Dict[str, Any]:
            return self._step_verify_mount({'client': client_name}, verify)

        with concurrent.futures.ThreadPoolExecutor(max_workers=len(clients)) as executor:
            futures = {executor.submit(verify_single, client): client for client in clients}
            results = {}
            for future in concurrent.futures.as_completed(futures):
                client = futures[future]
                try:
                    results[client] = future.result()
                except Exception as e:
                    results[client] = {'success': False, 'message': str(e)}

        failed = [c for c, r in results.items() if not r.get('success', False)]
        if failed:
            return {
                'success': False,
                'message': f"Failed to verify clients: {failed}",
                'details': results
            }
        return {
            'success': True,
            'message': f"All {len(clients)} clients verified successfully",
            'details': results
        }

    @staticmethod
    def _format_multi_client_step_details(results: Dict[str, Dict[str, Any]], failed: List[str]) -> str:
        lines = []
        for client_name in failed:
            result = results.get(client_name, {})
            message = str(result.get('message', '')).strip()
            output = str(result.get('output', '')).strip()
            command = str(result.get('command', '')).strip()
            lines.append(f"{client_name}: {message}")
            if output:
                lines.append(output[:2000])
            if command:
                lines.append(f"command: {command}")
        return '\n'.join(lines)

    @allure.step("并发 fio 写入多个客户端")
    def _step_fio_write_clients(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """并发在多个客户端上执行 fio 写入"""
        clients = params.get('clients', ['fs1', 'fs2'])
        common_params = {
            'size': params.get('size', '1G'),
            'bs': params.get('bs', '1M'),
            'rw': params.get('rw', 'write'),
            'numjobs': params.get('numjobs', 1)
        }
        for key in (
            'runtime', 'verify_data', 'direct', 'end_fsync', 'post_write_sync', 'settle_seconds',
            'retries', 'retry_delay', 'fio_timeout', 'timeout'
        ):
            if key in params:
                common_params[key] = params[key]

        def write_single(client_name: str) -> Dict[str, Any]:
            file_param = dict(common_params)
            file_param['client'] = client_name
            file_param['filename'] = params.get('filename_prefix', 'test') + f'_{client_name}.dat'
            return self._step_fio_write(file_param, verify)

        with concurrent.futures.ThreadPoolExecutor(max_workers=len(clients)) as executor:
            futures = {executor.submit(write_single, client): client for client in clients}
            results = {}
            for future in concurrent.futures.as_completed(futures):
                client = futures[future]
                try:
                    results[client] = future.result()
                except Exception as e:
                    results[client] = {'success': False, 'message': str(e)}

        failed = [c for c, r in results.items() if not r.get('success', False)]
        if failed:
            failed_details = self._format_multi_client_step_details(results, failed)
            return {
                'success': False,
                'message': f"Failed to write on clients: {failed}",
                'output': failed_details,
                'details': results
            }
        return {
            'success': True,
            'message': f"All {len(clients)} clients wrote successfully",
            'details': results
        }

    @allure.step("并发 fio 读取多个客户端")
    def _step_fio_read_clients(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """并发在多个客户端上执行 fio 读取"""
        clients = params.get('clients', ['fs1', 'fs2'])
        common_params = {
            'size': params.get('size', '1G'),
            'bs': params.get('bs', '1M'),
            'rw': params.get('rw', 'read'),
            'numjobs': params.get('numjobs', 1)
        }
        for key in ('runtime', 'verify_data', 'direct', 'retries', 'retry_delay', 'fio_timeout', 'timeout'):
            if key in params:
                common_params[key] = params[key]

        def read_single(client_name: str) -> Dict[str, Any]:
            file_param = dict(common_params)
            file_param['client'] = client_name
            file_param['filename'] = params.get('filename_prefix', 'test') + f'_{client_name}.dat'
            return self._step_fio_read(file_param, verify)

        with concurrent.futures.ThreadPoolExecutor(max_workers=len(clients)) as executor:
            futures = {executor.submit(read_single, client): client for client in clients}
            results = {}
            for future in concurrent.futures.as_completed(futures):
                client = futures[future]
                try:
                    results[client] = future.result()
                except Exception as e:
                    results[client] = {'success': False, 'message': str(e)}

        failed = [c for c, r in results.items() if not r.get('success', False)]
        if failed:
            failed_details = self._format_multi_client_step_details(results, failed)
            return {
                'success': False,
                'message': f"Failed to read on clients: {failed}",
                'output': failed_details,
                'details': results
            }
        return {
            'success': True,
            'message': f"All {len(clients)} clients read successfully",
            'details': results
        }

    @allure.step("并发执行混合 fio 操作")
    def _step_fio_mixed_clients(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """并发执行每个客户端自定义的 fio 读/写操作。"""
        operations = params.get('operations', [])
        if not isinstance(operations, list) or not operations:
            return {
                'success': False,
                'message': 'fio_mixed_clients requires a non-empty operations list',
            }

        common_params = {}
        for key in (
            'size', 'bs', 'numjobs', 'runtime', 'verify_data', 'direct',
            'end_fsync', 'post_write_sync', 'settle_seconds', 'retries', 'retry_delay',
            'fio_timeout', 'timeout'
        ):
            if key in params:
                common_params[key] = params[key]

        def run_operation(index: int, operation: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
            if not isinstance(operation, dict):
                label = f"{index}:invalid"
                return label, {'success': False, 'message': 'operation must be a mapping'}

            op_params = dict(common_params)
            op_params.update({k: v for k, v in operation.items() if k not in ('op', 'operation')})

            client_name = op_params.get('client')
            fio_op = operation.get('op', operation.get('operation'))
            if not fio_op:
                rw_mode = str(op_params.get('rw', '')).lower()
                if 'write' in rw_mode:
                    fio_op = 'write'
                elif 'read' in rw_mode:
                    fio_op = 'read'
            fio_op = str(fio_op or '').lower()

            label = f"{index}:{fio_op or 'unknown'}:{client_name or 'unknown'}"
            if client_name:
                filename = op_params.get('filename')
                if not filename:
                    prefix = op_params.get('filename_prefix', 'mixed')
                    filename = f"{prefix}_{fio_op}_{client_name}.dat"
                    op_params['filename'] = filename
                label = f"{index}:{fio_op}:{client_name}:{filename}"

            if not client_name:
                return label, {'success': False, 'message': 'operation missing client'}

            if fio_op == 'write':
                op_params.setdefault('rw', 'write')
                return label, self._step_fio_write(op_params, verify)
            if fio_op == 'read':
                op_params.setdefault('rw', 'read')
                return label, self._step_fio_read(op_params, verify)

            return label, {
                'success': False,
                'message': f"unsupported fio operation: {fio_op or operation.get('op')}",
            }

        with concurrent.futures.ThreadPoolExecutor(max_workers=len(operations)) as executor:
            futures = {
                executor.submit(run_operation, index, operation): index
                for index, operation in enumerate(operations, start=1)
            }
            results = {}
            for future in concurrent.futures.as_completed(futures):
                try:
                    label, result = future.result()
                    results[label] = result
                except Exception as e:
                    index = futures[future]
                    results[f"{index}:exception"] = {'success': False, 'message': str(e)}

        failed = [label for label, result in results.items() if not result.get('success', False)]
        if failed:
            failed_details = self._format_multi_client_step_details(results, failed)
            return {
                'success': False,
                'message': f"Failed mixed fio operations: {failed}",
                'output': failed_details,
                'details': results,
            }

        return {
            'success': True,
            'message': f"All {len(operations)} mixed fio operations completed successfully",
            'details': results,
        }

    @allure.step("并发清理多个客户端测试数据")
    def _step_cleanup_clients_data(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """并发清理多个客户端在各自 /mount/clientN/ 下的测试数据。"""
        clients = params.get('clients', ['fs1', 'fs2'])
        if not clients:
            return {'success': False, 'message': "No clients specified for cleanup"}

        def cleanup_single(client_name: str) -> Dict[str, Any]:
            cleanup_params = {'client': client_name}
            if 'timeout' in params:
                cleanup_params['timeout'] = params['timeout']
            return self._step_cleanup_client_data(cleanup_params, verify)

        with concurrent.futures.ThreadPoolExecutor(max_workers=len(clients)) as executor:
            futures = {executor.submit(cleanup_single, client): client for client in clients}
            results = {}
            for future in concurrent.futures.as_completed(futures):
                client = futures[future]
                try:
                    results[client] = future.result()
                except Exception as e:
                    results[client] = {'success': False, 'message': str(e)}

        failed = [c for c, r in results.items() if not r.get('success', False)]
        if failed:
            return {
                'success': False,
                'message': f"Failed to cleanup data on clients: {failed}",
                'details': results
            }
        return {
            'success': True,
            'message': f"All {len(clients)} clients data cleaned successfully",
            'details': results
        }

    @allure.step("并发卸载多个客户端")
    def _step_stop_and_umount_clients(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """并发卸载多个客户端"""
        clients = params.get('clients', ['fs1', 'fs2'])

        def umount_single(client_name: str) -> Dict[str, Any]:
            return self._step_stop_and_umount({'client': client_name}, verify)

        with concurrent.futures.ThreadPoolExecutor(max_workers=len(clients)) as executor:
            futures = {executor.submit(umount_single, client): client for client in clients}
            results = {}
            for future in concurrent.futures.as_completed(futures):
                client = futures[future]
                try:
                    results[client] = future.result()
                except Exception as e:
                    results[client] = {'success': False, 'message': str(e)}

        failed = [c for c, r in results.items() if not r.get('success', False)]
        if failed:
            return {
                'success': False,
                'message': f"Failed to umount clients: {failed}",
                'details': results
            }
        return {
            'success': True,
            'message': f"All {len(clients)} clients unmounted successfully",
            'details': results
        }

    # ── 异常场景步骤 ──────────────────────────────────────────────────────────

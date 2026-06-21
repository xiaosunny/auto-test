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


LEGACY_CACHE_CONF_KEY_ALIASES = {
    '--loglevel': '--log_v',
}


class CacheGroupOpsMixin:
    @staticmethod
    def _cache_dir_paths_from_arg(cache_dir: Any) -> List[str]:
        paths = []
        for item in str(cache_dir or '').split(','):
            text = item.strip()
            if not text:
                continue
            path = text.rsplit(':', 1)[0].strip() if ':' in text else text
            if path:
                paths.append(path)
        return paths

    def _cache_service_dirs_to_create(self, conf: Dict[str, Any]) -> List[str]:
        dirs = []
        dirs.extend(self._cache_dir_paths_from_arg(conf.get('--cache_dir')))
        log_dir = str(conf.get('--log_dir') or '').strip()
        if log_dir:
            dirs.append(log_dir)
        return dirs

    def _is_safe_cache_service_cleanup_path(self, path: str) -> bool:
        normalized = posixpath.normpath(str(path or ''))
        if not normalized.startswith('/'):
            return False
        if normalized in {'/', '/tmp', '/var', '/mnt', '/home', '/root', '/usr', '/etc'}:
            return False
        parts = [part for part in normalized.split('/') if part]
        return len(parts) >= 3 and any(token in normalized for token in ('dingo', 'dingofs'))

    @allure.step("清理隔离缓存节点 cache_dir")
    def _step_cleanup_cache_service_dirs(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        cache_name = params.get('cache', 'cache1')
        cache = self._get_cache_by_name(cache_name)
        if not cache:
            return {'success': False, 'message': f"Cache '{cache_name}' not found in env config"}

        raw_cache_dir = params.get('cache_dir') or params.get('--cache_dir') or ''
        dirs = self._cache_dir_paths_from_arg(raw_cache_dir)
        if not dirs:
            return {'success': True, 'message': 'No cache service dirs to clean'}

        outputs = []
        commands = []
        for directory in dirs:
            if not self._is_safe_cache_service_cleanup_path(directory):
                return {
                    'success': False,
                    'message': f"Refusing to clean unsafe cache service path: {directory}",
                    'output': '\n'.join(outputs),
                }
            cmd = f"rm -rf {shlex.quote(directory)}"
            rc, stdout, stderr = self.execute_command(cache.host, cmd, timeout=120)
            commands.append(cmd)
            outputs.append(stdout + stderr)
            if rc != 0:
                return {
                    'success': False,
                    'message': f"Failed to clean cache service path {directory}: {stderr or stdout}",
                    'command': cmd,
                    'output': '\n'.join(outputs),
                }

        return {
            'success': True,
            'message': f"Cleaned cache service dirs: {', '.join(dirs)}",
            'command': " && ".join(commands),
            'output': '\n'.join(outputs),
        }

    @staticmethod
    def _normalize_cache_conf_key(key: Any) -> str:
        key = str(key).strip().strip('"\'')
        if not key:
            return ''
        normalized = key if key.startswith('--') else f"--{key}"
        return LEGACY_CACHE_CONF_KEY_ALIASES.get(normalized, normalized)

    @staticmethod
    def _normalize_cache_conf_value(value: Any) -> Any:
        if isinstance(value, str):
            return value.strip().strip('"\'')
        return value

    @classmethod
    def _normalize_cache_conf_dict(cls, args: Dict[str, Any]) -> Dict[str, Any]:
        normalized: Dict[str, Any] = {}
        for key, value in (args or {}).items():
            normalized_key = cls._normalize_cache_conf_key(key)
            if normalized_key:
                normalized[normalized_key] = cls._normalize_cache_conf_value(value)
        return normalized

    @classmethod
    def _parse_remote_cache_conf_text(cls, text: str) -> Dict[str, Any]:
        """解析 dingo-cache.conf，兼容 YAML 和 flagfile 两类格式。"""
        conf: Dict[str, Any] = {}

        try:
            import yaml
            data = yaml.safe_load(text)
            if isinstance(data, dict):
                for key, value in data.items():
                    if isinstance(value, (dict, list)):
                        continue
                    normalized_key = cls._normalize_cache_conf_key(key)
                    if normalized_key:
                        conf[normalized_key] = cls._normalize_cache_conf_value(value)
        except Exception:
            pass

        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line or line.startswith('#'):
                continue
            if '#' in line:
                line = line.split('#', 1)[0].strip()
            if not line:
                continue

            key = ''
            value: Any = ''
            if line.startswith('--') and ' ' in line:
                key, value = line.split(None, 1)
            elif '=' in line:
                key, value = line.split('=', 1)
            elif ':' in line:
                key, value = line.split(':', 1)
            else:
                parts = line.split(None, 1)
                if len(parts) == 2:
                    key, value = parts

            normalized_key = cls._normalize_cache_conf_key(key)
            if normalized_key:
                conf[normalized_key] = cls._normalize_cache_conf_value(value)

        return conf

    def _read_remote_cache_conf(self, cache: RemoteCacheConfig) -> Dict[str, Any]:
        """从 remote_cache_conf_path 读取缓存节点配置。"""
        conf_path = cache.remote_cache_conf_path
        if not conf_path:
            return {}

        cache_key = (cache.host, conf_path)
        if cache_key in self._remote_cache_conf_cache:
            return dict(self._remote_cache_conf_cache[cache_key])

        cmd = f"cat {shlex.quote(conf_path)}"
        try:
            rc, stdout, stderr = self.execute_command(cache.host, cmd, timeout=15)
        except Exception as exc:
            message = f"failed to read remote cache conf {cache.host}:{conf_path}: {exc}"
            logger.warning(message)
            self._remote_cache_conf_errors[cache_key] = message
            return {}
        if rc != 0:
            message = f"failed to read remote cache conf {cache.host}:{conf_path}: {stderr.strip()}"
            logger.warning(message)
            self._remote_cache_conf_errors[cache_key] = message
            return {}

        conf = self._parse_remote_cache_conf_text(stdout)
        self._remote_cache_conf_cache[cache_key] = dict(conf)
        logger.info(f"Loaded remote cache conf from {cache.host}:{conf_path} keys={sorted(conf.keys())}")
        return conf

    def _get_effective_remote_cache_conf(
        self,
        cache: RemoteCacheConfig,
        override_args: Dict[str, Any] = None,
    ) -> Dict[str, Any]:
        """按 remote_cache_conf_path + env YAML + step override 的优先级获取有效配置。"""
        conf = self._normalize_cache_conf_dict(
            self._read_remote_cache_conf(cache) if cache.remote_cache_conf_path else {}
        )
        conf.update(self._normalize_cache_conf_dict(cache.remote_cache_conf or {}))
        conf.update(self._normalize_cache_conf_dict(override_args or {}))
        return conf

    def _resolve_managed_remote_cache_group(self) -> Dict[str, Any]:
        if not self.env or not self.env.remote_caches:
            return {'success': False, 'message': 'No remote caches configured in env'}

        groups = []
        errors = []
        details = []
        for index, cache in enumerate(self.env.remote_caches, 1):
            conf = self._get_effective_remote_cache_conf(cache)
            group = str(conf.get('--group_name', '') or '').strip()
            label = f"cache{index}@{cache.host}"
            details.append(f"{label}: group={group or '<empty>'}, conf_path={cache.remote_cache_conf_path or '<none>'}")
            read_error = self._remote_cache_conf_errors.get((cache.host, cache.remote_cache_conf_path))
            if not group:
                if read_error:
                    errors.append(f"{label}: {read_error}")
                else:
                    errors.append(f"{label} has no --group_name in remote_cache_conf or remote_cache_conf_path")
            else:
                groups.append(group)

        unique_groups = sorted(set(groups))
        if errors:
            return {'success': False, 'message': '; '.join(errors), 'output': '\n'.join(details)}
        if len(unique_groups) != 1:
            return {
                'success': False,
                'message': f"Remote cache group_name is not unique: {', '.join(unique_groups) or '<none>'}",
                'output': '\n'.join(details),
            }

        return {'success': True, 'group_name': unique_groups[0], 'output': '\n'.join(details)}

    def _default_remote_cache_group(self) -> str:
        resolved = self._resolve_managed_remote_cache_group()
        if resolved.get('success'):
            return resolved.get('group_name', '')
        if self.env and self.env.remote_caches:
            conf = self.env.remote_caches[0].remote_cache_conf or {}
            return conf.get('--group_name', '')
        return ''

    def _collect_case_cache_group_refs(self, steps: List[Dict[str, Any]]) -> Tuple[List[Tuple[str, str]], set]:
        refs: List[Tuple[str, str]] = []
        self_managed_groups = set()

        for step in steps:
            if not isinstance(step, dict):
                continue
            step_name = step.get('step_name', '')
            params = step.get('parameter') or {}
            override_args = params.get('override_args') or {}
            args = params.get('args') or {}

            if step_name in ('mount_client', 'mount_clients'):
                for source in (override_args, args):
                    if '--cache_group' in source:
                        refs.append((step_name, str(source.get('--cache_group') or '').strip()))

            if step_name == 'cleanup_cache_members':
                group_name = params.get('group_name') or params.get('group')
                if group_name:
                    self_managed_groups.add(str(group_name).strip())

        return refs, self_managed_groups

    @staticmethod
    def _case_has_explicit_cache_lifecycle(steps: List[Dict[str, Any]]) -> bool:
        lifecycle_steps = {
            'start_cache',
            'stop_cache',
            'cleanup_cache_members',
            'start_isolated_cache',
            'stop_isolated_cache',
            'cleanup_isolated_cache_members',
        }
        return any(
            isinstance(step, dict) and step.get('step_name') in lifecycle_steps
            for step in steps
        )

    def _prepare_managed_remote_cache_for_case(
        self,
        steps: List[Dict[str, Any]],
        test_case: TestCase = None,
    ) -> Dict[str, Any]:
        if test_case is not None and not self._case_uses_shared_cache_group(test_case):
            return {
                'success': True,
                'message': 'Testcase opts out of shared remote cache group',
            }

        if self._case_has_explicit_cache_lifecycle(steps):
            return {
                'success': True,
                'message': 'Testcase manages remote cache lifecycle itself',
            }

        refs, self_managed_groups = self._collect_case_cache_group_refs(steps)
        resolved = self._resolve_managed_remote_cache_group()
        if not resolved.get('success'):
            return resolved
        managed_group = resolved['group_name']

        mismatches = [
            f"{step_name}: --cache_group={group_name}"
            for step_name, group_name in refs
            if group_name
            and group_name != managed_group
            and group_name not in self_managed_groups
        ]
        if mismatches:
            return {
                'success': False,
                'message': (
                    "Client testcase cache_group does not match env remote cache group. "
                    f"expected '{managed_group}', got {', '.join(mismatches)}"
                ),
                'output': resolved.get('output', ''),
            }

        if self.remote_cache_ready:
            self.shared_cache_group_name = managed_group
            return {
                'success': True,
                'message': f"Remote cache group '{managed_group}' already ready",
            }

        return self._ensure_managed_remote_cache_ready(managed_group)

    def _expected_remote_cache_members(self, group_name: str) -> List[Dict[str, str]]:
        expected = []
        for index, cache in enumerate(self.env.remote_caches, 1):
            conf = self._get_effective_remote_cache_conf(cache)
            member_id = str(cache.member_id or conf.get('--id', '') or '').strip()
            listen_ip = str(conf.get('--listen_ip', '') or cache.host or '').strip()
            listen_port = str(conf.get('--listen_port', '') or '').strip()
            expected.append({
                'cache_name': f'cache{index}',
                'host': cache.host,
                'group_name': group_name,
                'member_id': member_id,
                'listen_ip': listen_ip,
                'listen_port': listen_port,
            })
        return expected

    def _ensure_managed_remote_cache_ready(self, group_name: str) -> Dict[str, Any]:
        if self.remote_cache_ready:
            self.shared_cache_group_name = group_name
            return {'success': True, 'message': f"Remote cache group '{group_name}' already ready"}

        if not self.env or not self.env.remote_caches:
            return {'success': False, 'message': 'No remote caches configured in env'}

        expected_members = self._expected_remote_cache_members(group_name)
        if not self._force_recreate_shared_cache_group():
            reuse_result = self._check_existing_remote_cache_group(group_name, expected_members)
            if reuse_result.get('success'):
                self.remote_cache_ready = True
                self.shared_cache_group_name = group_name
                return reuse_result
            logger.info(
                "[managed-remote-cache] existing group is not reusable, recreating: "
                f"{reuse_result.get('message', '')}"
            )
        else:
            logger.info(
                "[managed-remote-cache] CLIENT_SHARED_CACHE_RECREATE is enabled; "
                f"recreating group '{group_name}'"
            )

        return self._recreate_managed_remote_cache_group(group_name, expected_members)

    @staticmethod
    def _force_recreate_shared_cache_group() -> bool:
        value = os.getenv('CLIENT_SHARED_CACHE_RECREATE', '')
        return value.strip().lower() in {'1', 'true', 'yes', 'on'}

    def _check_existing_remote_cache_group(
        self,
        group_name: str,
        expected_members: List[Dict[str, str]],
    ) -> Dict[str, Any]:
        dingo_tool = self.dingo_tool_path
        mds_host = self.mds_addr.split(',')[0].split(':')[0]
        cmd = f"{dingo_tool} cache member list --mdsaddr {self.mds_addr} --format json"
        self.last_command = cmd

        rc, stdout, stderr = self.execute_command(mds_host, cmd, timeout=30)
        output = stdout + stderr
        if rc != 0:
            return {
                'success': False,
                'message': f"Failed to list existing cache members (rc={rc}): {stderr}",
                'command': cmd,
                'output': output,
            }

        try:
            data = json.loads(stdout)
            members = data.get('result', {}).get('members', [])
        except (json.JSONDecodeError, TypeError) as exc:
            return {
                'success': False,
                'message': f"Failed to parse existing cache member list: {exc}",
                'command': cmd,
                'output': output,
            }

        group_members = [m for m in members if m.get('group_name') == group_name]
        success, summary = self._check_expected_remote_cache_members(group_members, expected_members)
        logger.info(f"[managed-remote-cache] existing group={group_name}: {summary}")
        if success:
            return {
                'success': True,
                'message': f"Remote cache group '{group_name}' is already online and reused",
                'command': cmd,
                'output': output + '\n' + summary,
            }
        return {
            'success': False,
            'message': f"Existing remote cache group '{group_name}' is not reusable: {summary}",
            'command': cmd,
            'output': output + '\n' + summary,
        }

    def _recreate_managed_remote_cache_group(
        self,
        group_name: str,
        expected_members: List[Dict[str, str]],
    ) -> Dict[str, Any]:
        for index in range(len(self.env.remote_caches)):
            stop_result = self._step_stop_cache({'cache': f'cache{index + 1}'})
            if not stop_result.get('success'):
                return stop_result

        cleanup_result = self._step_cleanup_cache_members({
            'group_name': group_name,
            'timeout': 180,
            'wait_offline': True,
        })
        if not cleanup_result.get('success'):
            return cleanup_result

        for expected in expected_members:
            stale_filters = []
            if expected.get('member_id'):
                stale_filters.append({'member_id': expected['member_id']})
            if expected.get('listen_ip') and expected.get('listen_port'):
                stale_filters.append({
                    'ip': expected['listen_ip'],
                    'port': expected['listen_port'],
                })

            for stale_filter in stale_filters:
                stale_filter.update({
                    'timeout': 180,
                    'wait_offline': True,
                })
                cleanup_result = self._step_cleanup_cache_members(stale_filter)
                if not cleanup_result.get('success'):
                    return cleanup_result

        for index in range(len(self.env.remote_caches)):
            start_result = self._step_start_cache({'cache': f'cache{index + 1}'})
            if not start_result.get('success'):
                return start_result

        verify_result = self._verify_expected_remote_cache_members_online(
            group_name,
            expected_members,
            timeout=180,
        )
        if verify_result.get('success'):
            self.remote_cache_ready = True
            self.shared_cache_group_name = group_name
        return verify_result

    def _verify_expected_remote_cache_members_online(
        self,
        group_name: str,
        expected_members: List[Dict[str, str]],
        timeout: int = 180,
    ) -> Dict[str, Any]:
        dingo_tool = self.dingo_tool_path
        mds_host = self.mds_addr.split(',')[0].split(':')[0]
        cmd = f"{dingo_tool} cache member list --mdsaddr {self.mds_addr} --format json"
        self.last_command = cmd
        deadline = time.time() + timeout
        last_output = ''
        last_summary = ''

        while True:
            rc, stdout, stderr = self.execute_command(mds_host, cmd, timeout=30)
            last_output = stdout + stderr
            if rc == 0:
                try:
                    data = json.loads(stdout)
                    members = data.get('result', {}).get('members', [])
                    group_members = [m for m in members if m.get('group_name') == group_name]
                    success, last_summary = self._check_expected_remote_cache_members(group_members, expected_members)
                    logger.info(f"[managed-remote-cache] group={group_name}: {last_summary}")
                    if success:
                        return {
                            'success': True,
                            'message': f"Remote cache group '{group_name}' is ready",
                            'command': cmd,
                            'output': last_output + '\n' + last_summary,
                        }
                except (json.JSONDecodeError, TypeError) as exc:
                    last_summary = f"Failed to parse cache member list: {exc}"
                    logger.warning(last_summary)
            else:
                last_summary = f"Failed to list cache members (rc={rc}): {stderr}"
                logger.warning(last_summary)

            if time.time() >= deadline:
                return {
                    'success': False,
                    'message': f"Timed out waiting remote cache group '{group_name}' online: {last_summary}",
                    'command': cmd,
                    'output': last_output + '\n' + last_summary,
                }
            time.sleep(5)

    @staticmethod
    def _member_state(member: Dict[str, Any]) -> int:
        try:
            return int(member.get('state', 0))
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _cache_member_filters(params: Dict[str, Any]) -> Tuple[set, str, str]:
        raw_member_ids = params.get('member_ids')
        if raw_member_ids is None:
            raw_member_ids = params.get('member_id')

        if isinstance(raw_member_ids, (list, tuple, set)):
            member_ids = {str(value).strip() for value in raw_member_ids if str(value).strip()}
        elif raw_member_ids:
            member_ids = {value.strip() for value in str(raw_member_ids).split(',') if value.strip()}
        else:
            member_ids = set()

        ip = str(params.get('ip') or params.get('listen_ip') or '').strip()
        port = str(params.get('port') or params.get('listen_port') or '').strip()
        return member_ids, ip, port

    @classmethod
    def _filter_cache_members(cls, members: List[Dict[str, Any]], params: Dict[str, Any]) -> List[Dict[str, Any]]:
        member_ids, ip, port = cls._cache_member_filters(params)

        def matches(member: Dict[str, Any]) -> bool:
            if member_ids and str(member.get('member_id') or '') not in member_ids:
                return False
            if ip and str(member.get('ip') or '') != ip:
                return False
            if port and str(member.get('port') or '') != port:
                return False
            return True

        return [member for member in members if matches(member)]

    @staticmethod
    def _cache_member_filter_label(params: Dict[str, Any]) -> str:
        member_ids, ip, port = CacheGroupOpsMixin._cache_member_filters(params)
        parts = []
        if member_ids:
            parts.append("member_id=" + ",".join(sorted(member_ids)))
        if ip:
            parts.append(f"ip={ip}")
        if port:
            parts.append(f"port={port}")
        return ", ".join(parts) if parts else "all members"

    def _check_expected_remote_cache_members(
        self,
        group_members: List[Dict[str, Any]],
        expected_members: List[Dict[str, str]],
    ) -> Tuple[bool, str]:
        used_member_ids = set()
        problems = []

        for expected in expected_members:
            match = None
            expected_id = expected.get('member_id')
            expected_ip = expected.get('listen_ip')
            expected_port = str(expected.get('listen_port') or '')

            if expected_id:
                for member in group_members:
                    if member.get('member_id') == expected_id:
                        match = member
                        break
            if not match and expected_ip and expected_port:
                for member in group_members:
                    if str(member.get('ip', '')) == expected_ip and str(member.get('port', '')) == expected_port:
                        match = member
                        break

            label = expected.get('cache_name', '')
            if not match:
                problems.append(
                    f"{label} missing member_id={expected_id or '<empty>'} "
                    f"endpoint={expected_ip}:{expected_port or '<empty>'}"
                )
                continue

            used_member_ids.add(match.get('member_id'))
            if self._member_state(match) != 1:
                problems.append(f"{label} not online: state={match.get('state')} member_id={match.get('member_id')}")

        unexpected = [
            member for member in group_members
            if member.get('member_id') not in used_member_ids
        ]
        if unexpected:
            problems.append(
                "unexpected members: " + ', '.join(
                    f"{m.get('member_id', '')[:8]}.. {m.get('ip')}:{m.get('port')} state={m.get('state')}"
                    for m in unexpected
                )
            )

        summary = (
            f"expected={len(expected_members)} actual={len(group_members)}; "
            + ('; '.join(problems) if problems else 'all expected members online')
        )
        return not problems, summary

    @staticmethod
    def _cache_member_weight_int(member: Dict[str, Any]) -> Optional[int]:
        try:
            return int(member.get('weight'))
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _find_expected_cache_member(
        group_members: List[Dict[str, Any]],
        expected: Dict[str, str],
    ) -> Optional[Dict[str, Any]]:
        expected_id = expected.get('member_id')
        expected_ip = expected.get('listen_ip')
        expected_port = str(expected.get('listen_port') or '')

        if expected_id:
            for member in group_members:
                if str(member.get('member_id') or '') == expected_id:
                    return member

        if expected_ip and expected_port:
            for member in group_members:
                if (
                    str(member.get('ip') or '') == expected_ip
                    and str(member.get('port') or '') == expected_port
                ):
                    return member
        return None

    def _verify_shared_remote_cache_health(
        self,
        timeout: int = 60,
        require_positive_weight: bool = True,
    ) -> Dict[str, Any]:
        """Verify the env shared remote cache group is online and not obviously unhealthy."""
        resolved = self._resolve_managed_remote_cache_group()
        if not resolved.get('success'):
            return resolved

        group_name = resolved['group_name']
        expected_members = self._expected_remote_cache_members(group_name)
        ready = self._verify_expected_remote_cache_members_online(
            group_name,
            expected_members,
            timeout=timeout,
        )
        if not ready.get('success', True):
            return ready

        dingo_tool = self.dingo_tool_path
        mds_host = self.mds_addr.split(',')[0].split(':')[0]
        cmd = f"{dingo_tool} cache member list --mdsaddr {self.mds_addr} --format json"
        rc, stdout, stderr = self.execute_command(mds_host, cmd, timeout=30)
        output = stdout + stderr
        if rc != 0:
            return {
                'success': False,
                'message': f"Failed to list cache members for health check (rc={rc}): {stderr}",
                'command': cmd,
                'output': output,
            }

        try:
            data = json.loads(stdout)
            members = data.get('result', {}).get('members', [])
        except (json.JSONDecodeError, TypeError) as exc:
            return {
                'success': False,
                'message': f"Failed to parse cache members for health check: {exc}",
                'command': cmd,
                'output': output,
            }

        group_members = [m for m in members if m.get('group_name') == group_name]
        problems = []
        lines = [
            f"group={group_name}",
            f"expected_members={len(expected_members)} actual_members={len(group_members)}",
        ]

        for expected in expected_members:
            member = self._find_expected_cache_member(group_members, expected)
            label = expected.get('cache_name', '')
            if not member:
                problems.append(f"{label} missing in group {group_name}")
                continue

            state = self._member_state(member)
            weight = self._cache_member_weight_int(member)
            lines.append(
                f"{label} {member.get('ip')}:{member.get('port')} "
                f"state={state} weight={member.get('weight')}"
            )
            if state != 1:
                problems.append(f"{label} not online: state={state}")
            if require_positive_weight and weight is not None and weight <= 0:
                problems.append(f"{label} has non-positive weight: {weight}")

        if problems:
            return {
                'success': False,
                'message': "Remote cache health check failed: " + '; '.join(problems),
                'command': cmd,
                'output': output + '\n' + '\n'.join(lines),
            }

        return {
            'success': True,
            'message': "Remote cache health check passed",
            'command': cmd,
            'output': output + '\n' + '\n'.join(lines),
        }

    def _get_cache_by_name(self, name: str) -> Optional[RemoteCacheConfig]:
        """根据名称获取缓存节点配置（cache1, cache2, ...）"""
        if not self.env or not self.env.remote_caches:
            return None
        index = 0
        if name.startswith('cache'):
            try:
                index = int(name[5:]) - 1
            except ValueError:
                index = 0
        if 0 <= index < len(self.env.remote_caches):
            return self.env.remote_caches[index]
        return None

    @allure.step("启动缓存节点")
    def _step_start_cache(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """启动指定缓存节点（通过 conf 文件），已运行则跳过

        参数:
            cache: 缓存节点名称，如 cache1，默认 cache1
            override_args: 覆盖 remote_cache_conf 中的启动参数
        """
        cache_name = params.get('cache', 'cache1')
        cache = self._get_cache_by_name(cache_name)
        if not cache:
            return {'success': False, 'message': f"Cache '{cache_name}' not found in env config"}

        host = cache.host
        dingo_tool = cache.dingo_tool_path or self.dingo_tool_path
        conf_path = cache.remote_cache_conf_path
        if not conf_path:
            return {'success': False, 'message': f"No remote_cache_conf_path for {cache_name}"}

        # 检查是否已运行
        grep_filter = self._build_cache_grep_filter(cache)
        grep_flag = "-E" if '|' in grep_filter else ""
        check_cmd = f"ps -ef | grep '/dingo-cache' | grep {grep_flag} '{grep_filter}' | grep -v grep"
        rc, stdout, _ = self.execute_command(host, check_cmd)
        if rc == 0 and stdout.strip():
            logger.info(f"Cache {cache_name} already running on {host}, skip start")
            return {'success': True, 'message': f'Cache already running on {host}', 'output': stdout}

        # 启动。删除过 member 注册信息后，仅用 --conf 拉起进程不一定会重新 join；
        # 有 remote_cache_conf 时显式带上 --id/group/listen 参数，保持和 env setup 一致。
        conf = self._get_effective_remote_cache_conf(cache, params.get('override_args') or {})
        member_id = cache.member_id or conf.get('--id', '') or str(uuid.uuid4())
        cache.member_id = str(member_id)
        conf['--id'] = str(member_id)
        if member_id or conf:
            start_parts = [f"{dingo_tool} cache start"]
            if member_id:
                start_parts.append(f"--id {shlex.quote(str(member_id))}")
            if conf_path:
                start_parts.append(f"--conf {shlex.quote(conf_path)}")
            for key, value in conf.items():
                if key == '--id':
                    continue
                if value is True:
                    formatted = 'true'
                elif value is False:
                    formatted = 'false'
                elif value is None:
                    formatted = ''
                else:
                    formatted = str(value)
                if formatted:
                    start_parts.append(f"{key} {shlex.quote(formatted)}")
                else:
                    start_parts.append(str(key))
            start_parts.append("--daemonize true")
            start_cmd = ' '.join(start_parts)
        else:
            start_cmd = f"{dingo_tool} cache start --conf {shlex.quote(conf_path)} --daemonize true"

        for directory in self._cache_service_dirs_to_create(conf):
            mkdir_cmd = f"mkdir -p {shlex.quote(directory)}"
            rc_dir, dir_out, dir_err = self.execute_command(host, mkdir_cmd, timeout=30)
            if rc_dir != 0:
                return {
                    'success': False,
                    'message': f"Failed to create cache service directory {directory}: {dir_err or dir_out}",
                    'command': mkdir_cmd,
                    'output': dir_out + dir_err,
                }

        logger.info(f"Starting cache {cache_name} on {host}: {start_cmd}")
        rc, stdout, stderr = self.execute_command(host, start_cmd)
        if rc != 0:
            return {'success': False, 'message': f"Failed to start cache (rc={rc}): {stderr}",
                    'command': start_cmd, 'output': stdout + stderr}

        # 等待进程就绪
        time.sleep(2)
        rc2, stdout2, _ = self.execute_command(host, check_cmd)
        if rc2 != 0 or not stdout2.strip():
            return {'success': False, 'message': "Cache process not found after start",
                    'command': start_cmd, 'output': stdout + stderr}

        logger.info(f"Cache {cache_name} started on {host}")
        return {'success': True, 'message': f'Cache started on {host}',
                'command': start_cmd, 'output': stdout2}

    @allure.step("停止缓存节点")
    def _step_stop_cache(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """停止指定缓存节点（kill 进程）

        参数:
            cache: 缓存节点名称，如 cache1，默认 cache1
        """
        cache_name = params.get('cache', 'cache1')
        cache = self._get_cache_by_name(cache_name)
        if not cache:
            return {'success': False, 'message': f"Cache '{cache_name}' not found in env config"}

        host = cache.host
        grep_filter = self._build_cache_grep_filter(cache)
        grep_flag = "-E" if '|' in grep_filter else ""
        kill_cmd = (
            f"ps -ef | grep '/dingo-cache' | grep {grep_flag} '{grep_filter}' | grep -v grep "
            f"| awk '{{print $2}}' | xargs -r kill -9 2>/dev/null || true"
        )
        logger.info(f"Stopping cache {cache_name} on {host} (filter: {grep_filter})")
        self.execute_command(host, kill_cmd)
        self.remote_cache_ready = False
        time.sleep(1)
        return {'success': True, 'message': f'Cache stopped on {host}', 'command': kill_cmd}

    def _resolve_isolated_cache_context(self, params: Dict[str, Any]) -> Tuple[RemoteCacheConfig, Dict[str, Any]]:
        cache_name = params.get('cache', 'cache1')
        cache = self._get_cache_by_name(cache_name)
        if not cache:
            raise ValueError(f"Cache '{cache_name}' not found in env config")

        runtime = self._runtime_replacements()
        override_args = dict(params.get('override_args') or {})
        base_conf = self._get_effective_remote_cache_conf(cache, override_args)

        group_name = str(
            params.get('group_name')
            or override_args.get('--group_name')
            or runtime["${isolated_cache_group}"]
        )
        member_id = str(
            params.get('member_id')
            or override_args.get('--id')
            or runtime["${isolated_cache_member_id}"]
        )
        listen_ip = str(
            params.get('listen_ip')
            or params.get('ip')
            or override_args.get('--listen_ip')
            or base_conf.get('--listen_ip')
            or cache.host
        )
        listen_port = str(
            params.get('listen_port')
            or params.get('port')
            or override_args.get('--listen_port')
            or runtime["${isolated_cache_port}"]
        )

        conf = dict(base_conf)
        conf.update({
            '--id': member_id,
            '--group_name': group_name,
            '--listen_ip': listen_ip,
            '--listen_port': listen_port,
        })

        cache_dir = params.get('cache_dir') or override_args.get('--cache_dir')
        if cache_dir:
            conf['--cache_dir'] = str(cache_dir)
        elif conf.get('--cache_dir'):
            conf['--cache_dir'] = posixpath.join(str(conf['--cache_dir']).rstrip('/'), group_name)

        log_dir = params.get('log_dir') or override_args.get('--log_dir')
        if log_dir:
            conf['--log_dir'] = str(log_dir)
        elif conf.get('--log_dir'):
            conf['--log_dir'] = posixpath.join(str(conf['--log_dir']).rstrip('/'), group_name)

        return cache, conf

    def _isolated_cache_check_cmd(self, member_id: str) -> str:
        return f"ps -ef | grep '/dingo-cache' | grep {shlex.quote(member_id)} | grep -v grep"

    @allure.step("启动隔离缓存节点")
    def _step_start_isolated_cache(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """启动仅供特殊用例使用的隔离 cache member，不影响共享缓存组状态。"""
        try:
            cache, conf = self._resolve_isolated_cache_context(params)
        except ValueError as exc:
            return {'success': False, 'message': str(exc)}

        host = cache.host
        dingo_tool = cache.dingo_tool_path or self.dingo_tool_path
        conf_path = cache.remote_cache_conf_path
        member_id = str(conf.get('--id') or '')
        group_name = str(conf.get('--group_name') or '')
        listen_port = str(conf.get('--listen_port') or '')

        if not member_id or not group_name or not listen_port:
            return {'success': False, 'message': "isolated cache requires member_id, group_name and listen_port"}

        check_cmd = self._isolated_cache_check_cmd(member_id)
        kill_cmd = f"{check_cmd} | awk '{{print $2}}' | xargs -r kill -9 2>/dev/null || true"
        self.execute_command(host, kill_cmd, timeout=30)

        for directory in self._cache_service_dirs_to_create(conf):
            mkdir_cmd = f"mkdir -p {shlex.quote(directory)}"
            rc_dir, dir_out, dir_err = self.execute_command(host, mkdir_cmd, timeout=30)
            if rc_dir != 0:
                return {
                    'success': False,
                    'message': f"Failed to create isolated cache directory {directory}: {dir_err or dir_out}",
                    'command': mkdir_cmd,
                    'output': dir_out + dir_err,
                }

        start_parts = [
            f"{dingo_tool} cache start",
            f"--id {shlex.quote(member_id)}",
        ]
        if conf_path:
            start_parts.append(f"--conf {shlex.quote(conf_path)}")
        for key, value in conf.items():
            if key == '--id':
                continue
            formatted = self._format_arg_value(value)
            if formatted:
                start_parts.append(f"{key} {shlex.quote(formatted)}")
            else:
                start_parts.append(str(key))
        start_parts.append("--daemonize true")
        start_cmd = ' '.join(start_parts)

        self.last_command = start_cmd
        logger.info(
            f"Starting isolated cache on {host}: group={group_name}, "
            f"member_id={member_id}, port={listen_port}"
        )
        rc, stdout, stderr = self.execute_command(host, start_cmd, timeout=60)
        if rc != 0:
            return {
                'success': False,
                'message': f"Failed to start isolated cache (rc={rc}): {stderr}",
                'command': start_cmd,
                'output': stdout + stderr,
            }

        time.sleep(2)
        rc2, stdout2, stderr2 = self.execute_command(host, check_cmd, timeout=30)
        if rc2 != 0 or not stdout2.strip():
            return {
                'success': False,
                'message': "Isolated cache process not found after start",
                'command': start_cmd,
                'output': stdout + stderr + stdout2 + stderr2,
            }

        cleanup_params = {
            'cache': params.get('cache', 'cache1'),
            'group_name': group_name,
            'member_id': member_id,
            'listen_port': listen_port,
            'timeout': params.get('cleanup_timeout', 180),
            'wait_offline': True,
        }
        stop_params = {
            'cache': params.get('cache', 'cache1'),
            'group_name': group_name,
            'member_id': member_id,
            'listen_port': listen_port,
        }
        # Register cleanup first so reverse-order finalization stops the process
        # before deleting its member registration.
        if self._as_bool(params.get('cleanup_cache_dirs'), default=False):
            self._register_case_finalizer(
                key=f"isolated-cache-dirs:{member_id}",
                step_name='cleanup_cache_service_dirs',
                desc=f"用例结束时清理隔离缓存目录 {member_id}",
                callback=self._step_cleanup_cache_service_dirs,
                params={
                    'cache': params.get('cache', 'cache1'),
                    'cache_dir': conf.get('--cache_dir', ''),
                },
            )
        self._register_case_finalizer(
            key=f"isolated-cache-cleanup:{member_id}",
            step_name='cleanup_isolated_cache_members',
            desc=f"用例结束时清理隔离缓存成员 {member_id}",
            callback=self._step_cleanup_isolated_cache_members,
            params=cleanup_params,
        )
        self._register_case_finalizer(
            key=f"isolated-cache-stop:{member_id}",
            step_name='stop_isolated_cache',
            desc=f"用例结束时停止隔离缓存成员 {member_id}",
            callback=self._step_stop_isolated_cache,
            params=stop_params,
        )
        self._isolated_cache_contexts[params.get('cache', 'cache1')] = dict(conf)
        self._isolated_cache_contexts[member_id] = dict(conf)

        return {
            'success': True,
            'message': f"Isolated cache started: group={group_name}, member_id={member_id}",
            'command': start_cmd,
            'output': stdout2,
        }

    @allure.step("停止隔离缓存节点")
    def _step_stop_isolated_cache(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """停止隔离 cache member，不修改 remote_cache_ready。"""
        try:
            cache, conf = self._resolve_isolated_cache_context(params)
        except ValueError as exc:
            return {'success': False, 'message': str(exc)}

        member_id = str(conf.get('--id') or '')
        if not member_id:
            return {'success': False, 'message': "isolated cache requires member_id"}

        host = cache.host
        check_cmd = self._isolated_cache_check_cmd(member_id)
        kill_cmd = f"{check_cmd} | awk '{{print $2}}' | xargs -r kill -9 2>/dev/null || true"
        self.last_command = kill_cmd
        logger.info(f"Stopping isolated cache on {host}: member_id={member_id}")
        self.execute_command(host, kill_cmd, timeout=30)
        time.sleep(1)
        self._isolated_cache_contexts.pop(params.get('cache', 'cache1'), None)
        self._isolated_cache_contexts.pop(member_id, None)
        self._mark_case_finalizer_done(f"isolated-cache-stop:{member_id}")
        return {
            'success': True,
            'message': f"Isolated cache stopped on {host}: member_id={member_id}",
            'command': kill_cmd,
        }

    @allure.step("清理隔离缓存成员注册")
    def _step_cleanup_isolated_cache_members(
        self,
        params: Dict[str, Any],
        verify: Dict[str, Any] = None,
    ) -> Dict[str, Any]:
        """清理隔离 cache member 的 MDS 注册信息。"""
        try:
            _, conf = self._resolve_isolated_cache_context(params)
        except ValueError as exc:
            return {'success': False, 'message': str(exc)}

        cleanup_params = {
            'group_name': conf.get('--group_name'),
            'member_id': conf.get('--id'),
            'ip': conf.get('--listen_ip'),
            'port': conf.get('--listen_port'),
            'timeout': params.get('timeout', 180),
            'wait_offline': params.get('wait_offline', True),
            'skip_active_without_wait': params.get('skip_active_without_wait', False),
        }
        result = self._step_cleanup_cache_members(cleanup_params, verify)
        if result.get('success', True):
            self._mark_case_finalizer_done(f"isolated-cache-cleanup:{conf.get('--id')}")
        return result

    @allure.step("清理缓存成员注册")
    def _step_cleanup_cache_members(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """删除指定缓存组下的 member 注册信息。

        参数:
            group_name/group: 缓存组名，默认使用第一个 remote_cache 的 --group_name；
                              如果指定 member 过滤条件，可不传 group_name 以跨组清理
            member_id/member_ids: 可选，按 member_id 精确过滤
            ip/listen_ip:      可选，按 member ip 精确过滤
            port/listen_port:  可选，按 member port 精确过滤
            timeout:          等待 member 进入离线状态的最大秒数，默认 120
            wait_offline:     删除前是否等待 state 不再是 online/transition，默认 true
            skip_active_without_wait:
                              wait_offline=false 时跳过 active/transition member，默认 false
        """
        import json as _json

        member_ids, ip_filter, port_filter = self._cache_member_filters(params)
        has_member_filter = bool(member_ids or ip_filter or port_filter)
        explicit_group = params.get('group_name') or params.get('group')
        group_name = explicit_group or ('' if has_member_filter else self._default_remote_cache_group())
        if not group_name and not has_member_filter:
            return {'success': False, 'message': "group_name or member filter is required"}

        group_label = group_name or '<all-groups>'
        filter_label = self._cache_member_filter_label(params)
        timeout = int(params.get('timeout', 120))
        wait_offline = self._as_bool(params.get('wait_offline'), default=True)
        skip_active_without_wait = self._as_bool(
            params.get('skip_active_without_wait'),
            default=False,
        )

        dingo_tool = self.dingo_tool_path
        mds_host = self.mds_addr.split(',')[0].split(':')[0]
        list_cmd = f"{dingo_tool} cache member list --mdsaddr {self.mds_addr} --format json"
        self.last_command = list_cmd

        def _state(member: Dict[str, Any]) -> int:
            try:
                return int(member.get('state', 0))
            except (TypeError, ValueError):
                return 0

        def _is_locked(member: Dict[str, Any]) -> bool:
            locked = member.get('locked', False)
            if isinstance(locked, str):
                return locked.lower() in ('true', '1', 'yes')
            return bool(locked)

        def _list_group_members() -> Tuple[Optional[str], List[Dict[str, Any]], str]:
            rc, stdout, stderr = self.execute_command(mds_host, list_cmd, timeout=30)
            output = stdout + stderr
            if rc != 0:
                return f"Failed to list cache members (rc={rc}): {stderr}", [], output
            try:
                data = _json.loads(stdout)
            except (_json.JSONDecodeError, TypeError) as e:
                return f"Failed to parse cache members: {e}", [], output
            members = data.get('result', {}).get('members', [])
            group_members = members
            if group_name:
                group_members = [m for m in members if m.get('group_name') == group_name]
            return None, self._filter_cache_members(group_members, params), output

        target_members: List[Dict[str, Any]] = []
        query_output = ''
        deadline = time.time() + timeout
        while True:
            error, target_members, query_output = _list_group_members()
            if error:
                if time.time() >= deadline:
                    return {'success': False, 'message': error, 'command': list_cmd, 'output': query_output}
                logger.warning(f"[cleanup-cache-members] {error}, retrying...")
                time.sleep(5)
                continue

            active_members = [m for m in target_members if _state(m) in (1, 2)]
            logger.info(
                f"[cleanup-cache-members] group={group_label} filter={filter_label} total={len(target_members)} "
                f"active_or_transition={len(active_members)}"
            )
            if not target_members or not wait_offline or not active_members:
                break
            if time.time() >= deadline:
                active_summary = ', '.join(
                    f"{m.get('member_id', '')[:8]}.. state={m.get('state')}" for m in active_members
                )
                return {
                    'success': False,
                    'message': f"Timed out waiting cache members offline: {active_summary}",
                    'command': list_cmd,
                    'output': query_output,
                }
            time.sleep(5)

        if not target_members:
            return {
                'success': True,
                'message': f"No cache members found in group '{group_label}' matching {filter_label}",
                'command': list_cmd,
                'output': query_output,
            }

        deferred_members: List[Dict[str, Any]] = []
        if skip_active_without_wait and not wait_offline:
            deferred_members = [m for m in target_members if _state(m) in (1, 2)]
            if deferred_members:
                deferred_summary = ', '.join(
                    f"{m.get('member_id', '')[:8]}.. state={m.get('state')}" for m in deferred_members
                )
                logger.info(
                    f"[cleanup-cache-members] deferred active members for "
                    f"group={group_label} filter={filter_label}: {deferred_summary}"
                )
                target_members = [m for m in target_members if _state(m) not in (1, 2)]
                if not target_members:
                    return {
                        'success': True,
                        'message': (
                            f"Deferred {len(deferred_members)} active cache members in "
                            f"group '{group_label}' matching {filter_label}"
                        ),
                        'command': list_cmd,
                        'output': query_output,
                    }

        command_outputs = [query_output]
        errors = []
        for member in target_members:
            member_id = member.get('member_id', '')
            ip = member.get('ip', '')
            port = member.get('port', '')
            if not member_id or not ip or not port:
                errors.append(f"Invalid member fields: {member}")
                continue

            if _is_locked(member):
                unlock_cmd = (
                    f"{dingo_tool} cache member unlock "
                    f"--memberid {member_id} --ip {ip} --port {port} "
                    f"--mdsaddr {self.mds_addr} --noconfirm --format json"
                )
                rc, stdout, stderr = self.execute_command(mds_host, unlock_cmd, timeout=30)
                command_outputs.append(f"$ {unlock_cmd}\n{stdout}{stderr}")
                if rc != 0:
                    warning = f"unlock {member_id} failed (rc={rc}): {stderr}"
                    logger.warning(warning)
                    command_outputs.append(f"[WARN] {warning}")

            member_group = member.get('group_name') or group_name
            if member_group:
                leave_cmd = (
                    f"{dingo_tool} cache member leave "
                    f"--group {member_group} --memberid {member_id} "
                    f"--ip {ip} --port {port} "
                    f"--mdsaddr={self.mds_addr} --noconfirm --format json"
                )
                rc, stdout, stderr = self.execute_command(mds_host, leave_cmd, timeout=30)
                command_outputs.append(f"$ {leave_cmd}\n{stdout}{stderr}")
                if rc != 0:
                    warning = f"leave {member_id} failed (rc={rc}): {stderr}"
                    logger.warning(warning)
                    command_outputs.append(f"[WARN] {warning}")
            else:
                command_outputs.append(f"[INFO] skip leave {member_id}: member has no group_name")

            delete_cmd = (
                f"{dingo_tool} cache member delete {member_id} "
                f"--mdsaddr {self.mds_addr} --noconfirm --format json"
            )
            rc, stdout, stderr = self.execute_command(mds_host, delete_cmd, timeout=30)
            command_outputs.append(f"$ {delete_cmd}\n{stdout}{stderr}")
            if rc != 0:
                warning = f"delete {member_id} failed (rc={rc}): {stderr}"
                logger.warning(warning)
                command_outputs.append(f"[WARN] {warning}")

        error, remaining_members, final_output = _list_group_members()
        command_outputs.append(final_output)
        if error:
            errors.append(error)
        if skip_active_without_wait and not wait_offline:
            deferred_member_ids = {
                str(member.get('member_id') or '')
                for member in deferred_members
                if member.get('member_id')
            }
            remaining_members = [
                member for member in remaining_members
                if str(member.get('member_id') or '') not in deferred_member_ids
                and _state(member) not in (1, 2)
            ]
        if remaining_members:
            remain_summary = ', '.join(
                f"{m.get('member_id', '')[:8]}.. state={m.get('state')}" for m in remaining_members
            )
            errors.append(
                f"Remaining cache members in group '{group_label}' matching {filter_label}: {remain_summary}"
            )

        if errors:
            return {
                'success': False,
                'message': "Failed to clean cache members: " + '; '.join(errors),
                'command': list_cmd,
                'output': '\n'.join(command_outputs),
            }

        message = f"Cleaned {len(target_members)} cache members from group '{group_label}' matching {filter_label}"
        if deferred_members:
            message += f"; deferred {len(deferred_members)} active cache members"

        return {
            'success': True,
            'message': message,
            'command': list_cmd,
            'output': '\n'.join(command_outputs),
        }

    @allure.step("验证缓存成员状态")
    def _step_verify_cache_member(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """验证缓存组成员数量和 online 数量。

        参数:
            group_name: 缓存组名，默认使用第一个 remote_cache 的 --group_name；
                        如果指定 member 过滤条件，可不传 group_name 以跨组验证
            member_id/member_ids: 可选，按 member_id 精确过滤
            ip/listen_ip:      可选，按 member ip 精确过滤
            port/listen_port:  可选，按 member port 精确过滤
            timeout:    最大等待秒数，默认 60

        verify 规则:
            total_count:  期望成员总数，支持 >0 / =0 / 精确数字
            online_count: 期望 online 成员数，支持 >0 / =0 / 精确数字
        """
        import json as _json

        member_ids, ip_filter, port_filter = self._cache_member_filters(params)
        has_member_filter = bool(member_ids or ip_filter or port_filter)
        explicit_group = params.get('group_name') or params.get('group')
        group_name = explicit_group or ('' if has_member_filter else self._default_remote_cache_group())
        if not group_name and not has_member_filter:
            return {'success': False, 'message': "group_name or member filter is required"}

        group_label = group_name or '<all-groups>'
        filter_label = self._cache_member_filter_label(params)
        timeout = int(params.get('timeout', 60))
        dingo_tool = self.dingo_tool_path
        mds_host = self.mds_addr.split(',')[0].split(':')[0]
        cmd = f"{dingo_tool} cache member list --mdsaddr {self.mds_addr} --format json"
        self.last_command = cmd

        verify_dict = verify or {}
        total = 0
        online = -1
        group_members = []
        query_output = ''

        for attempt in range(max(1, timeout // 5)):
            rc, stdout, stderr = self.execute_command(mds_host, cmd, timeout=30)
            query_output = stdout + stderr
            if rc != 0:
                logger.warning(f"[verify-cache-member] Query failed (rc={rc}), retrying...")
                time.sleep(5)
                continue

            try:
                data = _json.loads(stdout)
                members = data.get('result', {}).get('members', [])
                group_members = members
                if group_name:
                    group_members = [m for m in members if m.get('group_name') == group_name]
                group_members = self._filter_cache_members(group_members, params)
                online_members = [m for m in group_members if m.get('state') == 1]
                total = len(group_members)
                online = len(online_members)
            except (_json.JSONDecodeError, KeyError, TypeError) as e:
                logger.warning(f"[verify-cache-member] Parse failed: {e}, retrying...")
                time.sleep(5)
                continue

            logger.info(
                f"[verify-cache-member] attempt {attempt + 1}: "
                f"group={group_label} filter={filter_label} total={total}, online={online}"
            )
            for member in group_members:
                state = "online" if member.get('state') == 1 else f"state={member.get('state')}"
                logger.info(
                    f"  {member.get('member_id', '')[:8]}.. "
                    f"{member.get('ip')}:{member.get('port')} {state}"
                )

            all_met = True
            if 'total_count' in verify_dict:
                all_met = all_met and self._check_expect(str(total), str(verify_dict['total_count']))
            if 'online_count' in verify_dict:
                all_met = all_met and self._check_expect(str(online), str(verify_dict['online_count']))
            if all_met:
                break

            time.sleep(5)

        verify_results = []
        all_passed = True
        if 'total_count' in verify_dict:
            expect = str(verify_dict['total_count'])
            passed = self._check_expect(str(total), expect)
            verify_results.append(
                f"total_count: actual={total}, expect={expect} → {'PASS' if passed else 'FAIL'}"
            )
            if not passed:
                all_passed = False
        if 'online_count' in verify_dict:
            expect = str(verify_dict['online_count'])
            passed = self._check_expect(str(online), expect)
            verify_results.append(
                f"online_count: actual={online}, expect={expect} → {'PASS' if passed else 'FAIL'}"
            )
            if not passed:
                all_passed = False

        summary = '\n'.join(verify_results) if verify_results else f"total={total}, online={online}"
        if not all_passed:
            return {
                'success': False,
                'message': f"Cache member verify failed:\n{summary}",
                'command': cmd,
                'output': query_output + '\n' + summary,
            }

        return {
            'success': True,
            'message': f"Cache group '{group_label}' matching {filter_label}: {summary}",
            'command': cmd,
            'output': query_output + '\n' + summary,
        }

    # ── fio 性能测试步骤（参考 JuiceFS fio benchmark）──────────────────────

    def _build_cache_grep_filter(self, cache: RemoteCacheConfig) -> str:
        """构建 grep -E 模式，同时匹配 conf 和 args 两种启动方式"""
        patterns = []
        if cache.remote_cache_conf_path:
            patterns.append(cache.remote_cache_conf_path)
        conf = self._get_effective_remote_cache_conf(cache)
        for key in ('--id', '--listen_ip', '--listen_port'):
            val = conf.get(key)
            if val:
                patterns.append(str(val))
                break
        if not patterns:
            return "dingo-cache"
        return '|'.join(patterns) if len(patterns) > 1 else patterns[0]

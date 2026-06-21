"""DingoFS Cache Node Test Executor"""

import hashlib
import json
import os
import posixpath
import re
import shlex
import time
import uuid
import allure
from typing import Dict, Callable, Any, List, Tuple, Optional
from datetime import datetime

from src.test_runner.base_executor import BaseExecutor
from src.config.command_utils import parse_run_as_user
from src.config.models import RemoteCacheConfig
from src.config.logger import get_logger, log_command
from src.config.ssh_client import execute_on_host
from src.test_runner import command_executor
from src.test_runner import disk_resource
from src.test_runner.case_discovery import CaseDiscovery
from src.test_runner.models import TestCase, TestResult
from src.cache_node_test.validation import CacheNodeCaseValidator, ValidationSummary

logger = get_logger("cache_node_test")


CACHE_NODE_GROUP_PREFIX = "cache-node-gn-auto"
CACHE_NODE_RUNTIME_TMP_ROOT = "/tmp/dingofs-cache-node-tests"
PROTECTED_CACHE_GROUPS = {"client-gn-auto"}
CACHE_NODE_RUNTIME_PORT_START = 30000
CACHE_NODE_RUNTIME_PORT_END = 32767
CACHE_NODE_RUNTIME_PORT_STRIDE = 32
LEGACY_CACHE_CONF_KEY_ALIASES = {
    '--loglevel': '--log_v',
}


class CacheNodeTestExecutor(BaseExecutor):
    """缓存节点测试执行器

    该执行器不依赖标准环境 setup/cleanup，
    cache start/kill 操作作为测试步骤内部完成。
    """

    def __init__(self, env):
        super().__init__(env)
        self.last_command = ""
        self.command_history = []
        self.ssh_user = env.ssh_user if env and env.ssh_user else None
        if env and env.run_as_user:
            _u, self.ssh_pass = parse_run_as_user(env.run_as_user)
            self.ssh_user = self.ssh_user or _u
        else:
            self.ssh_pass = None
        self.preserve_failure_artifacts = True
        self.preserve_mds_members_on_failure = False
        self.runtime_cache_group = ""
        self.runtime_id = ""
        self._runtime_tmp_dir = ""
        self._runtime_cache_groups = []
        self._runtime_cleanup_targets = {}
        self._runtime_port_bases_in_use = set()
        self._defer_mds_cleanup = False
        self._original_remote_cache_state = []
        self._cache_start_modes = {}
        self._cache_start_conf_paths = {}
        self._cache_start_args = {}
        self._remote_cache_conf_cache = {}
        self._remote_cache_conf_errors = {}
        self._disk_test_resources = {}
        self._smoke_fast_cleanup = False

    def execute_command(self, host: str, cmd: str, timeout: int = 300) -> Tuple[int, str, str]:
        """执行命令并记录到历史，支持 ssh_user"""
        if command_executor.is_dry_run():
            returncode, stdout, stderr = super().execute_command(host, cmd, timeout)
        elif host and (self.ssh_user or self.ssh_pass):
            returncode, stdout, stderr = execute_on_host(host, cmd, username=self.ssh_user or None, password=self.ssh_pass, timeout=timeout)
        else:
            returncode, stdout, stderr = super().execute_command(host, cmd, timeout)
        self.command_history.append({
            'command': cmd,
            'stdout': stdout,
            'stderr': stderr,
            'returncode': returncode
        })
        return returncode, stdout, stderr

    def get_step_handlers(self) -> Dict[str, Callable]:
        return {
            # 统一入口（推荐使用）
            'start_cache': self._step_start_cache,
            'start_cache_expect_fail': self._step_start_cache_expect_fail,
            'wait_and_unlock_cache_member': self._step_wait_and_unlock_cache_member,
            # 向后兼容别名
            'start_cache_with_conf': self._step_start_cache_with_conf,
            'start_cache_with_args': self._step_start_cache_with_args,
            'verify_cache_running': self._step_verify_cache_running,
            'kill_cache_process': self._step_kill_cache_process,
            # 缓存组管理
            'list_cache_groups': self._step_list_cache_groups,
            'list_cache_members': self._step_list_cache_members,
            # 缓存成员管理
            'cleanup_cache_members': self._step_cleanup_cache_members,
            'delete_cache_member': self._step_delete_cache_member,
            'leave_cache_member': self._step_leave_cache_member,
            'set_cache_member_weight': self._step_set_cache_member_weight,
            'unlock_cache_member': self._step_unlock_cache_member,
            # 优雅停止
            'stop_cache_graceful': self._step_stop_cache_graceful,
            # 磁盘容量测试
            'setup_test_disk': self._step_setup_test_disk,
            'fill_test_disk': self._step_fill_test_disk,
            'start_cache_with_options': self._step_start_cache_with_options,
            'check_cache_var': self._step_check_cache_var,
            'check_cache_log': self._step_check_cache_log,
            'cleanup_test_disk': self._step_cleanup_test_disk,
        }

    def get_testcase_dir(self) -> str:
        return "testcases/cache_node_test_cases"

    def load_test_case(self, yaml_path: str) -> TestCase:
        """加载用例后替换 cache_node 运行期占位符。"""
        test_case = super().load_test_case(yaml_path)
        replacements = self._runtime_replacements()
        test_case.desc = self._substitute_runtime_values(test_case.desc, replacements)
        test_case.steps = self._substitute_runtime_values(test_case.steps, replacements)
        test_case.metadata = self._substitute_runtime_values(test_case.metadata, replacements)
        return test_case

    def validate_cases(self, case_paths: List[str], strict_verify: bool = False) -> ValidationSummary:
        """Validate cache-node testcases locally without executing remote commands."""
        case_items = []
        for case_path in case_paths:
            try:
                test_case = self.load_test_case(case_path)
                case_items.append((case_path, test_case, None))
            except Exception as exc:
                case_items.append((case_path, None, str(exc)))

        validator = CacheNodeCaseValidator(
            handlers=self.get_step_handlers(),
            strict_verify=strict_verify,
        )
        return validator.validate_cases(case_items)

    def _runtime_replacements(self) -> Dict[str, str]:
        replacements = {
            "${cache_group}": self._get_default_cache_group(),
            "${runtime_tmp_dir}": self._runtime_tmp_dir,
        }
        if self.env and self.env.remote_caches:
            for index, cache in enumerate(self.env.remote_caches):
                conf = cache.remote_cache_conf or {}
                prefix = f"${{cache{index + 1}_"
                values = {
                    "member_id": cache.member_id or conf.get("--id", ""),
                    "id": cache.member_id or conf.get("--id", ""),
                    "listen_ip": conf.get("--listen_ip", cache.host or ""),
                    "listen_port": conf.get("--listen_port", ""),
                    "cache_dir": self._runtime_dir_value(conf.get("--cache_dir", ""), index),
                    "log_dir": self._runtime_dir_value(conf.get("--log_dir", ""), index),
                }
                for key, value in values.items():
                    replacements[f"{prefix}{key}}}"] = str(value or "")
        return replacements

    def run_test_case(self, case_path: str):
        """执行单个测试用例，并在 finally 中兜底清理 runtime 资源。"""
        self._prepare_runtime_cache_namespace(case_path)
        pre_cleanup = self._pre_test_cleanup()
        if not pre_cleanup.get('success', True):
            return self._build_cleanup_failure_result(case_path, pre_cleanup, "pre-cleanup")

        result = None
        try:
            result = super().run_test_case(case_path)
        except Exception as exc:
            logger.exception(f"Test case raised before normal result creation: {case_path}")
            result = self._build_exception_result(case_path, exc)
        finally:
            if result is None:
                result = self._build_exception_result(case_path, RuntimeError("test case did not return a result"))
            cleanup_result = self._cleanup_runtime_resources_after_case(result.success)
            self._apply_cleanup_result_to_case(result, cleanup_result)

        return result

    @staticmethod
    def _substitute_runtime_values(value: Any, replacements: Dict[str, str]) -> Any:
        if isinstance(value, str):
            for old, new in replacements.items():
                value = value.replace(old, new)
            return value
        if isinstance(value, list):
            return [CacheNodeTestExecutor._substitute_runtime_values(v, replacements) for v in value]
        if isinstance(value, dict):
            return {
                k: CacheNodeTestExecutor._substitute_runtime_values(v, replacements)
                for k, v in value.items()
            }
        return value

    @staticmethod
    def _slugify(text: str) -> str:
        slug = re.sub(r'[^A-Za-z0-9_.-]+', '-', text).strip('-')
        return slug[:64] or 'case'

    def _cache_node_group_prefix(self) -> str:
        """Return the cache-node runtime prefix scoped to the active environment."""
        env_name = str(getattr(self.env, 'name', '') or '')
        mds_addr = str(self._get_mds_addr() or '')
        if not env_name and not mds_addr:
            return CACHE_NODE_GROUP_PREFIX

        identity = f"{env_name}|{mds_addr}"
        digest = hashlib.sha1(identity.encode('utf-8')).hexdigest()[:8]
        label_source = env_name or mds_addr.split(',')[0] or 'env'
        label = self._slugify(label_source)[:32]
        return f"{CACHE_NODE_GROUP_PREFIX}-{digest}-{label}"

    @staticmethod
    def _as_bool(value: Any, default: bool = False) -> bool:
        if value is None:
            return default
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return bool(value)
        return str(value).strip().lower() not in ('0', 'false', 'no', 'off', '')

    def _get_default_cache_group(self) -> str:
        if self.runtime_cache_group:
            return self.runtime_cache_group
        if self.env and self.env.remote_caches:
            conf = self.env.remote_caches[0].remote_cache_conf or {}
            return conf.get('--group_name', '')
        return ''

    @staticmethod
    def _is_protected_group(group_name: str) -> bool:
        group_name = str(group_name or '')
        return any(group_name == protected or group_name.startswith(f"{protected}-")
                   for protected in PROTECTED_CACHE_GROUPS)

    def _ensure_original_remote_cache_state(self) -> None:
        if self._original_remote_cache_state or not self.env or not self.env.remote_caches:
            return

        for cache in self.env.remote_caches:
            self._original_remote_cache_state.append({
                'cache': cache,
                'remote_cache_conf': dict(cache.remote_cache_conf or {}),
                'remote_cache_conf_path': cache.remote_cache_conf_path,
                'member_id': cache.member_id,
            })

    def _restore_original_remote_cache_state(self) -> None:
        for item in self._original_remote_cache_state:
            cache = item['cache']
            cache.remote_cache_conf = dict(item['remote_cache_conf'])
            cache.remote_cache_conf_path = item['remote_cache_conf_path']
            cache.member_id = item['member_id']
            for attr in (
                '_cache_node_original_conf_path',
                '_cache_node_runtime_conf_path',
                '_cache_node_runtime_conf_written',
                '_cache_node_index',
            ):
                if hasattr(cache, attr):
                    delattr(cache, attr)

        self._cache_start_modes.clear()
        self._cache_start_conf_paths.clear()
        self._cache_start_args.clear()
        self._remote_cache_conf_cache.clear()
        self._remote_cache_conf_errors.clear()
        self._disk_test_resources.clear()

    def before_suite(self, case_paths=None) -> Dict[str, Any]:
        """Suite 级历史残留清理；case 级只处理当前 runtime。"""
        self._defer_mds_cleanup = True
        self._smoke_fast_cleanup = self._is_smoke_only_suite(case_paths)
        self._runtime_port_bases_in_use.clear()

        if not self.env or not self.env.remote_caches:
            return {'success': True, 'message': 'No remote caches configured'}

        group_prefix = self._cache_node_group_prefix()
        logger.info(f"[before-suite-cleanup] cleaning stale cache-node prefix={group_prefix}")
        self._kill_cache_processes_by_group_prefix(group_prefix)
        cleanup = self._cleanup_mds_cache_members(
            group_prefix=group_prefix,
            **self._suite_mds_cleanup_policy(),
        )
        cleanup['message'] = f"before-suite stale cleanup: {cleanup.get('message', '')}"
        return cleanup

    @staticmethod
    def _is_smoke_only_suite(case_paths) -> bool:
        if not case_paths:
            return False
        return all(CaseDiscovery._load_case_run_level(case_path) == 'smoke' for case_path in case_paths)

    def _suite_mds_cleanup_policy(self) -> Dict[str, Any]:
        if self._smoke_fast_cleanup:
            return {
                'wait_offline': False,
                'timeout': 10,
                'strict': False,
                'skip_active_without_wait': True,
            }
        return {
            'wait_offline': True,
            'timeout': 90,
            'strict': False,
        }

    def _prepare_runtime_cache_namespace(self, case_path: str) -> None:
        self._ensure_original_remote_cache_state()
        self._restore_original_remote_cache_state()

        case_slug = self._slugify(os.path.splitext(os.path.basename(case_path))[0])
        stamp = datetime.now().strftime("%Y%m%d%H%M%S")
        self.runtime_id = f"{stamp}-{uuid.uuid4().hex[:8]}"
        group_prefix = self._cache_node_group_prefix()
        self.runtime_cache_group = f"{group_prefix}-{self.runtime_id}-{case_slug}"
        self._runtime_tmp_dir = posixpath.join(
            self._runtime_tmp_root(),
            self.runtime_cache_group,
        )
        self._runtime_cache_groups.append(self.runtime_cache_group)

        if not self.env or not self.env.remote_caches:
            return

        runtime_port_base = self._allocate_runtime_port_base(
            self.runtime_id,
            self.env.remote_caches,
        )
        for index, cache in enumerate(self.env.remote_caches):
            conf = dict(cache.remote_cache_conf or {})
            original_conf_path = cache.remote_cache_conf_path
            cache_id = str(uuid.uuid4())

            conf['--group_name'] = self.runtime_cache_group
            conf['--id'] = cache_id
            conf['--listen_port'] = str(self._runtime_listen_port(runtime_port_base, index))

            cache.remote_cache_conf = conf
            cache.member_id = cache_id
            cache._cache_node_index = index
            cache._cache_node_original_conf_path = original_conf_path
            cache._cache_node_runtime_conf_path = posixpath.join(
                self._runtime_tmp_dir,
                f"cache{index + 1}.conf",
            )
            cache._cache_node_runtime_conf_written = False
            cache.remote_cache_conf_path = cache._cache_node_runtime_conf_path

        self._runtime_cleanup_targets[self.runtime_cache_group] = {
            'member_ids': self._runtime_cache_member_ids(),
            'endpoints': self._runtime_cache_endpoints(),
        }

        logger.info(
            f"[runtime-cache-group] case={case_slug}, group={self.runtime_cache_group}, "
            f"tmp_dir={self._runtime_tmp_dir}, endpoints={self._runtime_cache_endpoints()}"
        )

    @staticmethod
    def _runtime_port_base(runtime_id: str, cache_count: int) -> int:
        stride = max(CACHE_NODE_RUNTIME_PORT_STRIDE, int(cache_count or 1) + 8)
        port_span = CACHE_NODE_RUNTIME_PORT_END - CACHE_NODE_RUNTIME_PORT_START + 1
        bucket_count = max(1, port_span // stride)
        digest = hashlib.sha1(str(runtime_id).encode("utf-8")).hexdigest()
        bucket = int(digest[:8], 16) % bucket_count
        return CACHE_NODE_RUNTIME_PORT_START + bucket * stride

    def _runtime_tmp_root(self) -> str:
        """Return a runtime tmp root that is writable by the effective remote user."""
        run_user = str(self.run_as_user or "").strip()
        if not run_user:
            return CACHE_NODE_RUNTIME_TMP_ROOT
        safe_user = re.sub(r"[^A-Za-z0-9_.-]+", "_", run_user).strip("._-")
        if not safe_user:
            return CACHE_NODE_RUNTIME_TMP_ROOT
        return f"{CACHE_NODE_RUNTIME_TMP_ROOT}-{safe_user}"

    def _allocate_runtime_port_base(self, runtime_id: str, caches: List[RemoteCacheConfig]) -> int:
        cache_count = len(caches)
        base = self._runtime_port_base(runtime_id, cache_count)
        if command_executor.is_dry_run():
            return base

        stride = max(CACHE_NODE_RUNTIME_PORT_STRIDE, int(cache_count or 1) + 8)
        port_span = CACHE_NODE_RUNTIME_PORT_END - CACHE_NODE_RUNTIME_PORT_START + 1
        bucket_count = max(1, port_span // stride)
        start_bucket = max(0, (base - CACHE_NODE_RUNTIME_PORT_START) // stride)

        for offset in range(bucket_count):
            candidate = CACHE_NODE_RUNTIME_PORT_START + ((start_bucket + offset) % bucket_count) * stride
            if candidate in self._runtime_port_bases_in_use:
                logger.info(f"[runtime-port] base {candidate} already reserved in this suite")
                continue
            if self._runtime_ports_available(candidate, caches):
                if candidate != base:
                    logger.info(
                        f"[runtime-port] base {base} unavailable, using {candidate} "
                        f"for runtime_id={runtime_id}"
                    )
                self._runtime_port_bases_in_use.add(candidate)
                return candidate

        logger.warning(f"[runtime-port] no free runtime port bucket found, using initial base {base}")
        self._runtime_port_bases_in_use.add(base)
        return base

    def _runtime_ports_available(self, runtime_port_base: int, caches: List[RemoteCacheConfig]) -> bool:
        for index, cache in enumerate(caches):
            host = cache.host
            if not host:
                continue
            port = self._runtime_listen_port(runtime_port_base, index)
            if self._is_tcp_port_in_use(host, port):
                logger.info(f"[runtime-port] {host}:{port} is already in use")
                return False
        return True

    def _is_tcp_port_in_use(self, host: str, port: int) -> bool:
        safe_port = int(port)
        cmd = f"ss -Htan | awk '{{print $4}}' | grep -Eq '(^|:){safe_port}$'"
        rc, stdout, stderr = self.execute_command(host, cmd, timeout=10)
        if rc == 0:
            return True
        if rc == 1:
            return False
        logger.warning(
            f"[runtime-port] failed to check {host}:{safe_port} (rc={rc}): {stderr or stdout}"
        )
        return False

    def _is_listen_port_in_use(self, host: str, port: int) -> bool:
        return self._is_tcp_port_in_use(host, port)

    def _wait_for_cache_listen_port_available(
        self,
        cache: RemoteCacheConfig,
        args_dict: Dict[str, Any] = None,
        timeout: int = 15,
        interval: int = 1,
    ) -> Dict[str, Any]:
        host = cache.host
        conf = dict(cache.remote_cache_conf or {})
        if args_dict:
            conf.update(args_dict)
        listen_port = conf.get('--listen_port')
        if not host or not listen_port or command_executor.is_dry_run():
            return {'success': True, 'message': 'listen port check skipped'}

        try:
            safe_port = int(listen_port)
        except (TypeError, ValueError):
            return {'success': True, 'message': f"invalid listen port skipped: {listen_port}"}

        deadline = time.monotonic() + max(0, int(timeout))
        while True:
            if not self._is_tcp_port_in_use(host, safe_port):
                return {'success': True, 'message': f"{host}:{safe_port} is available"}
            if time.monotonic() >= deadline:
                return {
                    'success': False,
                    'message': f"listen port is still busy before start: {host}:{safe_port}",
                }
            logger.info(f"[start-cache] waiting for listen port to be free: {host}:{safe_port}")
            time.sleep(interval)

    @staticmethod
    def _runtime_listen_port(runtime_port_base: int, index: int) -> int:
        return int(runtime_port_base) + int(index)

    def _apply_runtime_dir(self, conf: Dict[str, Any], key: str, index: int) -> None:
        base_dir = str(conf.get(key, '') or '').rstrip('/')
        if not base_dir:
            return
        conf[key] = posixpath.join(base_dir, self.runtime_cache_group, f"cache{index + 1}")

    def _runtime_cache_index(self, cache_name: str, cache: RemoteCacheConfig) -> int:
        if hasattr(cache, '_cache_node_index'):
            return int(getattr(cache, '_cache_node_index'))
        if cache_name and str(cache_name).startswith('cache'):
            try:
                return max(0, int(str(cache_name)[5:]) - 1)
            except ValueError:
                return 0
        return 0

    def _runtime_dir_value(self, value: Any, index: int) -> Any:
        base_dir = str(value or '').rstrip('/')
        if not base_dir or not self.runtime_cache_group:
            return value
        marker = f"/{self.runtime_cache_group}/"
        if marker in f"{base_dir}/":
            return base_dir
        return posixpath.join(base_dir, self.runtime_cache_group, f"cache{index + 1}")

    def _build_cleanup_failure_result(self, case_path: str, cleanup_result: Dict[str, Any], phase: str) -> TestResult:
        result = TestResult(
            case_name=os.path.splitext(os.path.basename(case_path))[0],
            case_path=case_path,
            start_time=datetime.now(),
            end_time=datetime.now(),
            success=False,
            error_message=f"{phase} failed: {cleanup_result.get('message', '')}",
        )
        result.duration = 0.0
        return result

    def _build_exception_result(self, case_path: str, exc: Exception) -> TestResult:
        now = datetime.now()
        result = TestResult(
            case_name=os.path.splitext(os.path.basename(case_path))[0],
            case_path=case_path,
            start_time=now,
            end_time=now,
            success=False,
            error_message=f"test case exception: {exc}",
        )
        result.duration = 0.0
        return result

    def _pre_test_cleanup(self) -> Dict[str, Any]:
        """清理 cache_node 专属残留，不触碰客户端固定缓存组。"""
        if not self.env or not self.env.remote_caches:
            return {'success': True, 'message': 'No remote caches configured'}

        if self._defer_mds_cleanup:
            return {'success': True, 'message': 'Stale cache-node cleanup handled by before_suite'}

        group_prefix = self._cache_node_group_prefix()
        self._kill_cache_processes_by_group_prefix(group_prefix)
        for cache in self.env.remote_caches:
            try:
                kill_cmd = self._build_cache_kill_cmd(cache)
            except ValueError as exc:
                logger.warning(f"[pre-cleanup] skip precise kill: {exc}")
                continue
            logger.info(f"[pre-cleanup] killing runtime dingo-cache on {cache.host}")
            self.execute_command(cache.host, kill_cmd)

        time.sleep(3)
        return self._cleanup_mds_cache_members(
            group_prefix=group_prefix,
            target_endpoints=self._runtime_cache_endpoints(),
            wait_offline=True,
            timeout=90,
            strict=False,
        )

    def _stop_runtime_cache_processes(self, phase: str = "cleanup") -> Dict[str, Any]:
        if not self.env or not self.env.remote_caches:
            return {'success': True, 'message': 'No remote caches configured'}

        errors = []
        for cache in self.env.remote_caches:
            try:
                kill_cmd = self._build_cache_kill_cmd(cache)
            except ValueError as exc:
                logger.warning(f"[{phase}] skip precise kill: {exc}")
                continue
            logger.info(f"[{phase}] killing dingo-cache on {cache.host}")
            rc, stdout, stderr = self.execute_command(cache.host, kill_cmd)
            if rc != 0:
                errors.append(f"{cache.host}: {stderr or stdout}")

        if errors:
            return {'success': False, 'message': '; '.join(errors)}
        return {'success': True, 'message': 'Runtime cache processes stopped'}

    def _cleanup_current_runtime_mds_members(
        self,
        strict: bool = True,
        wait_offline: bool = True,
        timeout: int = 120,
        settle_seconds: float = 3,
        skip_active_without_wait: bool = False,
    ) -> Dict[str, Any]:
        if not self.env or not self.env.remote_caches:
            return {'success': True, 'message': 'No remote caches configured'}

        if settle_seconds > 0:
            time.sleep(settle_seconds)
        return self._cleanup_mds_cache_members(
            group_name=self.runtime_cache_group,
            target_member_ids=self._runtime_cache_member_ids(),
            target_endpoints=self._runtime_cache_endpoints(),
            wait_offline=wait_offline,
            timeout=timeout,
            strict=strict,
            skip_active_without_wait=skip_active_without_wait,
        )

    def _cleanup_runtime_tmp_dir(self) -> Dict[str, Any]:
        if not self.env or not self.env.remote_caches or not self._runtime_tmp_dir:
            return {'success': True, 'message': 'No runtime tmp dir configured'}

        errors = []
        for host in sorted({cache.host for cache in self.env.remote_caches if cache.host}):
            cmd = f"rm -rf {shlex.quote(self._runtime_tmp_dir)} 2>/dev/null || true"
            rc, stdout, stderr = self.execute_command(host, cmd, timeout=30)
            if rc != 0:
                errors.append(f"{host}: {stderr or stdout}")

        if errors:
            return {'success': False, 'message': '; '.join(errors)}
        return {'success': True, 'message': f"Runtime tmp dir removed: {self._runtime_tmp_dir}"}

    def _combine_cleanup_results(self, cleanup_results: List[Tuple[str, Dict[str, Any]]]) -> Dict[str, Any]:
        errors = []
        messages = []
        outputs = []
        for label, cleanup_result in cleanup_results:
            message = cleanup_result.get('message', '')
            if message:
                messages.append(f"{label}: {message}")
            output = cleanup_result.get('output', '')
            if output:
                outputs.append(f"[{label}]\n{output}")
            if not cleanup_result.get('success', True):
                errors.append(f"{label}: {message or 'failed'}")

        return {
            'success': not errors,
            'message': '; '.join(errors or messages),
            'output': '\n'.join(outputs),
        }

    def _cleanup_runtime_resources_after_case(self, case_succeeded: bool) -> Dict[str, Any]:
        """用例级兜底清理；失败现场可保留日志，但 MDS member 默认必须删除。"""
        cleanup_results = []
        cleanup_results.append((
            'process-cleanup',
            self._stop_runtime_cache_processes(phase='final-cleanup'),
        ))

        cleanup_mds = case_succeeded or not self.preserve_mds_members_on_failure
        if cleanup_mds:
            if self._defer_mds_cleanup:
                cleanup_results.append((
                    'mds-member-fast-cleanup',
                    self._cleanup_current_runtime_mds_members(
                        strict=False,
                        wait_offline=False,
                        timeout=10,
                        settle_seconds=0,
                        skip_active_without_wait=True,
                    ),
                ))
            else:
                cleanup_results.append((
                    'mds-member-cleanup',
                    self._cleanup_current_runtime_mds_members(strict=True),
                ))
        else:
            cleanup_results.append((
                'mds-member-cleanup',
                {'success': True, 'message': 'Skipped by preserve_mds_members_on_failure'},
            ))

        cleanup_results.append((
            'disk-cleanup',
            self._cleanup_disk_test_resources(),
        ))

        if case_succeeded or not self.preserve_failure_artifacts:
            cleanup_results.append((
                'runtime-tmp-cleanup',
                self._cleanup_runtime_tmp_dir(),
            ))
        else:
            logger.info(f"[final-cleanup] preserving failure artifacts under {self._runtime_tmp_dir}")
            cleanup_results.append((
                'runtime-tmp-cleanup',
                {'success': True, 'message': f"Failure artifacts preserved: {self._runtime_tmp_dir}"},
            ))

        return self._combine_cleanup_results(cleanup_results)

    @staticmethod
    def _apply_cleanup_result_to_case(result: TestResult, cleanup_result: Dict[str, Any]) -> None:
        if cleanup_result.get('success', True):
            return

        message = cleanup_result.get('message', 'unknown cleanup error')
        if result.success:
            result.success = False
            result.error_message = f"cleanup failed: {message}"
        elif result.error_message:
            result.error_message = f"{result.error_message}; cleanup failed: {message}"
        else:
            result.error_message = f"cleanup failed: {message}"
        logger.error(f"[final-cleanup] {message}")

    def _post_test_cleanup(self) -> Dict[str, Any]:
        """兼容旧调用：清理当前 runtime group 的进程、MDS member、磁盘和临时目录。"""
        return self._cleanup_runtime_resources_after_case(case_succeeded=True)

    def _original_remote_cache_effective_conf(self, item: Dict[str, Any]) -> Dict[str, Any]:
        cache = item['cache']
        conf_path = item.get('remote_cache_conf_path') or ''
        conf = self._read_remote_cache_conf(cache, conf_path) if conf_path else {}
        conf.update(item.get('remote_cache_conf') or {})
        return conf

    def _original_remote_cache_group(self) -> Dict[str, Any]:
        self._ensure_original_remote_cache_state()
        if not self._original_remote_cache_state:
            return {'success': True, 'group_name': '', 'message': 'No remote caches configured'}

        groups = []
        details = []
        for index, item in enumerate(self._original_remote_cache_state, 1):
            cache = item['cache']
            conf = self._original_remote_cache_effective_conf(item)
            group = str(conf.get('--group_name') or conf.get('group_name') or '').strip()
            details.append(
                f"cache{index}@{cache.host}: group={group or '<empty>'}, "
                f"conf_path={item.get('remote_cache_conf_path') or '<none>'}"
            )
            if group:
                groups.append(group)

        unique_groups = sorted(set(groups))
        if len(unique_groups) != 1:
            return {
                'success': False,
                'message': f"Original remote cache group is not unique: {', '.join(unique_groups) or '<none>'}",
                'output': '\n'.join(details),
            }
        return {
            'success': True,
            'group_name': unique_groups[0],
            'output': '\n'.join(details),
        }

    def _original_remote_cache_expected_members(self, group_name: str) -> List[Dict[str, str]]:
        expected = []
        self._ensure_original_remote_cache_state()
        for index, item in enumerate(self._original_remote_cache_state, 1):
            cache = item['cache']
            conf = self._original_remote_cache_effective_conf(item)
            expected.append({
                'cache_name': f'cache{index}',
                'member_id': str(item.get('member_id') or conf.get('--id') or ''),
                'listen_ip': str(conf.get('--listen_ip') or cache.host or ''),
                'listen_port': str(conf.get('--listen_port') or ''),
                'group_name': group_name,
            })
        return expected

    @staticmethod
    def _find_expected_original_cache_member(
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

    @staticmethod
    def _cache_member_weight_int(member: Dict[str, Any]) -> Optional[int]:
        try:
            return int(member.get('weight'))
        except (TypeError, ValueError):
            return None

    def _verify_original_remote_cache_health(self, timeout: int = 60) -> Dict[str, Any]:
        group_result = self._original_remote_cache_group()
        if not group_result.get('success', True):
            return group_result

        group_name = group_result.get('group_name', '')
        if not group_name:
            return {'success': True, 'message': group_result.get('message', 'No remote cache group configured')}

        expected_members = self._original_remote_cache_expected_members(group_name)
        deadline = time.time() + max(1, int(timeout))
        last_output = group_result.get('output', '')
        last_message = ''

        while True:
            error, members, output = self._list_cache_members_raw()
            last_output = f"{group_result.get('output', '')}\n{output}"
            if error:
                last_message = error
            else:
                group_members = [m for m in members if m.get('group_name') == group_name]
                problems = []
                lines = [
                    f"group={group_name}",
                    f"expected_members={len(expected_members)} actual_members={len(group_members)}",
                ]

                if len(group_members) != len(expected_members):
                    problems.append(f"member count mismatch: expected={len(expected_members)} actual={len(group_members)}")

                for expected in expected_members:
                    member = self._find_expected_original_cache_member(group_members, expected)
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
                    if weight is not None and weight <= 0:
                        problems.append(f"{label} has non-positive weight: {weight}")

                if not problems:
                    return {
                        'success': True,
                        'message': 'Original remote cache health check passed',
                        'command': self.last_command,
                        'output': f"{last_output}\n" + '\n'.join(lines),
                    }
                last_message = '; '.join(problems)
                last_output = f"{last_output}\n" + '\n'.join(lines)

            if time.time() >= deadline:
                return {
                    'success': False,
                    'message': 'Original remote cache health check failed: ' + last_message,
                    'command': self.last_command,
                    'output': last_output,
                }
            logger.info(f"[after-suite-health] remote cache not healthy yet: {last_message}")
            time.sleep(5)

    def after_suite(self, suite_result=None) -> Dict[str, Any]:
        """套件结束时再清理本进程创建过的 cache-node runtime group。"""
        cleanup_results = []
        try:
            for group_name in sorted(set(self._runtime_cache_groups)):
                if not group_name or self._is_protected_group(group_name):
                    continue
                target = self._runtime_cleanup_targets.get(group_name, {})
                self._kill_cache_processes_by_group_prefix(group_name)
                cleanup_results.append((
                    group_name,
                    self._cleanup_mds_cache_members(
                        group_name=group_name,
                        target_member_ids=target.get('member_ids', []),
                        target_endpoints=target.get('endpoints', []),
                        **self._suite_mds_cleanup_policy(),
                    ),
                ))

            if not cleanup_results:
                cleanup_result = {'success': True, 'message': 'No cache-node runtime groups recorded'}
            else:
                cleanup_result = self._combine_cleanup_results(cleanup_results)
                if not cleanup_result.get('success', True):
                    logger.warning(f"[after-suite-cleanup] {cleanup_result.get('message', '')}")

            self._restore_original_remote_cache_state()
            health_result = self._verify_original_remote_cache_health(timeout=60)
            return self._combine_cleanup_results([
                ('runtime-cleanup', cleanup_result),
                ('remote-cache-health', health_result),
            ])
        finally:
            self._defer_mds_cleanup = False
            self._restore_original_remote_cache_state()

    def _runtime_cache_member_ids(self) -> List[str]:
        if not self.env or not self.env.remote_caches:
            return []
        ids = []
        for cache in self.env.remote_caches:
            member_id = str(cache.member_id or (cache.remote_cache_conf or {}).get('--id', '') or '')
            if member_id:
                ids.append(member_id)
        return ids

    def _runtime_cache_endpoints(self) -> List[Tuple[str, str]]:
        if not self.env or not self.env.remote_caches:
            return []
        endpoints = []
        for cache in self.env.remote_caches:
            conf = cache.remote_cache_conf or {}
            ip = str(conf.get('--listen_ip', cache.host) or '')
            port = str(conf.get('--listen_port', '') or '')
            if ip and port:
                endpoints.append((ip, port))
        return endpoints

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

    def _get_dingo_tool(self, cache: RemoteCacheConfig) -> str:
        return cache.dingo_tool_path or self.dingo_tool_path

    @staticmethod
    def _cache_key(cache_name: str, cache: RemoteCacheConfig) -> str:
        if cache_name:
            return cache_name
        return f"{cache.host}:{cache.remote_cache_conf_path or id(cache)}"

    @staticmethod
    def _normalize_cache_conf_key(key: Any) -> str:
        key = str(key).strip().strip('"\'').rstrip(':')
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

    def _read_remote_cache_conf(self, cache: RemoteCacheConfig, conf_path: str) -> Dict[str, Any]:
        """从缓存节点读取 remote_cache_conf_path 并解析，结果按 host/path 缓存。"""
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

    def _build_runtime_cache_conf(
        self,
        cache_name: str,
        cache: RemoteCacheConfig,
        overrides: Dict[str, Any] = None,
    ) -> Dict[str, Any]:
        """构建 cache_node 用例的最终启动配置，conf/args 模式共用。"""
        original_path = getattr(cache, '_cache_node_original_conf_path', '') or ''
        original_conf = self._read_remote_cache_conf(cache, original_path) if original_path else {}

        merged = dict(original_conf)
        merged.update(self._normalize_args_dict(cache.remote_cache_conf or {}))
        if overrides:
            merged.update(self._normalize_args_dict(overrides))

        if self.runtime_cache_group:
            index = self._runtime_cache_index(cache_name, cache)
            merged['--group_name'] = self.runtime_cache_group
            merged['--id'] = str(cache.member_id or merged.get('--id') or uuid.uuid4())
            if not cache.member_id:
                cache.member_id = merged['--id']
            if '--listen_port' not in merged or not merged.get('--listen_port'):
                merged['--listen_port'] = str(9300 + index)
            merged.setdefault('--listen_ip', cache.host)
            if self.env and self.env.mds_addr:
                merged.setdefault('--mds_addrs', self.env.mds_addr)
            for key in ('--cache_dir', '--log_dir'):
                if merged.get(key):
                    merged[key] = self._runtime_dir_value(merged[key], index)

        return merged

    def _remember_cache_start(
        self,
        cache_name: str,
        cache: RemoteCacheConfig,
        mode: str,
        conf_path: str = '',
        args_dict: Dict[str, Any] = None,
    ) -> None:
        cache_key = self._cache_key(cache_name, cache)
        self._cache_start_modes[cache_key] = mode
        if conf_path:
            self._cache_start_conf_paths[cache_key] = conf_path
        if mode == 'args':
            self._cache_start_args[cache_key] = dict(args_dict or {})

    def _get_effective_remote_cache_conf(
        self,
        cache_name: str,
        cache: RemoteCacheConfig,
        params: Dict[str, Any] = None,
    ) -> Dict[str, Any]:
        """按启动方式获取 cache 有效配置。

        conf 启动读取 remote_cache_conf_path；args 启动读取启动参数或 YAML 中 remote_cache_conf。
        """
        params = params or {}
        cache_key = self._cache_key(cache_name, cache)
        mode = str(params.get('mode') or self._cache_start_modes.get(cache_key) or '').lower()
        if not mode:
            mode = 'conf' if cache.remote_cache_conf_path else 'args'

        if mode == 'args':
            if params.get('args'):
                return self._build_runtime_cache_conf(cache_name, cache, params.get('args') or {})
            if self._cache_start_args.get(cache_key):
                return self._normalize_args_dict(self._cache_start_args[cache_key])
            return self._build_runtime_cache_conf(cache_name, cache)

        conf_path = params.get('conf_file') or self._cache_start_conf_paths.get(cache_key) or cache.remote_cache_conf_path
        file_conf = self._read_remote_cache_conf(cache, conf_path) if conf_path else {}
        if file_conf:
            return file_conf

        return self._normalize_args_dict(cache.remote_cache_conf or {})

    def _member_id_required_message(self, cache_name: str, cache: RemoteCacheConfig, params: Dict[str, Any]) -> str:
        cache_key = self._cache_key(cache_name, cache)
        mode = params.get('mode') or self._cache_start_modes.get(cache_key) or ('conf' if cache.remote_cache_conf_path else 'args')
        conf_path = params.get('conf_file') or self._cache_start_conf_paths.get(cache_key) or cache.remote_cache_conf_path
        detail = f"member_id is required (cache={cache_name}, mode={mode}, conf_path={conf_path})"
        error = self._remote_cache_conf_errors.get((cache.host, conf_path))
        return f"{detail}; {error}" if error else detail

    @staticmethod
    def _build_cache_grep_filter(cache: RemoteCacheConfig) -> str:
        """构建精确匹配该缓存节点进程的 grep -E 模式（同时覆盖 conf 和 args 两种启动方式）

        conf 启动命令行: dingo-cache --conf /path/to/dingo-cache.conf true
        args 启动命令行: dingo-cache --id=xxx --listen_ip=10.220.32.40 ... true

        策略：收集 conf_path 和 unique arg，用 | 组合成 grep -E 正则，匹配任一即命中。
        """
        patterns = []

        # 优先用 --id（UUID，最唯一）
        conf = cache.remote_cache_conf or {}
        cache_id = conf.get('--id')
        if cache_id:
            patterns.append(str(cache_id))

        group_name = conf.get('--group_name')
        if group_name and str(group_name).startswith(CACHE_NODE_GROUP_PREFIX):
            patterns.append(str(group_name))

        if cache.remote_cache_conf_path and str(cache.remote_cache_conf_path).startswith(CACHE_NODE_RUNTIME_TMP_ROOT):
            patterns.append(str(cache.remote_cache_conf_path))

        # 用 conf 文件名（不含路径，因为进程命令行可能只显示相对文件名）
        if cache.remote_cache_conf_path:
            import os as _os
            conf_basename = _os.path.basename(cache.remote_cache_conf_path)
            patterns.append(conf_basename)

        # 兜底用 listen_ip 或 listen_port
        if not patterns:
            for key in ('--listen_ip', '--listen_port'):
                val = conf.get(key)
                if val:
                    patterns.append(str(val))
                    break

        if not patterns:
            return ""

        # 单个 pattern 直接返回，多个用 | 拼接供 grep -E 使用
        if len(patterns) == 1:
            return patterns[0]
        return '|'.join(patterns)

    def _build_cache_ps_cmd(self, cache: RemoteCacheConfig) -> str:
        """构建查找该缓存节点进程的 ps 命令（限定执行用户，避免匹配其他用户进程）"""
        grep_filter = self._build_cache_grep_filter(cache)
        if not grep_filter:
            raise ValueError("refusing to match dingo-cache without a unique cache filter")
        grep_flag = "-E" if '|' in grep_filter else ""
        process_user = self.ssh_user or self.run_as_user
        user_opt = f"-u {process_user} " if process_user else ""
        return f"ps {user_opt}-f | grep '/dingo-cache' | grep {grep_flag} '{grep_filter}' | grep -v grep"

    def _build_cache_kill_cmd(self, cache: RemoteCacheConfig, signal: str = '-9') -> str:
        """构建 kill 该缓存节点进程的命令（限定执行用户）"""
        grep_filter = self._build_cache_grep_filter(cache)
        if not grep_filter:
            raise ValueError("refusing to kill dingo-cache without a unique cache filter")
        grep_flag = "-E" if '|' in grep_filter else ""
        process_user = self.ssh_user or self.run_as_user
        user_opt = f"-u {process_user} " if process_user else ""
        return (
            f"ps {user_opt}-f | grep '/dingo-cache' | grep {grep_flag} '{grep_filter}' | grep -v grep "
            f"| awk '{{print $2}}' | xargs -r kill {signal} 2>/dev/null || true"
        )

    def _candidate_grep_patterns(self, conf: Dict[str, Any], conf_path: str = '') -> List[str]:
        """Build precise process match patterns for a negative-start candidate.

        Runtime group is intentionally not used when a more unique id/path/endpoint
        is available, because multiple cache processes in the same case share it.
        """
        cache_id = str(conf.get('--id', '') or '')
        if cache_id:
            return [cache_id]

        if conf_path:
            return [conf_path]

        patterns = []
        listen_ip = str(conf.get('--listen_ip', '') or '')
        listen_port = str(conf.get('--listen_port', '') or '')
        if listen_ip:
            patterns.append(listen_ip)
        if listen_port:
            patterns.append(listen_port)

        if patterns:
            return patterns

        group_name = str(conf.get('--group_name', '') or '')
        return [group_name] if group_name else []

    def _build_candidate_ps_cmd(self, conf: Dict[str, Any], conf_path: str = '') -> str:
        patterns = self._candidate_grep_patterns(conf, conf_path)
        if not patterns:
            raise ValueError("refusing to match dingo-cache candidate without a unique filter")

        process_user = self.ssh_user or self.run_as_user
        user_opt = f"-u {process_user} " if process_user else ""
        cmd = f"ps {user_opt}-f | grep '/dingo-cache'"
        for pattern in patterns:
            cmd += f" | grep -F -- {shlex.quote(str(pattern))}"
        return cmd + " | grep -v grep"

    def _build_candidate_kill_cmd(self, conf: Dict[str, Any], conf_path: str = '', signal: str = '-9') -> str:
        ps_cmd = self._build_candidate_ps_cmd(conf, conf_path)
        return f"{ps_cmd} | awk '{{print $2}}' | xargs -r kill {signal} 2>/dev/null || true"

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

    def _normalize_args_dict(self, args: Dict[str, Any]) -> Dict[str, Any]:
        normalized = {}
        for key, value in (args or {}).items():
            normalized_key = self._normalize_cache_conf_key(key)
            if normalized_key:
                normalized[normalized_key] = self._normalize_cache_conf_value(value)
        return normalized

    def _negative_start_candidate_conf(
        self,
        cache_name: str,
        cache: RemoteCacheConfig,
        params: Dict[str, Any],
    ) -> Dict[str, Any]:
        if self._as_bool(params.get('raw_args'), False):
            conf = self._normalize_args_dict(params.get('args') or {})
        else:
            conf = self._build_runtime_cache_conf(cache_name, cache)
            conf.update(self._normalize_args_dict(params.get('args') or {}))

        conf.update(self._normalize_args_dict(params.get('override_args') or {}))

        # Deletions must run last so runtime defaults cannot silently re-add a
        # parameter that the negative testcase is intentionally removing.
        remove_args = params.get('remove_args') or []
        if isinstance(remove_args, str):
            remove_args = [remove_args]
        for key in remove_args:
            normalized_key = self._normalize_cache_conf_key(key)
            if normalized_key:
                conf.pop(normalized_key, None)
        return conf

    @staticmethod
    def _build_args_str(args_dict: dict, keep_empty_values: bool = False) -> str:
        """将参数字典拼接为命令行字符串（key=value 格式），跳过值为 None 的项"""
        parts = []
        for k, v in args_dict.items():
            formatted = CacheNodeTestExecutor._format_arg_value(v)
            if formatted:
                parts.append(f'{k}={shlex.quote(formatted)}')
            elif keep_empty_values and v == "":
                parts.append(f'{k}=')
            else:
                parts.append(str(k))
        return ' '.join(parts)

    def _runtime_conf_content(self, cache_name: str, cache: RemoteCacheConfig) -> Tuple[str, Dict[str, Any]]:
        merged = self._build_runtime_cache_conf(cache_name, cache)
        lines = []
        for key in sorted(merged):
            value = self._format_arg_value(merged[key])
            if value:
                lines.append(f"{key}={value}")
            else:
                lines.append(str(key))
        return '\n'.join(lines) + '\n', merged

    def _ensure_runtime_cache_conf(self, cache_name: str, cache: RemoteCacheConfig) -> Tuple[bool, str]:
        """为 cache_node 动态组生成远端临时 conf 文件。"""
        runtime_path = getattr(cache, '_cache_node_runtime_conf_path', '')
        if not self.runtime_cache_group or not runtime_path:
            return True, cache.remote_cache_conf_path
        if getattr(cache, '_cache_node_runtime_conf_written', False):
            return True, runtime_path

        content, conf = self._runtime_conf_content(cache_name, cache)
        dirs = [posixpath.dirname(runtime_path)]
        for key in ('--cache_dir', '--log_dir'):
            value = conf.get(key)
            if value:
                dirs.append(str(value))
        mkdir_cmd = "mkdir -p " + " ".join(shlex.quote(path) for path in dirs if path)
        write_cmd = f"printf %s {shlex.quote(content)} > {shlex.quote(runtime_path)}"
        cmd = f"{mkdir_cmd} && {write_cmd}"

        logger.info(f"[runtime-conf] writing {cache_name} conf on {cache.host}: {runtime_path}")
        rc, stdout, stderr = self.execute_command(cache.host, cmd, timeout=30)
        if rc != 0:
            return False, f"Failed to write runtime cache conf {runtime_path}: {stderr or stdout}"

        self._remote_cache_conf_cache[(cache.host, runtime_path)] = dict(conf)
        cache._cache_node_runtime_conf_written = True
        return True, runtime_path

    @allure.step("启动缓存节点")
    def _step_start_cache(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """统一缓存节点启动入口，通过 mode 区分启动方式

        参数:
            cache:      缓存节点名称，如 cache1，默认 cache1
            mode:       启动方式，conf（默认）/ args
            daemonize:  是否后台运行，默认 true

            mode=conf 专用：
                conf_file:  配置文件路径（优先使用此参数，否则取 env 中 remote_cache_conf_path）

            mode=args 专用：
                args:       参数字典 {--flag: value}；不指定则使用 env remote_cache_conf
        """
        cache_name = params.get('cache', 'cache1')
        cache = self._get_cache_by_name(cache_name)
        if not cache:
            return {'success': False, 'message': f"Cache '{cache_name}' not found in env config"}

        host = cache.host
        dingo_tool = self._get_dingo_tool(cache)
        daemonize = str(params.get('daemonize', True)).lower()
        mode = params.get('mode', 'conf')
        conf_file = ''
        args_dict = {}

        if mode == 'conf':
            conf_file = params.get('conf_file') or cache.remote_cache_conf_path
            if not conf_file:
                return {'success': False, 'message': "conf_file is required for mode=conf"}
            if conf_file == cache.remote_cache_conf_path:
                ok, message_or_path = self._ensure_runtime_cache_conf(cache_name, cache)
                if not ok:
                    return {'success': False, 'message': message_or_path}
                conf_file = message_or_path
            cmd = f"{dingo_tool} cache start --conf {conf_file} --daemonize {daemonize}"

        elif mode == 'args':
            args_dict = self._build_runtime_cache_conf(cache_name, cache, params.get('args') or {})
            args_str = self._build_args_str(args_dict)
            cmd = f"{dingo_tool} cache start {args_str} --daemonize {daemonize}"

        else:
            return {'success': False, 'message': f"Unknown mode: {mode}. Use conf / args"}

        port_wait = self._wait_for_cache_listen_port_available(cache, args_dict=args_dict)
        if not port_wait.get('success', True):
            return {
                'success': False,
                'message': port_wait.get('message', 'listen port is busy before start'),
                'command': cmd,
            }

        self.last_command = cmd
        logger.info(f"Starting cache on {host}: {cmd}")
        rc, stdout, stderr = self.execute_command(host, cmd)
        log_command(logger, cmd, f"rc={rc}, stdout={stdout}, stderr={stderr}")

        if rc != 0:
            return {
                'success': False,
                'message': f"Cache start command failed (rc={rc}): {stderr}",
                'command': cmd,
                'output': stdout + stderr,
            }

        # 等待进程启动后验证（轮询最多 5 次，每次间隔 2 秒）
        try:
            check_cmd = self._build_cache_ps_cmd(cache)
        except ValueError as exc:
            return {'success': False, 'message': str(exc), 'command': cmd, 'output': stdout + stderr}
        for attempt in range(5):
            time.sleep(2)
            rc2, stdout2, _ = self.execute_command(host, check_cmd)
            if rc2 == 0 and stdout2.strip():
                logger.info(f"Cache started successfully on {host} (attempt {attempt + 1}): {stdout2.strip()}")
                break
        else:
            return {
                'success': False,
                'message': "Cache process not found after start command",
                'command': cmd,
                'output': stdout + stderr,
            }

        self._remember_cache_start(cache_name, cache, mode, conf_file, args_dict)
        return {
            'success': True,
            'message': 'Cache started successfully',
            'command': cmd,
            'output': stdout2,
        }

    @allure.step("启动缓存节点预期失败")
    def _step_start_cache_expect_fail(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """启动缓存节点负向测试入口。

        该步骤基于 cache_node runtime 隔离配置生成一份有效参数，再应用
        override_args/remove_args 做异常变体。启动失败、启动后快速退出均视为
        符合预期；若进程持续运行或 MDS 注册了不应存在的 member，则判失败。
        """
        verify = verify or {}
        cache_name = params.get('cache', 'cache1')
        cache = self._get_cache_by_name(cache_name)
        if not cache:
            return {'success': False, 'message': f"Cache '{cache_name}' not found in env config"}

        mode = str(params.get('mode', 'args')).lower()
        if mode != 'args':
            return {'success': False, 'message': "start_cache_expect_fail currently supports mode=args"}

        host = cache.host
        dingo_tool = self._get_dingo_tool(cache)
        daemonize = str(params.get('daemonize', True)).lower()
        timeout = int(params.get('timeout', 30))
        grace_seconds = float(params.get('post_start_wait_s', 2))

        candidate_conf = self._negative_start_candidate_conf(cache_name, cache, params)
        args_str = self._build_args_str(candidate_conf, keep_empty_values=True)
        cmd = f"{dingo_tool} cache start {args_str} --daemonize {daemonize}"
        self.last_command = cmd

        output_parts = []
        restore_permission_paths = []
        prepare_result = self._prepare_negative_cache_dir(host, candidate_conf, params)
        if not prepare_result.get('success', True):
            return prepare_result
        restore_permission_paths.extend(prepare_result.get('restore_paths', []))
        if prepare_result.get('output'):
            output_parts.append(prepare_result['output'])

        start_epoch = 0
        if verify.get('failure_reason_contains_any'):
            start_epoch, epoch_output = self._negative_start_remote_epoch(host)
            output_parts.append(epoch_output)

        logger.info(f"[start-cache-expect-fail] {host}: {cmd}")
        rc, stdout, stderr = self.execute_command(host, cmd, timeout=timeout)
        output_parts.append(f"$ {cmd}\n{stdout}{stderr}")

        if grace_seconds > 0:
            time.sleep(grace_seconds)

        process_running = False
        ps_cmd = ''
        try:
            ps_cmd = self._build_candidate_ps_cmd(candidate_conf)
            ps_rc, ps_stdout, ps_stderr = self.execute_command(host, ps_cmd, timeout=10)
            process_running = ps_rc == 0 and bool(ps_stdout.strip())
            output_parts.append(f"$ {ps_cmd}\n{ps_stdout}{ps_stderr}")
        except ValueError as exc:
            if self._as_bool(verify.get('process_not_running'), True):
                output_parts.append(str(exc))
                return {
                    'success': False,
                    'message': str(exc),
                    'command': cmd,
                    'output': '\n'.join(output_parts),
                }

        failures = []
        expect_process_not_running = self._as_bool(verify.get('process_not_running'), True)
        if expect_process_not_running and rc == 0 and process_running:
            failures.append("cache start unexpectedly succeeded and process is still running")
        if expect_process_not_running and process_running:
            failures.append("candidate dingo-cache process is still running")

        member_error, members, member_output = self._list_cache_members_raw()
        output_parts.append(member_output)
        if member_error:
            failures.append(member_error)
        else:
            self._verify_negative_candidate_members(candidate_conf, members, verify, failures)

        self._verify_negative_start_output(stdout + stderr, verify, failures)
        self._verify_negative_failure_reason(
            host,
            candidate_conf,
            stdout + stderr,
            verify,
            start_epoch,
            output_parts,
            failures,
        )

        if process_running:
            try:
                kill_cmd = self._build_candidate_kill_cmd(candidate_conf)
                kill_rc, kill_stdout, kill_stderr = self.execute_command(host, kill_cmd, timeout=30)
                output_parts.append(f"$ {kill_cmd}\n{kill_stdout}{kill_stderr}")
                if kill_rc != 0:
                    failures.append(f"failed to kill unexpected candidate process: {kill_stderr or kill_stdout}")
            except ValueError as exc:
                failures.append(str(exc))

        cleanup_result = self._cleanup_unexpected_negative_candidate(candidate_conf, members if not member_error else [])
        if cleanup_result.get('output'):
            output_parts.append(cleanup_result['output'])
        if not cleanup_result.get('success', True):
            failures.append(cleanup_result.get('message', 'negative candidate cleanup failed'))

        for path in restore_permission_paths:
            restore_cmd = f"chmod u+rwx {shlex.quote(path)} 2>/dev/null || true"
            restore_rc, restore_out, restore_err = self.execute_command(host, restore_cmd, timeout=30)
            output_parts.append(f"$ {restore_cmd}\n{restore_out}{restore_err}")
            if restore_rc != 0:
                failures.append(f"failed to restore cache_dir permission: {path}")

        if failures:
            return {
                'success': False,
                'message': '; '.join(failures),
                'command': cmd,
                'output': '\n'.join(output_parts),
            }

        reason = f"rc={rc}" if rc != 0 else "process exited after start"
        return {
            'success': True,
            'message': f"Cache start failed as expected ({reason})",
            'command': cmd,
            'output': '\n'.join(output_parts),
        }

    def _prepare_negative_cache_dir(
        self,
        host: str,
        candidate_conf: Dict[str, Any],
        params: Dict[str, Any],
    ) -> Dict[str, Any]:
        prepare = params.get('prepare_cache_dir')
        if not prepare:
            return {'success': True, 'restore_paths': []}
        if prepare is True:
            prepare = {}
        if not isinstance(prepare, dict):
            return {'success': False, 'message': "prepare_cache_dir must be a map or true"}

        cache_dir = str(prepare.get('path') or candidate_conf.get('--cache_dir') or '')
        if not cache_dir:
            return {'success': False, 'message': "cache_dir is required for prepare_cache_dir"}
        mode = str(prepare.get('mode', '000'))
        path_type = str(prepare.get('type') or prepare.get('kind') or 'directory').lower()
        clean = self._as_bool(prepare.get('clean'), True)
        clean_prefix = f"rm -rf {shlex.quote(cache_dir)} && " if clean else ""
        if path_type in ('dir', 'directory'):
            cmd = f"{clean_prefix}mkdir -p {shlex.quote(cache_dir)} && chmod {shlex.quote(mode)} {shlex.quote(cache_dir)}"
        elif path_type == 'file':
            parent_dir = posixpath.dirname(cache_dir) or '.'
            cmd = (
                f"{clean_prefix}mkdir -p {shlex.quote(parent_dir)} && "
                f": > {shlex.quote(cache_dir)} && chmod {shlex.quote(mode)} {shlex.quote(cache_dir)}"
            )
        else:
            return {'success': False, 'message': f"unsupported prepare_cache_dir type: {path_type}"}
        rc, stdout, stderr = self.execute_command(host, cmd, timeout=30)
        if rc != 0:
            return {
                'success': False,
                'message': f"failed to prepare cache_dir {cache_dir}: {stderr or stdout}",
                'command': cmd,
                'output': stdout + stderr,
            }
        return {
            'success': True,
            'restore_paths': [cache_dir],
            'output': f"$ {cmd}\n{stdout}{stderr}",
        }

    def _candidate_member_matches(self, member: Dict[str, Any], candidate_conf: Dict[str, Any]) -> bool:
        group_name = str(candidate_conf.get('--group_name', '') or '')
        if group_name and str(member.get('group_name', '') or '') != group_name:
            return False

        member_id = str(candidate_conf.get('--id', '') or '')
        if member_id:
            return str(member.get('member_id', '') or '') == member_id

        listen_ip = str(candidate_conf.get('--listen_ip', '') or '')
        listen_port = str(candidate_conf.get('--listen_port', '') or '')
        if listen_ip and listen_port:
            return (
                str(member.get('ip', '') or '') == listen_ip
                and str(member.get('port', '') or '') == listen_port
            )
        return False

    def _verify_negative_candidate_members(
        self,
        candidate_conf: Dict[str, Any],
        members: List[Dict[str, Any]],
        verify: Dict[str, Any],
        failures: List[str],
    ) -> None:
        group_name = str(candidate_conf.get('--group_name', '') or '')
        candidate_members = [m for m in members if self._candidate_member_matches(m, candidate_conf)]
        candidate_absent = self._as_bool(verify.get('candidate_member_absent'), True)
        if candidate_absent and candidate_members:
            summary = ', '.join(
                f"{m.get('member_id', '')[:8]}.. {m.get('ip')}:{m.get('port')} state={m.get('state')}"
                for m in candidate_members
            )
            failures.append(f"candidate member unexpectedly registered: {summary}")

        if 'member_id_count' in verify:
            expected = int(verify.get('member_id_count'))
            member_id = str(verify.get('member_id') or candidate_conf.get('--id', '') or '')
            if not member_id:
                failures.append("member_id_count requires member_id or candidate --id")
                return
            scoped = [
                m for m in members
                if str(m.get('member_id', '') or '') == member_id
                and (not group_name or str(m.get('group_name', '') or '') == group_name)
            ]
            if len(scoped) != expected:
                failures.append(f"member_id_count: actual={len(scoped)}, expected={expected}, member_id={member_id}")

    @staticmethod
    def _verify_negative_start_output(output: str, verify: Dict[str, Any], failures: List[str]) -> None:
        expected_one = verify.get('output_contains')
        expected_any = verify.get('output_contains_any')
        haystack = str(output or '').lower()
        if expected_one and str(expected_one).lower() not in haystack:
            failures.append(f"output does not contain expected text: {expected_one}")
        if expected_any:
            candidates = expected_any if isinstance(expected_any, list) else [expected_any]
            if not any(str(item).lower() in haystack for item in candidates):
                failures.append(f"output does not contain any expected text: {candidates}")

    def _negative_start_remote_epoch(self, host: str) -> Tuple[int, str]:
        cmd = "date +%s"
        rc, stdout, stderr = self.execute_command(host, cmd, timeout=10)
        output = f"$ {cmd}\n{stdout}{stderr}"
        if rc == 0:
            try:
                return int(stdout.strip().splitlines()[-1]), output
            except (IndexError, ValueError):
                pass
        fallback = int(time.time())
        return fallback, f"{output}\n# fallback_epoch={fallback}"

    @staticmethod
    def _failure_reason_candidates(verify: Dict[str, Any]) -> List[str]:
        raw = verify.get('failure_reason_contains_any')
        if not raw:
            return []
        if isinstance(raw, list):
            return [str(item) for item in raw if str(item)]
        return [str(raw)]

    @staticmethod
    def _match_failure_reason_text(text: str, candidates: List[str]) -> str:
        haystack = str(text or '').lower()
        for item in candidates:
            if str(item).lower() in haystack:
                return str(item)
        return ''

    def _verify_negative_failure_reason(
        self,
        host: str,
        candidate_conf: Dict[str, Any],
        command_output: str,
        verify: Dict[str, Any],
        start_epoch: int,
        output_parts: List[str],
        failures: List[str],
    ) -> None:
        candidates = self._failure_reason_candidates(verify)
        if not candidates:
            return

        match = self._match_failure_reason_text(command_output, candidates)
        if match:
            output_parts.append(f"failure_reason matched from command output: {match}")
            return

        log_dir = str(candidate_conf.get('--log_dir') or '')
        if not log_dir:
            failures.append("failure_reason_contains_any is set but candidate --log_dir is empty")
            return

        try:
            window_s = int(verify.get('failure_reason_window_s', 180))
        except (TypeError, ValueError):
            failures.append(f"invalid failure_reason_window_s: {verify.get('failure_reason_window_s')}")
            return
        if window_s <= 0:
            failures.append(f"invalid failure_reason_window_s: {window_s}")
            return

        lower_epoch = int(start_epoch or time.time()) - 10
        upper_epoch = int(start_epoch or time.time()) + window_s

        match, evidence = self._find_failure_reason_in_recent_files(
            host,
            log_dir,
            ["*.stdout"],
            candidates,
            lower_epoch,
            upper_epoch,
            require_line_time=False,
        )
        if evidence:
            output_parts.append(evidence)
        if match:
            output_parts.append(f"failure_reason matched from recent stdout: {match}")
            return

        match, evidence = self._find_failure_reason_in_recent_files(
            host,
            log_dir,
            ["*ERROR*", "*error*"],
            candidates,
            lower_epoch,
            upper_epoch,
            require_line_time=True,
        )
        if evidence:
            output_parts.append(evidence)
        if match:
            output_parts.append(f"failure_reason matched from recent ERROR log: {match}")
            return

        failures.append(
            "failure reason not found in command output, recent *.stdout, or timestamped ERROR logs; "
            f"expected any of {candidates}, log_dir={log_dir}, window=[{lower_epoch},{upper_epoch}]"
        )

    def _find_failure_reason_in_recent_files(
        self,
        host: str,
        log_dir: str,
        name_patterns: List[str],
        candidates: List[str],
        lower_epoch: int,
        upper_epoch: int,
        require_line_time: bool,
    ) -> Tuple[str, str]:
        files_cmd = self._recent_failure_files_cmd(log_dir, name_patterns, lower_epoch, upper_epoch)
        rc, stdout, stderr = self.execute_command(host, files_cmd, timeout=10)
        evidence_parts = [f"$ {files_cmd}\n{stdout}{stderr}"]
        files = [line.strip() for line in stdout.splitlines() if line.strip()]
        if rc != 0 or not files:
            return '', '\n'.join(evidence_parts)

        grep_cmd = self._grep_failure_reason_cmd(files[:20], candidates)
        rc, grep_stdout, grep_stderr = self.execute_command(host, grep_cmd, timeout=10)
        evidence_parts.append(f"$ {grep_cmd}\n{grep_stdout}{grep_stderr}")
        if rc != 0 or not grep_stdout.strip():
            return '', '\n'.join(evidence_parts)

        for line in grep_stdout.splitlines():
            if require_line_time and not self._log_line_time_in_window(line, lower_epoch, upper_epoch):
                continue
            match = self._match_failure_reason_text(line, candidates)
            if match:
                return line, '\n'.join(evidence_parts)

        return '', '\n'.join(evidence_parts)

    @staticmethod
    def _recent_failure_files_cmd(
        log_dir: str,
        name_patterns: List[str],
        lower_epoch: int,
        upper_epoch: int,
    ) -> str:
        name_expr = " -o ".join(f"-name {shlex.quote(pattern)}" for pattern in name_patterns)
        return (
            f"find {shlex.quote(str(log_dir).rstrip('/'))} -maxdepth 1 -type f \\( {name_expr} \\) "
            f"-printf '%T@ %p\\n' 2>/dev/null | "
            f"awk -v start={lower_epoch} -v end={upper_epoch} "
            "'$1 >= start && $1 <= end { $1=\"\"; sub(/^ /, \"\"); print }' | sort"
        )

    @staticmethod
    def _grep_failure_reason_cmd(files: List[str], candidates: List[str]) -> str:
        pattern_args = " ".join(f"-e {shlex.quote(str(item))}" for item in candidates)
        file_args = " ".join(shlex.quote(path) for path in files)
        return f"grep -i -F -H {pattern_args} {file_args} 2>/dev/null | tail -20"

    @staticmethod
    def _log_line_time_in_window(line: str, lower_epoch: int, upper_epoch: int) -> bool:
        line_epoch = CacheNodeTestExecutor._extract_log_line_epoch(line)
        return line_epoch is not None and lower_epoch <= line_epoch <= upper_epoch

    @staticmethod
    def _extract_log_line_epoch(line: str) -> Optional[float]:
        text = str(line or '')

        standard = re.search(
            r'(\d{4})[-/](\d{2})[-/](\d{2})[ T](\d{2}):(\d{2}):(\d{2})(?:[.,](\d{1,6}))?',
            text,
        )
        if standard:
            year, month, day, hour, minute, second, micros = standard.groups()
            microsecond = int((micros or '0').ljust(6, '0')[:6])
            dt = datetime(
                int(year),
                int(month),
                int(day),
                int(hour),
                int(minute),
                int(second),
                microsecond,
            )
            return time.mktime(dt.timetuple()) + microsecond / 1_000_000

        glog = re.search(
            r'[IWEF](\d{4})(\d{2})(\d{2})\s+(\d{2}):(\d{2}):(\d{2})(?:[.,](\d{1,6}))?',
            text,
        )
        if glog:
            year, month, day, hour, minute, second, micros = glog.groups()
            microsecond = int((micros or '0').ljust(6, '0')[:6])
            dt = datetime(
                int(year),
                int(month),
                int(day),
                int(hour),
                int(minute),
                int(second),
                microsecond,
            )
            return time.mktime(dt.timetuple()) + microsecond / 1_000_000

        return None

    def _cleanup_unexpected_negative_candidate(
        self,
        candidate_conf: Dict[str, Any],
        members: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        candidate_id = str(candidate_conf.get('--id', '') or '')
        if not candidate_id:
            return {'success': True, 'message': 'No candidate member id'}
        if candidate_id in set(self._runtime_cache_member_ids()):
            return {'success': True, 'message': 'Candidate id belongs to runtime cache config'}
        if not any(str(m.get('member_id', '') or '') == candidate_id for m in members):
            return {'success': True, 'message': 'No unexpected candidate member'}
        return self._cleanup_mds_cache_members(
            target_member_ids=[candidate_id],
            wait_offline=False,
            timeout=30,
            strict=False,
        )

    @allure.step("通过配置文件启动缓存节点")
    def _step_start_cache_with_conf(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        return self._step_start_cache(dict(params, mode='conf'), verify)

    @allure.step("通过命令行参数启动缓存节点")
    def _step_start_cache_with_args(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        return self._step_start_cache(dict(params, mode='args'), verify)

    @allure.step("验证缓存节点进程运行中")
    def _step_verify_cache_running(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """验证缓存节点进程正在运行

        参数:
            cache:  缓存节点名称，如 cache1
        """
        cache_name = params.get('cache', 'cache1')
        cache = self._get_cache_by_name(cache_name)
        if not cache:
            return {'success': False, 'message': f"Cache '{cache_name}' not found in env config"}

        host = cache.host
        try:
            cmd = self._build_cache_ps_cmd(cache)
        except ValueError as exc:
            return {'success': False, 'message': str(exc)}
        self.last_command = cmd
        rc, stdout, stderr = self.execute_command(host, cmd)
        log_command(logger, cmd, f"rc={rc}")

        if rc != 0 or not stdout.strip():
            return {
                'success': False,
                'message': "Cache process is not running",
                'command': cmd,
                'output': stdout + stderr,
            }

        logger.info(f"Cache process found on {host}: {stdout.strip()}")
        return {
            'success': True,
            'message': 'Cache process is running',
            'command': cmd,
            'output': stdout,
        }

    @allure.step("kill缓存节点进程")
    def _step_kill_cache_process(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """终止缓存节点进程

        参数:
            cache:         缓存节点名称，如 cache1
            force:         true → kill -9（默认），false → kill -15 (SIGTERM)
            wait_timeout:  等待进程退出的最大秒数，默认 kill-9 为 3s，kill-15 为 15s
        """
        cache_name = params.get('cache', 'cache1')
        cache = self._get_cache_by_name(cache_name)
        if not cache:
            return {'success': False, 'message': f"Cache '{cache_name}' not found in env config"}

        host = cache.host
        force = params.get('force', True)
        kill_signal = '-9' if force else '-15'
        wait_timeout = int(params.get('wait_timeout', 3 if force else 15))

        try:
            cmd = self._build_cache_kill_cmd(cache, signal=kill_signal)
        except ValueError as exc:
            return {'success': False, 'message': str(exc)}
        self.last_command = cmd
        grep_filter = self._build_cache_grep_filter(cache)
        logger.info(f"Killing cache process on {host} (signal={kill_signal}, filter: {grep_filter})")
        rc, stdout, stderr = self.execute_command(host, cmd)
        log_command(logger, cmd, f"rc={rc}")

        # 轮询等待进程退出
        try:
            check_cmd = self._build_cache_ps_cmd(cache)
        except ValueError as exc:
            return {'success': False, 'message': str(exc), 'command': cmd}
        check_out = ''
        for _ in range(wait_timeout):
            time.sleep(1)
            _, check_out, _ = self.execute_command(host, check_cmd)
            if not check_out.strip():
                break
        else:
            return {
                'success': False,
                'message': f"Cache process still running after {wait_timeout}s: {check_out.strip()}",
                'command': cmd,
                'output': check_out,
            }

        logger.info(f"Cache process killed on {host}")
        return {
            'success': True,
            'message': 'Cache process killed successfully',
            'command': cmd,
            'output': stdout,
        }

    # ── 缓存组管理 ──────────────────────────────────────────────────────────

    def _get_mds_addr(self) -> str:
        """获取 mds 地址"""
        return self.env.mds_addr if self.env else ''

    def _run_dingo_cmd(self, cmd: str, host: str = None) -> Tuple[int, str, str]:
        """在任意一台缓存节点上执行 dingo 管理命令"""
        if not host:
            host = self.env.remote_caches[0].host if self.env and self.env.remote_caches else None
        self.last_command = cmd
        logger.info(f"Running dingo command on {host}: {cmd}")
        rc, stdout, stderr = self.execute_command(host, cmd)
        log_command(logger, cmd, f"rc={rc}, stdout={stdout}, stderr={stderr}")
        return rc, stdout, stderr

    def _kill_cache_processes_by_group_prefix(self, group_prefix: str) -> None:
        """按 cache_node 专属前缀清理残留进程，避免误杀客户端固定组。"""
        if not group_prefix or self._is_protected_group(group_prefix):
            logger.warning(f"Refusing to kill dingo-cache by protected/empty group prefix: {group_prefix}")
            return
        if not self.env or not self.env.remote_caches:
            return

        process_user = self.ssh_user or self.run_as_user
        user_opt = f"-u {process_user} " if process_user else ""
        cmd = (
            f"ps {user_opt}-f | grep '/dingo-cache' | grep '{group_prefix}' | grep -v grep "
            f"| awk '{{print $2}}' | xargs -r kill -9 2>/dev/null || true"
        )
        for host in sorted({cache.host for cache in self.env.remote_caches if cache.host}):
            logger.info(f"[cleanup] killing dingo-cache processes with prefix={group_prefix} on {host}")
            self.execute_command(host, cmd, timeout=30)

    @staticmethod
    def _member_state(member: Dict[str, Any]) -> int:
        try:
            return int(member.get('state', 0))
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _member_locked(member: Dict[str, Any]) -> bool:
        locked = member.get('locked', False)
        if isinstance(locked, str):
            return locked.lower() in ('1', 'true', 'yes')
        return bool(locked)

    def _list_cache_members_raw(self) -> Tuple[Optional[str], List[Dict[str, Any]], str]:
        dingo_tool = self.env.dingo_tool_path or self.dingo_tool_path
        mds_addr = self._get_mds_addr()
        cmd = f"{dingo_tool} cache member list --mdsaddr {mds_addr} --format json"
        rc, stdout, stderr = self._run_dingo_cmd(cmd)
        output = stdout + stderr
        if rc != 0:
            return f"Failed to list cache members (rc={rc}): {stderr}", [], output
        data = self._parse_json_output(stdout)
        if data is None:
            return f"Failed to parse cache members: {stdout[:200]}", [], output
        return None, self._extract_members(data), output

    def _cleanup_mds_cache_members(
        self,
        group_name: str = None,
        group_prefix: str = None,
        target_member_ids: List[str] = None,
        target_endpoints: List[Tuple[str, str]] = None,
        wait_offline: bool = True,
        timeout: int = 120,
        strict: bool = True,
        skip_active_without_wait: bool = False,
    ) -> Dict[str, Any]:
        """清理指定 group、cache_node 专属前缀或运行时 member 下的 MDS member。"""
        group_name = str(group_name or '')
        group_prefix = str(group_prefix or '')
        target_member_ids = [str(member_id) for member_id in (target_member_ids or []) if member_id]
        target_endpoints = [
            (str(ip), str(port))
            for ip, port in (target_endpoints or [])
            if ip and port
        ]
        target_label = group_name or group_prefix or f"member_ids={len(target_member_ids)}"

        if group_name and self._is_protected_group(group_name):
            return {'success': False, 'message': f"Refusing to clean protected cache group: {group_name}"}
        if group_prefix and self._is_protected_group(group_prefix):
            return {'success': False, 'message': f"Refusing to clean protected cache group prefix: {group_prefix}"}
        if not group_name and not group_prefix and not target_member_ids and not target_endpoints:
            return {'success': False, 'message': "cleanup target is required"}
        if command_executor.is_dry_run():
            return {
                'success': True,
                'message': f"[dry-run] Would clean cache members for {target_label}",
            }

        tracked_member_ids = set()
        tracked_endpoints = set()

        def _target_members(members: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
            seen = set()
            selected = []
            target_ids = set(target_member_ids) | tracked_member_ids
            endpoints = set(target_endpoints) | tracked_endpoints

            def _add(member: Dict[str, Any]) -> None:
                member_id = str(member.get('member_id', ''))
                key = member_id or f"{member.get('ip')}:{member.get('port')}"
                if key in seen:
                    return
                seen.add(key)
                selected.append(member)
                if member_id:
                    tracked_member_ids.add(member_id)
                endpoint = (str(member.get('ip', '')), str(member.get('port', '')))
                if endpoint[0] and endpoint[1]:
                    tracked_endpoints.add(endpoint)

            if group_name:
                for member in members:
                    if member.get('group_name') == group_name:
                        _add(member)
            elif group_prefix:
                for member in members:
                    if str(member.get('group_name', '')).startswith(group_prefix):
                        _add(member)

            for member in members:
                member_id = str(member.get('member_id', ''))
                if member_id and member_id in target_ids:
                    _add(member)

            for member in members:
                endpoint = (str(member.get('ip', '')), str(member.get('port', '')))
                member_group = str(member.get('group_name', '') or '')
                if endpoint not in endpoints:
                    continue
                if member_group and group_name and member_group != group_name:
                    continue
                if member_group and group_prefix and not member_group.startswith(group_prefix):
                    continue
                if member_group and not group_name and not group_prefix:
                    continue
                _add(member)

            return selected

        deadline = time.time() + timeout
        members: List[Dict[str, Any]] = []
        output = ''
        while True:
            error, all_members, output = self._list_cache_members_raw()
            if error:
                if strict:
                    if time.time() >= deadline:
                        return {'success': False, 'message': error, 'output': output}
                    logger.warning(f"[cleanup-mds] {error}, retrying...")
                    time.sleep(5)
                    continue
                logger.warning(f"[cleanup-mds] {error}")
                break

            members = _target_members(all_members)
            active = [m for m in members if self._member_state(m) in (1, 2)]
            logger.info(
                f"[cleanup-mds] target={target_label} total={len(members)} "
                f"active_or_transition={len(active)}"
            )
            if not members or not wait_offline or not active:
                break
            if time.time() >= deadline:
                active_summary = ', '.join(
                    f"{m.get('member_id', '')[:8]}.. state={m.get('state')}" for m in active
                )
                message = f"Timed out waiting cache members offline: {active_summary}"
                if strict:
                    return {'success': False, 'message': message, 'output': output}
                logger.warning(f"[cleanup-mds] {message}")
                break
            time.sleep(5)

        if not members:
            return {'success': True, 'message': f"No cache members found for {target_label}"}

        if skip_active_without_wait and not wait_offline:
            deferred = [m for m in members if self._member_state(m) in (1, 2)]
            if deferred:
                deferred_ids = ', '.join(m.get('member_id', '')[:8] + '..' for m in deferred)
                logger.info(f"[cleanup-mds] deferred active members for {target_label}: {deferred_ids}")
                members = [m for m in members if m not in deferred]
                if not members:
                    return {
                        'success': True,
                        'message': f"Deferred {len(deferred)} active cache members for {target_label}",
                        'output': output,
                    }

        dingo_tool = self.env.dingo_tool_path or self.dingo_tool_path
        mds_addr = self._get_mds_addr()
        command_outputs = [output]
        errors = []
        removed = []

        for member in members:
            member_id = member.get('member_id', '')
            ip = member.get('ip', '')
            port = member.get('port', '')
            member_group = member.get('group_name', '')
            if not member_id or not ip or not port:
                errors.append(f"Invalid member fields: {member}")
                continue
            if self._is_protected_group(member_group):
                errors.append(f"Refusing to clean protected member group: {member_group}")
                continue

            if self._member_locked(member):
                unlock_cmd = (
                    f"{dingo_tool} cache member unlock "
                    f"--memberid {member_id} --ip {ip} --port {port} "
                    f"--mdsaddr {mds_addr} --noconfirm --format json"
                )
                rc, stdout, stderr = self._run_dingo_cmd(unlock_cmd)
                command_outputs.append(f"$ {unlock_cmd}\n{stdout}{stderr}")
                api_error = self._check_api_error(self._parse_json_output(stdout))
                if rc != 0 or api_error:
                    errors.append(f"unlock {member_id} failed: {stderr or api_error}")

            if member_group:
                leave_cmd = (
                    f"{dingo_tool} cache member leave "
                    f"--group {member_group} --memberid {member_id} "
                    f"--ip {ip} --port {port} "
                    f"--mdsaddr={mds_addr} --noconfirm --format json"
                )
                rc, stdout, stderr = self._run_dingo_cmd(leave_cmd)
                command_outputs.append(f"$ {leave_cmd}\n{stdout}{stderr}")
                api_error = self._check_api_error(self._parse_json_output(stdout))
                if rc != 0 or api_error:
                    errors.append(f"leave {member_id} failed: {stderr or api_error}")

            delete_cmd = f"{dingo_tool} cache member delete {member_id} --mdsaddr {mds_addr} --noconfirm --format json"
            rc, stdout, stderr = self._run_dingo_cmd(delete_cmd)
            command_outputs.append(f"$ {delete_cmd}\n{stdout}{stderr}")
            api_error = self._check_api_error(self._parse_json_output(stdout))
            if rc != 0 or api_error:
                errors.append(f"delete {member_id} failed: {stderr or api_error}")
            else:
                removed.append(member_id)

        error, all_members, final_output = self._list_cache_members_raw()
        command_outputs.append(final_output)
        if error:
            errors.append(error)
            remaining = []
        else:
            remaining = _target_members(all_members)
        if remaining:
            remain_summary = ', '.join(
                f"{m.get('member_id', '')[:8]}.. group={m.get('group_name')} state={m.get('state')}"
                for m in remaining
            )
            errors.append(f"Remaining cache members: {remain_summary}")

        if errors and strict:
            return {
                'success': False,
                'message': "Failed to clean cache members: " + '; '.join(errors),
                'output': '\n'.join(command_outputs),
            }

        for warning in errors:
            logger.warning(f"[cleanup-mds] {warning}")
        return {
            'success': True,
            'message': f"Cleaned {len(removed)} cache members for {target_label}",
            'output': '\n'.join(command_outputs),
        }

    def _parse_json_output(self, stdout: str) -> Optional[Dict]:
        """尝试解析 JSON 输出，返回顶层 dict"""
        try:
            return json.loads(stdout.strip())
        except (json.JSONDecodeError, ValueError):
            logger.warning(f"Failed to parse JSON output: {stdout[:200]}")
            return None

    @staticmethod
    def _check_api_error(data: Optional[Dict]) -> Optional[str]:
        """检查 dingo CLI JSON 输出中的错误
        返回错误消息或 None（无错误）

        同时检查 top-level error.code 和 result.error.errcode，
        避免漏检业务逻辑错误（transport 层成功但 MDS 返回错误码）。
        """
        if not data or not isinstance(data, dict):
            return None
        error = data.get('error', {})
        if error.get('code', 0) != 0:
            result_error = data.get('result', {}).get('error', {})
            errmsg = result_error.get('errmsg', error.get('description', 'unknown error'))
            return errmsg
        # 检查业务层错误（transport 成功但 MDS 返回 errcode）
        result_error = data.get('result', {}).get('error', {})
        if result_error.get('errcode', 0) != 0:
            return result_error.get('errmsg', 'unknown business error')
        return None

    def _run_json_dingo_cmd(self, cmd: str, action: str) -> Dict[str, Any]:
        rc, stdout, stderr = self._run_dingo_cmd(cmd)
        output = stdout + stderr
        if rc != 0:
            return {
                'success': False,
                'message': f"{action} failed (rc={rc}): {stderr or stdout}",
                'command': cmd,
                'output': output,
            }

        data = self._parse_json_output(stdout)
        if data is None:
            return {
                'success': False,
                'message': f"{action} failed: invalid JSON output",
                'command': cmd,
                'output': output,
            }

        api_error = self._check_api_error(data)
        if api_error:
            return {
                'success': False,
                'message': f"{action} failed: {api_error}",
                'command': cmd,
                'output': output,
            }

        return {
            'success': True,
            'message': f"{action} succeeded",
            'command': cmd,
            'output': stdout,
        }

    @staticmethod
    def _extract_members(data: Dict) -> List:
        """从 JSON 输出中提取 members 列表
        格式: {"result": {"members": [...]}}
        """
        if not data or not isinstance(data, dict):
            return []
        result = data.get('result', {})
        return result.get('members', [])

    @staticmethod
    def _extract_group_names(data: Dict) -> List:
        """从 JSON 输出中提取 group_names 列表
        格式: {"result": {"group_names": [...]}}
        """
        if not data or not isinstance(data, dict):
            return []
        result = data.get('result', {})
        return result.get('group_names', [])

    @allure.step("查询缓存组列表")
    def _step_list_cache_groups(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """查询所有缓存组

        参数:
            expect_group:   期望存在的 group 名称（可选）
            expect_count:   期望的 group 数量（可选）
        """
        dingo_tool = self.env.dingo_tool_path or self.dingo_tool_path
        mds_addr = self._get_mds_addr()
        cmd = f"{dingo_tool} cache group list --mdsaddr {mds_addr} --format json"

        rc, stdout, stderr = self._run_dingo_cmd(cmd)
        if rc != 0:
            return {
                'success': False,
                'message': f"Failed to list cache groups (rc={rc}): {stderr}",
                'command': cmd,
                'output': stdout + stderr,
            }

        data = self._parse_json_output(stdout)
        if data is None:
            return {
                'success': False,
                'message': "Failed to parse cache groups JSON output",
                'command': cmd,
                'output': stdout + stderr,
            }

        groups = self._extract_group_names(data)
        result = {'success': True, 'message': 'Cache groups listed', 'command': cmd, 'output': stdout}

        # 可选验证
        if verify or params:
            check = verify or params
            expect_group = check.get('expect_group')
            expect_count = check.get('expect_count')

            if expect_group and expect_group not in groups:
                result['success'] = False
                result['message'] = f"Expected group '{expect_group}' not found in output"

            if expect_count is not None:
                actual = len(groups)
                if actual != int(expect_count):
                    result['success'] = False
                    result['message'] = f"Expected {expect_count} groups, got {actual}"

        return result

    @allure.step("查询缓存成员列表")
    def _step_list_cache_members(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """查询所有缓存成员（支持轮询等待状态变化）

        参数:
            group:           指定 group 名称过滤（可选）
            expect_count:    期望的成员数量（可选）
            expect_member_id: 期望存在的 member id（可选）
            expect_member_not_exists: 期望成员在 MDS 全量成员列表中不存在（可选）
            expect_weight:   期望成员权重 {cache: cache1, weight: 100}（可选）
            expect_locked:   期望成员锁定状态 {cache: cache1, locked: false}（可选）
            timeout:         最大等待秒数（有 expect 验证时轮询），默认 30
        """
        dingo_tool = self.env.dingo_tool_path or self.dingo_tool_path
        mds_addr = self._get_mds_addr()
        cmd = f"{dingo_tool} cache member list --mdsaddr {mds_addr} --format json"

        group = params.get('group')
        if group:
            cmd += f" --group {group}"

        check = verify or params
        timeout = int(params.get('timeout', 30))

        result = {'success': True, 'message': 'Cache members listed', 'command': cmd, 'output': ''}
        attempts = max(1, (timeout + 4) // 5)

        def _target_member_id(expect: Any) -> str:
            if isinstance(expect, str):
                return expect
            if not isinstance(expect, dict):
                return ''
            if expect.get('member_id'):
                return str(expect.get('member_id'))
            cache_name = expect.get('cache', '')
            cache_conf = self._get_cache_by_name(cache_name) if cache_name else None
            if not cache_conf:
                return ''
            conf = self._get_effective_remote_cache_conf(cache_name, cache_conf, params)
            return str(cache_conf.member_id or conf.get('--id', '') or '')

        def _find_target(members_to_search: List[Dict[str, Any]], expect: Any) -> Optional[Dict[str, Any]]:
            member_id = _target_member_id(expect)
            if member_id:
                return next((m for m in members_to_search if str(m.get('member_id', '')) == member_id), None)
            if isinstance(expect, dict) and expect.get('ip') and expect.get('port'):
                ip = str(expect.get('ip'))
                port = str(expect.get('port'))
                return next(
                    (m for m in members_to_search
                     if str(m.get('ip', '')) == ip and str(m.get('port', '')) == port),
                    None,
                )
            return None

        def _find_target_for_check(
            group_members_to_search: List[Dict[str, Any]],
            all_members_to_search: List[Dict[str, Any]],
            group_filter_value: str,
            expect: Any,
        ) -> Optional[Dict[str, Any]]:
            target = _find_target(group_members_to_search, expect)
            if target is not None or not group_filter_value:
                return target

            # Offline cache members may lose group_name in MDS output while
            # retaining member_id/ip/port. Allow exact target checks to match
            # such orphaned runtime members instead of treating them as absent.
            fallback = _find_target(all_members_to_search, expect)
            if fallback is None:
                return None
            if str(fallback.get('group_name', '') or ''):
                return None
            return fallback

        for attempt in range(attempts):
            rc, stdout, stderr = self._run_dingo_cmd(cmd)
            if rc != 0:
                if attempt < attempts - 1:
                    time.sleep(5)
                    continue
                return {
                    'success': False,
                    'message': f"Failed to list cache members (rc={rc}): {stderr}",
                    'command': cmd,
                    'output': stdout + stderr,
                }

            result['output'] = stdout
            data = self._parse_json_output(stdout)
            if data is None:
                result['message'] = "Failed to parse cache members JSON output"
                if attempt < attempts - 1:
                    time.sleep(5)
                    continue
                result['success'] = False
                return result

            members = self._extract_members(data)
            group_filter = check.get('expect_group') or params.get('group')
            group_members = [m for m in members if m.get('group_name') == group_filter] if group_filter else members

            failures = []

            expect_count = check.get('expect_count')
            expect_member_id = check.get('expect_member_id')

            if expect_member_id:
                found = any(m.get('member_id') == expect_member_id for m in group_members)
                if not found:
                    failures.append(f"Expected member '{expect_member_id}' not found")

            if expect_count is not None:
                actual = len(group_members)
                if actual != int(expect_count):
                    failures.append(f"Expected {expect_count} members, got {actual}")

            expect_online_count = check.get('expect_online_count')
            if expect_online_count is not None:
                actual_online = len([m for m in group_members if self._member_state(m) == 1])
                if actual_online != int(expect_online_count):
                    failures.append(f"Expected {expect_online_count} online members, got {actual_online}")

            expect_member_not_exists = (
                check.get('expect_member_not_exists')
                or check.get('expect_absent')
            )
            if expect_member_not_exists:
                target = _find_target(members, expect_member_not_exists)
                if target is not None:
                    failures.append(
                        "Expected member not to exist in all MDS members, "
                        f"found member_id={target.get('member_id', '')}, "
                        f"group={target.get('group_name', '')}, state={self._member_state(target)}"
                    )

            expect_state = check.get('expect_state')
            if expect_state and isinstance(expect_state, dict):
                expected_state = int(expect_state.get('state', -1))
                target = _find_target_for_check(group_members, members, group_filter, expect_state)
                if target is None:
                    failures.append(f"Expected state target not found: {expect_state}")
                else:
                    actual_state = self._member_state(target)
                    if actual_state != expected_state:
                        failures.append(f"Member state: actual={actual_state}, expected={expected_state}")

            expect_weight = check.get('expect_weight')
            if expect_weight and isinstance(expect_weight, dict):
                expected_w = int(expect_weight.get('weight', -1))
                target = _find_target_for_check(group_members, members, group_filter, expect_weight)
                if target is None:
                    failures.append(f"Expected weight target not found: {expect_weight}")
                else:
                    actual_w = int(target.get('weight', 0))
                    if actual_w != expected_w:
                        failures.append(f"Member weight: actual={actual_w}, expected={expected_w}")

            expect_locked = check.get('expect_locked')
            if expect_locked and isinstance(expect_locked, dict):
                expected_lock = self._as_bool(expect_locked.get('locked'), False)
                target = _find_target_for_check(group_members, members, group_filter, expect_locked)
                if target is None:
                    failures.append(f"Expected locked target not found: {expect_locked}")
                else:
                    actual_lock = self._member_locked(target)
                    if actual_lock != expected_lock:
                        failures.append(f"Member locked: actual={actual_lock}, expected={expected_lock}")

            if not failures:
                result['success'] = True
                result['message'] = 'Cache members verified'
                # Log successful verifications
                if expect_weight:
                    logger.info(f"[verify] {expect_weight.get('cache')} weight={expect_weight.get('weight')} ✓")
                if expect_locked:
                    logger.info(f"[verify] {expect_locked.get('cache')} locked={expect_locked.get('locked')} ✓")
                return result

            result['message'] = '; '.join(failures)
            logger.info(f"[list-cache-members] attempt {attempt + 1}: {result['message']}, retrying...")
            time.sleep(5)

        result['success'] = False
        return result

    @allure.step("清理所有缓存成员注册")
    def _step_cleanup_cache_members(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """删除指定 group 下的所有缓存成员注册信息

        参数:
            group:        缓存组名称，默认当前 cache_node runtime group
            wait_offline: 是否等待成员下线后再 unlock/delete，默认 false
                          当成员因进程被强杀处于 online+locked 时需设为 true
            offline_timeout: 等待成员下线的最大秒数，默认 90
        """
        group = params.get('group') or params.get('group_name') or self._get_default_cache_group()
        if not group:
            return {'success': False, 'message': "group is required for cleanup_cache_members"}
        if self._is_protected_group(group) and not self._as_bool(params.get('force'), False):
            return {'success': False, 'message': f"Refusing to clean protected cache group: {group}"}

        wait_offline = params.get('wait_offline', False)
        offline_timeout = int(params.get('offline_timeout', params.get('timeout', 90)))

        return self._cleanup_mds_cache_members(
            group_name=group,
            wait_offline=self._as_bool(wait_offline, False),
            timeout=offline_timeout,
            strict=True,
        )

    @allure.step("删除缓存成员")
    def _step_delete_cache_member(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """删除指定的缓存成员

        参数:
            cache:      缓存节点名称，用于获取 member_id（如 cache1）
            member_id:  直接指定 member_id（优先于 cache 参数）
        """
        member_id = params.get('member_id')
        if not member_id:
            cache_name = params.get('cache', 'cache1')
            cache = self._get_cache_by_name(cache_name)
            if not cache:
                return {'success': False, 'message': f"Cache '{cache_name}' not found"}
            conf = self._get_effective_remote_cache_conf(cache_name, cache, params)
            member_id = cache.member_id or conf.get('--id', '')

        if not member_id:
            cache_name = params.get('cache', 'cache1')
            cache = self._get_cache_by_name(cache_name)
            if cache:
                return {'success': False, 'message': self._member_id_required_message(cache_name, cache, params)}
            return {'success': False, 'message': "member_id is required"}

        dingo_tool = self.env.dingo_tool_path or self.dingo_tool_path
        mds_addr = self._get_mds_addr()
        cmd = (
            f"{dingo_tool} cache member delete {shlex.quote(str(member_id))} "
            f"--mdsaddr {shlex.quote(str(mds_addr))} --noconfirm --format json"
        )
        result = self._run_json_dingo_cmd(cmd, f"delete cache member {member_id}")
        if result.get('success'):
            result['message'] = f'Cache member {member_id} deleted'
        return result

    @allure.step("缓存成员离开缓存组")
    def _step_leave_cache_member(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """缓存成员离开缓存组

        参数:
            cache:      缓存节点名称（如 cache1）
            group:      缓存组名称（可选，默认从 env 获取）
            member_id:  成员 ID（可选，默认从 env 获取）
            ip:         成员 IP（可选，默认从 env 获取）
            port:       成员端口（可选，默认从 env 获取）
        """
        cache_name = params.get('cache', 'cache1')
        cache = self._get_cache_by_name(cache_name)
        if not cache:
            return {'success': False, 'message': f"Cache '{cache_name}' not found"}

        conf = self._get_effective_remote_cache_conf(cache_name, cache, params)
        member_id = params.get('member_id') or cache.member_id or conf.get('--id', '')
        group = params.get('group') or conf.get('--group_name', 'default')
        ip = params.get('ip') or conf.get('--listen_ip', cache.host)
        port = params.get('port') or conf.get('--listen_port', '9300')

        if not member_id:
            return {'success': False, 'message': self._member_id_required_message(cache_name, cache, params)}

        dingo_tool = self.env.dingo_tool_path or self.dingo_tool_path
        mds_addr = self._get_mds_addr()
        cmd = (
            f"{dingo_tool} cache member leave "
            f"--group {shlex.quote(str(group))} --memberid {shlex.quote(str(member_id))} "
            f"--ip {shlex.quote(str(ip))} --port {shlex.quote(str(port))} "
            f"--mdsaddr={shlex.quote(str(mds_addr))} --noconfirm --format json"
        )
        result = self._run_json_dingo_cmd(cmd, f"leave cache member {member_id}")
        if result.get('success'):
            result['message'] = f'Cache member {member_id} left group {group}'
        return result

    @allure.step("设置缓存成员权重")
    def _step_set_cache_member_weight(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """设置缓存成员权重

        参数:
            cache:      缓存节点名称（如 cache1）
            weight:     权重值（必填）
            member_id:  成员 ID（可选，默认从 env 获取）
            ip:         成员 IP（可选）
            port:       成员端口（可选）
        """
        cache_name = params.get('cache', 'cache1')
        cache = self._get_cache_by_name(cache_name)
        if not cache:
            return {'success': False, 'message': f"Cache '{cache_name}' not found"}

        weight = params.get('weight')
        if weight is None:
            return {'success': False, 'message': "weight is required"}

        conf = self._get_effective_remote_cache_conf(cache_name, cache, params)
        member_id = params.get('member_id') or cache.member_id or conf.get('--id', '')
        ip = params.get('ip') or conf.get('--listen_ip', cache.host)
        port = params.get('port') or conf.get('--listen_port', '9300')

        if not member_id:
            return {'success': False, 'message': self._member_id_required_message(cache_name, cache, params)}

        dingo_tool = self.env.dingo_tool_path or self.dingo_tool_path
        mds_addr = self._get_mds_addr()
        cmd = (
            f"{dingo_tool} cache member set "
            f"--memberid {shlex.quote(str(member_id))} --ip {shlex.quote(str(ip))} --port {shlex.quote(str(port))} "
            f"--weight {shlex.quote(str(weight))} --mdsaddr={shlex.quote(str(mds_addr))} --format json"
        )
        result = self._run_json_dingo_cmd(cmd, f"set cache member {member_id} weight")
        if result.get('success'):
            result['message'] = f'Cache member {member_id} weight set to {weight}'
        return result

    @allure.step("解锁缓存成员")
    def _step_unlock_cache_member(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """解锁缓存成员

        参数:
            cache:      缓存节点名称（如 cache1）
            member_id:  成员 ID（可选）
            ip:         成员 IP（可选）
            port:       成员端口（可选）
        """
        cache_name = params.get('cache', 'cache1')
        cache = self._get_cache_by_name(cache_name)
        if not cache:
            return {'success': False, 'message': f"Cache '{cache_name}' not found"}

        conf = self._get_effective_remote_cache_conf(cache_name, cache, params)
        member_id = params.get('member_id') or cache.member_id or conf.get('--id', '')
        ip = params.get('ip') or conf.get('--listen_ip', cache.host)
        port = params.get('port') or conf.get('--listen_port', '9300')

        if not member_id:
            return {'success': False, 'message': self._member_id_required_message(cache_name, cache, params)}

        dingo_tool = self.env.dingo_tool_path or self.dingo_tool_path
        mds_addr = self._get_mds_addr()
        cmd = (
            f"{dingo_tool} cache member unlock "
            f"--memberid {shlex.quote(str(member_id))} --ip {shlex.quote(str(ip))} --port {shlex.quote(str(port))} "
            f"--mdsaddr {shlex.quote(str(mds_addr))} --noconfirm --format json"
        )
        result = self._run_json_dingo_cmd(cmd, f"unlock cache member {member_id}")
        if result.get('success'):
            result['message'] = f'Cache member {member_id} unlocked'
        return result

    @allure.step("优雅停止缓存节点")
    def _step_stop_cache_graceful(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """先 leave 缓存组，再 kill 进程（优雅停止流程）

        参数:
            cache:      缓存节点名称（如 cache1）
            force:      kill 信号，默认 false（SIGTERM）
        """
        cache_name = params.get('cache', 'cache1')
        cache = self._get_cache_by_name(cache_name)
        if not cache:
            return {'success': False, 'message': f"Cache '{cache_name}' not found"}

        # 先 leave
        leave_result = self._step_leave_cache_member(params, verify)
        if not leave_result['success']:
            if not self._as_bool(params.get('ignore_leave_error'), False):
                return {
                    'success': False,
                    'message': f"Leave failed for {cache_name}: {leave_result['message']}",
                    'command': leave_result.get('command', ''),
                    'output': leave_result.get('output', ''),
                }
            logger.warning(f"Leave failed for {cache_name}, proceeding by request: {leave_result['message']}")

        # 再发送 SIGTERM；只有显式 fallback_force=true 时才降级为 SIGKILL。
        kill_params = dict(params, force=params.get('force', False))
        kill_result = self._step_kill_cache_process(kill_params, verify)
        if kill_result.get('success', False):
            kill_result['output'] = (leave_result.get('output', '') + '\n' + kill_result.get('output', '')).strip()
            return kill_result

        if not self._as_bool(params.get('fallback_force'), False) or self._as_bool(kill_params.get('force'), False):
            return kill_result

        logger.warning(f"SIGTERM did not stop {cache_name}, falling back to SIGKILL by request")
        force_result = self._step_kill_cache_process(dict(params, force=True), verify)
        if force_result.get('success', False):
            force_result['message'] = f"{force_result.get('message', '')} (fallback_force)"
            force_result['output'] = (leave_result.get('output', '') + '\n' + force_result.get('output', '')).strip()
        return force_result

    @allure.step("等待缓存成员下线后解锁")
    def _step_wait_and_unlock_cache_member(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """等待缓存成员达到 offline 状态（state=3）后执行 unlock

        DingoFS 的 unlock 命令要求成员处于 offline 状态（state=3）。
        进程被 kill 后 MDS 会经过心跳超时将 state 变为 3，此步骤轮询等待后自动 unlock。

        参数:
            cache:    缓存节点名称，如 cache1，默认 cache1
            timeout:  等待 state=3 的最大秒数，默认 120
        """
        cache_name = params.get('cache', 'cache1')
        cache = self._get_cache_by_name(cache_name)
        if not cache:
            return {'success': False, 'message': f"Cache '{cache_name}' not found"}

        conf = self._get_effective_remote_cache_conf(cache_name, cache, params)
        member_id = cache.member_id or conf.get('--id', '')
        ip = conf.get('--listen_ip', cache.host)
        port = conf.get('--listen_port', '9300')

        if not member_id:
            return {'success': False, 'message': self._member_id_required_message(cache_name, cache, params)}

        dingo_tool = self.env.dingo_tool_path or self.dingo_tool_path
        mds_addr = self._get_mds_addr()
        timeout = int(params.get('timeout', 120))
        list_cmd = f"{dingo_tool} cache member list --mdsaddr {mds_addr} --format json"

        # 轮询等待成员达到 state=3（offline）
        logger.info(f"[wait-unlock] Waiting for {cache_name} ({member_id[:8]}..) state=3 (up to {timeout}s)")
        m = None
        for _ in range(max(1, timeout // 5)):
            time.sleep(5)
            _, stdout, _ = self._run_dingo_cmd(list_cmd)
            data = self._parse_json_output(stdout)
            members = self._extract_members(data)
            m = next((x for x in members if x.get('member_id') == member_id), None)
            if m is None or m.get('state') not in (1, 2):
                state_val = m.get('state') if m else 'gone'
                logger.info(f"[wait-unlock] {cache_name} reached state={state_val}")
                break
        else:
            state_val = m.get('state') if m else 'unknown'
            return {
                'success': False,
                'message': f"{cache_name} did not reach offline state (current state={state_val}) after {timeout}s",
            }

        if m is None:
            return {'success': True, 'message': f"{cache_name} member already gone from MDS"}

        # 执行 unlock
        unlock_cmd = (
            f"{dingo_tool} cache member unlock "
            f"--memberid {shlex.quote(str(member_id))} --ip {shlex.quote(str(ip))} --port {shlex.quote(str(port))} "
            f"--mdsaddr {shlex.quote(str(mds_addr))} --noconfirm --format json"
        )
        unlock_result = self._run_json_dingo_cmd(unlock_cmd, f"unlock {cache_name}")
        if not unlock_result.get('success', False):
            return unlock_result

        logger.info(f"[wait-unlock] {cache_name} unlocked successfully")
        return {
            'success': True,
            'message': f"{cache_name} unlocked (waited for state=3)",
            'command': unlock_cmd,
            'output': unlock_result.get('output', ''),
        }

    # ── 磁盘容量测试步骤 ─────────────────────────────────────────────────────

    def _disk_resource_key(self, cache_name: str) -> str:
        return disk_resource.disk_resource_key(cache_name or 'cache1')

    def _get_disk_test_resource(
        self,
        cache_name: str,
        cache: RemoteCacheConfig,
        params: Dict[str, Any] = None,
    ) -> Dict[str, Any]:
        """返回当前用例的 disk 测试资源，默认基于 runtime group 自动分配路径。"""
        params = params or {}
        key = self._disk_resource_key(cache_name)
        resource = self._disk_test_resources.get(key)
        if resource:
            return resource

        resource = disk_resource.build_disk_resource(
            self._runtime_tmp_dir,
            key,
            cache.host,
            params,
        )
        resource['cache_name'] = key
        resource['cache'] = cache
        self._disk_test_resources[key] = resource
        return resource

    def _cleanup_disk_test_resources(self) -> Dict[str, Any]:
        """幂等清理所有 disk 测试资源，供 run_test_case finally 兜底调用。"""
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
        cache = resource.get('cache')
        mount_dir = str(resource.get('mount_dir', '') or '')

        if not host:
            return {'success': True, 'message': 'No disk host recorded'}

        kill_cmd = ''
        if cache:
            try:
                kill_cmd = self._build_cache_kill_cmd(cache)
            except ValueError as exc:
                logger.warning(f"[cleanup-disk] skip cache kill: {exc}")
        commands = disk_resource.build_cleanup_commands(resource, kill_cmd=kill_cmd)

        outputs = []
        errors = []
        for cmd in commands:
            rc, stdout, stderr = self.execute_command(host, cmd, timeout=30)
            outputs.append(stdout + stderr)
            if rc != 0:
                errors.append(f"{cmd} (rc={rc}): {stderr or stdout}")

        if errors:
            return {
                'success': False,
                'message': f"Failed to clean disk resource {host}:{mount_dir}: {'; '.join(errors)}",
                'output': '\n'.join(outputs),
            }

        logger.info(f"[cleanup-disk] Test disk removed on {host}:{mount_dir}")
        return {'success': True, 'message': f"Test disk cleaned up on {host}:{mount_dir}"}

    @allure.step("创建测试磁盘（loop 设备）")
    def _step_setup_test_disk(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """在缓存节点主机上创建小型 loop 设备用于磁盘容量测试

        参数:
            cache:     缓存节点名称，默认 cache1（确定主机）
            size_mb:   loop 设备大小（MB），默认 500
            img_path:  可选；默认使用运行时唯一镜像路径
            mount_dir: 可选；默认使用运行时唯一挂载目录
        """
        cache_name = params.get('cache', 'cache1')
        cache = self._get_cache_by_name(cache_name)
        if not cache:
            return {'success': False, 'message': f"Cache '{cache_name}' not found"}

        host = cache.host
        size_mb = params.get('size_mb', 500)
        resource = self._get_disk_test_resource(cache_name, cache, params)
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

        # 验证挂载成功
        rc, out, _ = self.execute_command(host, f"df -h {quoted_mount}")
        if rc != 0:
            return {'success': False, 'message': f"Failed to verify test disk mount: {out}"}
        logger.info(f"[setup-test-disk] Disk ready: {out.strip()}")
        return {
            'success': True,
            'message': f"{size_mb}MB loop device mounted at {host}:{mount_dir}",
            'output': out,
        }

    @allure.step("填充测试磁盘到目标使用率")
    def _step_fill_test_disk(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """向测试磁盘填充虚拟数据，使磁盘使用率达到目标值

        参数:
            cache:           缓存节点名称，默认 cache1
            mount_dir:       可选；默认使用 setup_test_disk 自动分配的挂载目录
            target_pct:      目标使用率（0-100），默认 91（剩余 9%，触发 10% 阈值）
            fill_file:       填充文件名，默认 fill_data
        """
        cache_name = params.get('cache', 'cache1')
        cache = self._get_cache_by_name(cache_name)
        if not cache:
            return {'success': False, 'message': f"Cache '{cache_name}' not found"}

        host = cache.host
        resource = self._get_disk_test_resource(cache_name, cache, params)
        mount_dir = str(params.get('mount_dir') or resource['mount_dir'])
        target_pct = int(params.get('target_pct', 91))
        fill_file = params.get('fill_file', 'fill_data')
        quoted_mount = shlex.quote(mount_dir)

        # 获取当前磁盘状态（total=包含root保留块的总大小，available=非root可用量）
        rc, out, _ = self.execute_command(host, f"df -B1 {quoted_mount} | tail -1")
        if rc != 0:
            return {'success': False, 'message': f"Failed to get disk info: {out}"}

        total_bytes, used_bytes, available_bytes = disk_resource.parse_df_b1_line(out)
        current_pct = int(used_bytes * 100 / total_bytes)

        if current_pct >= target_pct:
            logger.info(f"[fill-disk] Already at {current_pct}%, target={target_pct}%, no fill needed")
            return {'success': True, 'message': f"Disk already at {current_pct}% (target={target_pct}%)"}

        min_free_mb = int(params.get('min_free_mb', 15))
        free_space_ratio = float(params.get('free_space_ratio', 0.0))

        if free_space_ratio > 0:
            # 精确模式：通过 statvfs 直接计算让 cache_manager 触发阈值所需的填充量
            # cache_manager 触发条件: 1 - f_bfree/f_blocks >= (1 - free_space_ratio)
            # 即 f_bfree <= free_space_ratio * f_blocks
            sv_cmd = disk_resource.build_statvfs_command(mount_dir)
            rc_sv, sv_out, _ = self.execute_command(host, sv_cmd, timeout=10)
            if rc_sv == 0:
                fill_bytes = disk_resource.calculate_fill_bytes_from_statvfs(
                    sv_out,
                    free_space_ratio=free_space_ratio,
                    min_free_mb=min_free_mb,
                )
                logger.info(f"[fill-disk] statvfs: {sv_out.strip()} → fill {fill_bytes//1024//1024}MB")
            else:
                # 降级：用 df 数据估算
                fill_bytes = disk_resource.calculate_fill_bytes_from_df(
                    total_bytes,
                    available_bytes,
                    min_free_mb=min_free_mb,
                    free_space_ratio=free_space_ratio,
                )
        else:
            # 百分比模式
            fill_bytes = disk_resource.calculate_fill_bytes_from_df(
                total_bytes,
                available_bytes,
                min_free_mb=min_free_mb,
                target_pct=target_pct,
            )

        if fill_bytes <= 0:
            logger.info(f"[fill-disk] Disk already at or beyond target, no fill needed")
            return {'success': True, 'message': f"Disk at {current_pct}% (no fill needed)"}

        one_mb = 1024 * 1024
        fill_mb = max(1, (fill_bytes + one_mb - 1) // one_mb)
        fill_path = posixpath.join(mount_dir, fill_file)
        cmd = f"dd if=/dev/zero of={shlex.quote(fill_path)} bs=1M count={int(fill_mb)} conv=fsync status=none 2>&1"
        self.last_command = cmd
        logger.info(f"[fill-disk] Filling {fill_mb}MB on {host}:{mount_dir} (current={current_pct}%, target={target_pct}%, min_free={min_free_mb}MB)")
        rc_fill, fill_out, fill_err = self.execute_command(host, cmd, timeout=120)
        if rc_fill != 0:
            return {
                'success': False,
                'message': f"Failed to fill disk (rc={rc_fill}): {fill_err or fill_out}",
                'command': cmd,
                'output': fill_out + fill_err,
            }

        if free_space_ratio > 0:
            sv_cmd = disk_resource.build_statvfs_command(mount_dir)
            rc_sv2, sv_out2, sv_err2 = self.execute_command(host, sv_cmd, timeout=10)
            if rc_sv2 != 0:
                return {
                    'success': False,
                    'message': f"Failed to verify statvfs after fill: {sv_err2 or sv_out2}",
                    'command': sv_cmd,
                    'output': sv_out2 + sv_err2,
                }
            try:
                f_blocks, f_bfree, _f_bavail, _f_frsize = map(int, sv_out2.strip().split())
            except ValueError:
                return {
                    'success': False,
                    'message': f"Invalid statvfs output after fill: {sv_out2}",
                    'command': sv_cmd,
                    'output': sv_out2,
                }
            if f_bfree > int(float(free_space_ratio) * f_blocks):
                return {
                    'success': False,
                    'message': f"Disk free blocks still above threshold: f_bfree={f_bfree}, threshold={int(float(free_space_ratio) * f_blocks)}",
                    'command': sv_cmd,
                    'output': sv_out2,
                }

        rc, out2, _ = self.execute_command(host, f"df -h {quoted_mount} | tail -1")
        logger.info(f"[fill-disk] After fill: {out2.strip()}")
        return {
            'success': True,
            'message': f"Disk filled to ~{target_pct}%: {out2.strip()}",
            'command': cmd,
            'output': out2,
        }

    @allure.step("启动缓存节点（自定义参数）")
    def _step_start_cache_with_options(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """使用自定义 cache_dir 和 free_space_ratio 启动缓存节点

        参数:
            cache:             缓存节点名称，默认 cache1
            cache_dir:         缓存目录路径（覆盖 conf 中的配置）
            cache_size_mb:     缓存容量 MB，默认 40
            free_space_ratio:  磁盘剩余空间比例阈值，默认 0.10
            daemonize:         是否后台运行，默认 true
        """
        cache_name = params.get('cache', 'cache1')
        cache = self._get_cache_by_name(cache_name)
        if not cache:
            return {'success': False, 'message': f"Cache '{cache_name}' not found"}

        host = cache.host
        dingo_tool = self._get_dingo_tool(cache)
        conf_path = cache.remote_cache_conf_path
        if not conf_path:
            return {'success': False, 'message': f"No remote_cache_conf_path for {cache_name}"}
        ok, message_or_path = self._ensure_runtime_cache_conf(cache_name, cache)
        if not ok:
            return {'success': False, 'message': message_or_path}
        conf_path = message_or_path

        resource = self._disk_test_resources.get(self._disk_resource_key(cache_name))
        cache_dir = params.get('cache_dir') or (resource.get('cache_dir') if resource else '')
        cache_size_mb = params.get('cache_size_mb', 40)
        free_space_ratio = params.get('free_space_ratio', 0.10)
        daemonize = str(params.get('daemonize', True)).lower()

        if cache_dir:
            rc, stdout, stderr = self.execute_command(host, f"mkdir -p {shlex.quote(cache_dir)}", timeout=30)
            if rc != 0:
                return {
                    'success': False,
                    'message': f"Failed to create cache_dir {cache_dir}: {stderr or stdout}",
                    'output': stdout + stderr,
                }

        parts = [f"{dingo_tool} cache start --conf {conf_path}"]
        if cache_dir:
            parts.append(f"--cache_dir={shlex.quote(cache_dir)}")
        parts.append(f"--cache_size_mb={cache_size_mb}")
        parts.append(f"--free_space_ratio={free_space_ratio}")
        parts.append(f"--daemonize {daemonize}")
        cmd = ' '.join(parts)

        self.last_command = cmd
        logger.info(f"[start-cache-options] {host}: {cmd}")
        rc, stdout, stderr = self.execute_command(host, cmd)
        if rc != 0:
            return {'success': False, 'message': f"Cache start failed (rc={rc}): {stderr}",
                    'command': cmd, 'output': stdout + stderr}

        # 等待进程启动
        try:
            check_cmd = self._build_cache_ps_cmd(cache)
        except ValueError as exc:
            return {'success': False, 'message': str(exc), 'command': cmd, 'output': stdout + stderr}
        for attempt in range(5):
            time.sleep(2)
            rc2, out2, _ = self.execute_command(host, check_cmd)
            if rc2 == 0 and out2.strip():
                logger.info(f"[start-cache-options] Cache started (attempt {attempt+1})")
                self._remember_cache_start(cache_name, cache, 'conf', conf_path)
                return {'success': True, 'message': f"Cache started with free_space_ratio={free_space_ratio}",
                        'command': cmd, 'output': out2}
        return {'success': False, 'message': "Cache process not found after start",
                'command': cmd, 'output': stdout + stderr}

    @staticmethod
    def _parse_cache_var_value(stdout: str, var_name: str) -> str:
        """精确解析 /vars/<var_name> 输出，兼容单值和 key:value 两种格式。"""
        lines = [line.strip() for line in stdout.splitlines() if line.strip()]
        for line in lines:
            if ':' in line:
                key, value = line.split(':', 1)
                if key.strip() == var_name:
                    return value.strip()

            parts = line.split(None, 1)
            if len(parts) == 2 and parts[0].rstrip(':') == var_name:
                return parts[1].strip()

        if len(lines) == 1 and ':' not in lines[0] and len(lines[0].split()) == 1:
            return lines[0]

        return ''

    @allure.step("验证缓存节点 vars 值")
    def _step_check_cache_var(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """通过 HTTP API 查询缓存节点 vars，验证指定变量的值

        参数:
            cache:          缓存节点名称，默认 cache1
            var_name:       变量名，如 dingofs_disk_cache_0_cache_full
            timeout:        等待变量满足条件的最大秒数，默认 30

        verify 规则:
            expected_value: 期望的变量值（字符串匹配），如 "1"
        """
        cache_name = params.get('cache', 'cache1')
        cache = self._get_cache_by_name(cache_name)
        if not cache:
            return {'success': False, 'message': f"Cache '{cache_name}' not found"}

        host = cache.host
        conf = self._get_effective_remote_cache_conf(cache_name, cache, params)
        listen_ip = conf.get('--listen_ip', host)
        listen_port = conf.get('--listen_port', '9300')
        var_name = params.get('var_name', '')
        timeout = int(params.get('timeout', 30))

        if not var_name:
            return {'success': False, 'message': "var_name is required"}

        verify_dict = verify or {}
        expected = str(verify_dict.get('expected_value', ''))
        vars_url = f"http://{listen_ip}:{listen_port}/vars/{var_name}"
        cmd = f"curl -fsS --max-time 5 {shlex.quote(vars_url)}"
        self.last_command = cmd
        stdout = ''
        value = ''

        for attempt in range(max(1, timeout // 3)):
            time.sleep(3)
            rc, stdout, stderr = self.execute_command(host, cmd, timeout=10)
            if rc != 0 or not stdout.strip():
                value = ''
                logger.info(f"[check-var] {var_name} unavailable (rc={rc}, attempt {attempt+1})")
                continue
            value = self._parse_cache_var_value(stdout, var_name)
            logger.info(f"[check-var] {var_name} = {value!r} (attempt {attempt+1})")

            if expected and value == expected:
                return {
                    'success': True,
                    'message': f"{var_name} = {value} (expected={expected})",
                    'command': cmd,
                    'output': stdout,
                }
            elif not expected:
                return {'success': True, 'message': f"{var_name} = {value}", 'command': cmd, 'output': stdout}

        return {
            'success': False,
            'message': f"{var_name} = {value!r}, expected={expected!r} after {timeout}s",
            'command': cmd,
            'output': stdout,
        }

    @allure.step("验证缓存节点日志包含指定内容")
    def _step_check_cache_log(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """在缓存节点日志中搜索指定模式

        参数:
            cache:    缓存节点名称，默认 cache1
            log_dir:  日志目录（可选，默认从 conf 的 --log_dir 取）
            timeout:  等待日志出现的最大秒数，默认 30

        verify 规则:
            pattern:  必须包含的字符串（支持 grep 正则）
        """
        cache_name = params.get('cache', 'cache1')
        cache = self._get_cache_by_name(cache_name)
        if not cache:
            return {'success': False, 'message': f"Cache '{cache_name}' not found"}

        host = cache.host
        conf = self._get_effective_remote_cache_conf(cache_name, cache, params)
        log_dir = params.get('log_dir') or conf.get('--log_dir', '')
        if not log_dir:
            return {'success': False, 'message': "log_dir not configured"}

        verify_dict = verify or {}
        pattern = verify_dict.get('pattern', '')
        if not pattern:
            return {'success': False, 'message': "pattern is required in verify"}

        timeout = int(params.get('timeout', 30))
        regex = self._as_bool(verify_dict.get('regex'), False)
        grep_flag = "" if regex else "-F"
        log_glob = f"{shlex.quote(str(log_dir).rstrip('/'))}/dingo-cache.info.log.*"
        quoted_pattern = shlex.quote(str(pattern))
        cmd = (
            f"logs=$(ls -t {log_glob} 2>/dev/null | head -5); "
            f"test -n \"$logs\" && grep {grep_flag} -l -- {quoted_pattern} $logs 2>/dev/null"
        )
        self.last_command = cmd

        for attempt in range(max(1, timeout // 3)):
            time.sleep(3)
            rc, stdout, _ = self.execute_command(host, cmd, timeout=10)
            if stdout.strip():
                # 找到包含 pattern 的日志文件，取最近日志中的最后一条匹配行
                get_cmd = (
                    f"logs=$(ls -t {log_glob} 2>/dev/null | head -5); "
                    f"test -n \"$logs\" && grep {grep_flag} -- {quoted_pattern} $logs 2>/dev/null | tail -1"
                )
                _, last_match, _ = self.execute_command(host, get_cmd, timeout=10)
                logger.info(f"[check-log] Pattern '{pattern}' found: {last_match.strip()}")
                return {
                    'success': True,
                    'message': f"Log pattern found: {last_match.strip()}",
                    'command': cmd,
                    'output': last_match,
                }
            logger.info(f"[check-log] Pattern '{pattern}' not found yet (attempt {attempt+1})")

        return {
            'success': False,
            'message': f"Pattern '{pattern}' not found in logs after {timeout}s",
            'command': cmd,
        }

    @allure.step("清理测试磁盘")
    def _step_cleanup_test_disk(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """卸载并移除测试用 loop 设备

        参数:
            cache:     缓存节点名称，默认 cache1
            mount_dir: 可选；默认使用 setup_test_disk 自动分配的挂载目录
            img_path:  可选；默认使用 setup_test_disk 自动分配的镜像路径
        """
        cache_name = params.get('cache', 'cache1')
        cache = self._get_cache_by_name(cache_name)
        if not cache:
            return {'success': False, 'message': f"Cache '{cache_name}' not found"}

        key = self._disk_resource_key(cache_name)
        resource = self._disk_test_resources.get(key)
        if not resource:
            resource = self._get_disk_test_resource(cache_name, cache, params)

        result = self._cleanup_disk_test_resource(resource)
        self._disk_test_resources.pop(key, None)
        return result

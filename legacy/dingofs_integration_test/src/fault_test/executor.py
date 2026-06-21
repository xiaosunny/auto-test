"""DingoFS native fault test executor.

This executor is for fault scenarios that can be driven by the automation
framework itself, without relying on an external fault-injection project.
It reuses client/cache lifecycle and IO steps from ClientTestExecutor, and adds
cache-cluster specific verification steps used by fault_test_cases.
"""

import json
import shlex
import time
from typing import Any, Dict, List, Optional, Tuple

import allure
import yaml

from src.client_test.executor import ClientTestExecutor
from src.client_test.validation import ClientCaseValidator, ValidationSummary
from src.config.logger import get_logger
from src.config.models import RemoteCacheConfig
from src.test_runner.case_discovery import CaseDiscovery

logger = get_logger("fault_test")

ISOLATED_CACHE_GROUP_PREFIX = "client-empty-member-auto-"


class FaultTestExecutor(ClientTestExecutor):
    """Native fault scenario executor.

    The module intentionally drives fault scenarios through the automation
    framework itself so that fault_test_cases remain independent from external
    fault-injection tool configuration.
    """

    def __init__(self, env):
        super().__init__(env)
        self._extend_verify_schema()
        self._smoke_fast_cleanup = False

    def get_testcase_dir(self) -> str:
        return "testcases/fault_test_cases"

    def validate_cases(self, case_paths: List[str], strict_verify: bool = False) -> ValidationSummary:
        """Validate fault testcases and require the same case metadata as first-class modules."""
        case_items = []
        for case_path in case_paths:
            try:
                test_case = self.load_test_case(case_path)
                case_items.append((case_path, test_case, None))
            except Exception as exc:
                case_items.append((case_path, None, str(exc)))

        validator = ClientCaseValidator(
            handlers=self.get_step_handlers(),
            verify_registry=self.verify_registry,
            strict_verify=strict_verify,
            require_case_metadata=True,
        )
        return validator.validate_cases(case_items)

    def before_suite(self, case_paths: List[str]) -> Dict[str, Any]:
        """Fault cases manage cache lifecycle explicitly in testcase steps."""
        self._smoke_fast_cleanup = self._is_smoke_only_suite(case_paths)
        if self._smoke_fast_cleanup:
            cleanup = self._cleanup_stale_isolated_smoke_members()
            cleanup["message"] = "Fault smoke stale isolated cleanup: " + cleanup.get("message", "")
            return cleanup
        return {
            "success": True,
            "message": "Fault tests manage cache lifecycle in testcase steps",
        }

    @staticmethod
    def _is_smoke_only_suite(case_paths: List[str]) -> bool:
        if not case_paths:
            return False
        return all(CaseDiscovery._load_case_run_level(case_path) == "smoke" for case_path in case_paths)

    def _cleanup_stale_isolated_smoke_members(self) -> Dict[str, Any]:
        """Best-effort cleanup for old isolated smoke members without blocking smoke startup."""
        ok, members, cmd, output = self._list_cache_members()
        if not ok:
            logger.warning("[fault-smoke-cleanup] failed to list cache members; skip stale isolated cleanup")
            return {
                "success": True,
                "message": "Skipped stale isolated cleanup because cache member list failed",
                "command": cmd,
                "output": output,
            }

        isolated_members = [
            member for member in members
            if str(member.get("group_name") or "").startswith(ISOLATED_CACHE_GROUP_PREFIX)
        ]
        stale_ids = [
            str(member.get("member_id") or "")
            for member in isolated_members
            if str(member.get("member_id") or "")
            and self._member_state(member) not in (1, 2)
        ]
        deferred_count = sum(1 for member in isolated_members if self._member_state(member) in (1, 2))

        if not stale_ids:
            message = f"No stale offline isolated smoke members under prefix '{ISOLATED_CACHE_GROUP_PREFIX}'"
            if deferred_count:
                message += f"; deferred {deferred_count} active members"
            return {
                "success": True,
                "message": message,
                "command": cmd,
                "output": output,
            }

        cleanup = self._step_cleanup_cache_members({
            "member_ids": stale_ids,
            "timeout": 10,
            "wait_offline": False,
            "skip_active_without_wait": True,
        })
        if not cleanup.get("success", True):
            logger.warning(
                "[fault-smoke-cleanup] best-effort stale isolated cleanup failed: %s",
                cleanup.get("message", ""),
            )
            return {
                "success": True,
                "message": "Best-effort stale isolated cleanup failed: " + cleanup.get("message", ""),
                "command": cleanup.get("command", cmd),
                "output": cleanup.get("output", output),
            }
        if deferred_count:
            cleanup["message"] = cleanup.get("message", "") + f"; deferred {deferred_count} active members"
        return cleanup

    def load_test_case(self, yaml_path: str):
        """Load fault cases with cache-group substitution aware of isolated cache lifecycle."""
        with open(yaml_path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        reserved_keys = {"case_name", "desc", "steps"}
        self._fault_loading_case_metadata = {
            key: value
            for key, value in data.items()
            if key not in reserved_keys
        }
        try:
            return super().load_test_case(yaml_path)
        finally:
            self._fault_loading_case_metadata = {}

    def after_suite(self, suite_result=None) -> Dict[str, Any]:
        """Restore and verify the shared cache group after fault scenarios."""
        outputs = []

        restore = self._step_restore_cache_cluster({"timeout": 120})
        outputs.append(f"[restore_cache_cluster]\n{restore.get('message', '')}\n{restore.get('output', '')}")
        if not restore.get("success", True):
            return {
                "success": False,
                "message": "Fault suite failed to restore cache cluster: " + restore.get("message", ""),
                "command": restore.get("command", ""),
                "output": "\n".join(outputs),
            }

        stale_cleanup = self._cleanup_stale_fault_cache_members()
        outputs.append(
            f"[cleanup_stale_cache_members]\n"
            f"{stale_cleanup.get('message', '')}\n{stale_cleanup.get('output', '')}"
        )
        if not stale_cleanup.get("success", True):
            return {
                "success": False,
                "message": "Fault suite failed to clean stale cache members: "
                + stale_cleanup.get("message", ""),
                "command": stale_cleanup.get("command", ""),
                "output": "\n".join(outputs),
            }

        health = self._verify_shared_remote_cache_health(timeout=60, require_positive_weight=True)
        outputs.append(f"[remote_cache_health]\n{health.get('message', '')}\n{health.get('output', '')}")
        if not health.get("success", True):
            return {
                "success": False,
                "message": health.get("message", "Remote cache health check failed"),
                "command": health.get("command", ""),
                "output": "\n".join(outputs),
            }

        return {
            "success": True,
            "message": "Fault suite cache cluster health check passed",
            "command": health.get("command", ""),
            "output": "\n".join(outputs),
        }

    def get_step_handlers(self):
        handlers = super().get_step_handlers()
        handlers.update({
            "set_cache_weight": self._step_set_cache_weight,
            "verify_cache_node_usage": self._step_verify_cache_node_usage,
            "verify_cache_weight_ratio": self._step_verify_cache_weight_ratio,
            "wait_cache_members_online": self._step_wait_cache_members_online,
            "restore_cache_cluster": self._step_restore_cache_cluster,
        })
        return handlers

    def _extend_verify_schema(self) -> None:
        schemas = getattr(self.verify_registry, "_schemas", {})
        schemas.setdefault("verify_cache_member", set()).update({"member_weight"})
        schemas.setdefault("set_cache_weight", set())
        schemas.setdefault("verify_cache_weight_ratio", set())
        schemas.setdefault("restore_cache_cluster", set())
        schemas["verify_cache_node_usage"] = {"used_bytes_eq_0"}
        schemas["wait_cache_members_online"] = {"total_count", "online_count"}

    def _fault_cache_group_name(self, allow_remote_lookup: bool = False) -> str:
        groups = []
        if self.env and self.env.remote_caches:
            for cache in self.env.remote_caches:
                conf = cache.remote_cache_conf or {}
                group = str(
                    conf.get("--group_name")
                    or conf.get("--group.name")
                    or conf.get("group_name")
                    or ""
                ).strip()
                if group:
                    groups.append(group)

        unique_groups = sorted(set(groups))
        if len(unique_groups) == 1:
            return unique_groups[0]
        if unique_groups:
            logger.warning("Fault testcase found multiple local cache groups: %s", ", ".join(unique_groups))
            return unique_groups[0]
        if allow_remote_lookup:
            return self._default_remote_cache_group()
        return ""

    def _runtime_replacements(self) -> Dict[str, str]:
        replacements = super()._runtime_replacements()
        metadata = getattr(self, "_fault_loading_case_metadata", {}) or {}
        isolated_lifecycle = (
            not self._as_bool(metadata.get("shared_cache_group"), default=True)
            and str(metadata.get("cache_lifecycle") or "").strip().lower() == "isolated"
        )
        if isolated_lifecycle:
            isolated_group = replacements.get("${isolated_cache_group}", "")
            if isolated_group:
                replacements["${cache_group}"] = isolated_group
            return replacements

        cache_group = self._fault_cache_group_name(allow_remote_lookup=False)
        if cache_group:
            replacements["${cache_group}"] = cache_group
        return replacements

    def _substitute_fault_runtime_values(self, value: Any) -> Any:
        cache_group = self._fault_cache_group_name(allow_remote_lookup=True)
        if not cache_group:
            return value
        return self._substitute_runtime_values(value, {"${cache_group}": cache_group})

    def _adopt_existing_cache_member_id(self, cache_name: str) -> None:
        """Reuse an existing MDS member id for the cache endpoint when possible."""
        cache = self._get_cache_by_name(cache_name)
        if not cache or cache.member_id:
            return

        conf = self._get_effective_remote_cache_conf(cache)
        group_name = str(conf.get("--group_name") or self._default_remote_cache_group() or "").strip()
        listen_ip = str(conf.get("--listen_ip") or cache.host or "").strip()
        listen_port = str(conf.get("--listen_port") or "").strip()
        if not (group_name and listen_ip and listen_port):
            return

        ok, members, _, _ = self._list_cache_members()
        if not ok:
            return

        candidates = [
            member for member in members
            if str(member.get("group_name") or "") == group_name
            and str(member.get("ip") or "") == listen_ip
            and str(member.get("port") or "") == listen_port
            and str(member.get("member_id") or "")
        ]
        if not candidates:
            return

        def sort_key(member: Dict[str, Any]) -> Tuple[int, str]:
            state = self._member_state(member)
            state_rank = 0 if state == 1 else 1 if state == 2 else 2
            return state_rank, str(member.get("member_id") or "")

        member = sorted(candidates, key=sort_key)[0]
        cache.member_id = str(member.get("member_id") or "")
        logger.info(
            "[fault-cache] adopted existing member_id for %s: %s",
            cache_name,
            cache.member_id,
        )

    def _cleanup_stale_fault_cache_members(self) -> Dict[str, Any]:
        """Delete offline unexpected members left by cache restart in the fault suite."""
        resolved = self._resolve_managed_remote_cache_group()
        if not resolved.get("success", True):
            return resolved

        group_name = resolved.get("group_name", "")
        expected_members = self._expected_remote_cache_members(group_name)
        ok, members, cmd, output = self._list_cache_members()
        if not ok:
            return {
                "success": False,
                "message": "Failed to list cache members for stale cleanup",
                "command": cmd,
                "output": output,
            }

        group_members = [m for m in members if str(m.get("group_name") or "") == group_name]
        expected_ids = set()
        for expected in expected_members:
            expected_id = str(expected.get("member_id") or "")
            expected_ip = str(expected.get("listen_ip") or "")
            expected_port = str(expected.get("listen_port") or "")

            candidates = []
            if expected_id:
                candidates = [
                    m for m in group_members
                    if str(m.get("member_id") or "") == expected_id
                ]
            if not candidates and expected_ip and expected_port:
                candidates = [
                    m for m in group_members
                    if str(m.get("ip") or "") == expected_ip
                    and str(m.get("port") or "") == expected_port
                ]
            if candidates:
                candidates = sorted(
                    candidates,
                    key=lambda m: (
                        0 if self._member_state(m) == 1 else 1 if self._member_state(m) == 2 else 2,
                        str(m.get("member_id") or ""),
                    ),
                )
                expected_ids.add(str(candidates[0].get("member_id") or ""))

        stale_members = [
            member for member in group_members
            if str(member.get("member_id") or "") not in expected_ids
            and self._member_state(member) not in (1, 2)
        ]
        if not stale_members:
            return {
                "success": True,
                "message": f"No stale offline cache members in group '{group_name}'",
                "command": cmd,
                "output": output,
            }

        stale_ids = [str(member.get("member_id") or "") for member in stale_members]
        logger.info(
            "[fault-cache] cleaning stale offline members in group %s: %s",
            group_name,
            ", ".join(stale_id[:8] for stale_id in stale_ids),
        )
        return self._step_cleanup_cache_members({
            "group_name": group_name,
            "member_ids": stale_ids,
            "timeout": 30,
            "wait_offline": False,
        })

    def execute_step(self, step_name: str, params: Dict[str, Any], verify: Dict[str, Any]) -> Dict[str, Any]:
        params = self._substitute_fault_runtime_values(params)
        verify = self._substitute_fault_runtime_values(verify)
        return super().execute_step(step_name, params, verify)

    @allure.step("启动缓存节点")
    def _step_start_cache(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        cache_name = params.get("cache", "cache1")
        self._adopt_existing_cache_member_id(cache_name)
        result = super()._step_start_cache(params, verify)
        if result.get("success", True):
            self._mark_case_finalizer_done(f"cache-running:{cache_name}")
        return result

    @allure.step("停止缓存节点")
    def _step_stop_cache(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        cache_name = params.get("cache", "cache1")
        result = super()._step_stop_cache(params, verify)
        if result.get("success", True):
            self._register_case_finalizer(
                key=f"cache-running:{cache_name}",
                step_name="start_cache",
                desc=f"用例结束时恢复缓存节点 {cache_name}",
                callback=self._step_start_cache,
                params={"cache": cache_name},
            )
        return result

    def _cache_identity_from_params(self, params: Dict[str, Any]) -> Dict[str, Any]:
        cache_name = params.get("cache", "")
        cache = self._get_cache_by_name(cache_name) if cache_name else None
        conf = self._get_effective_remote_cache_conf(cache) if cache else {}
        explicit_group = params.get("group_name") or params.get("group")
        if explicit_group == "${cache_group}":
            explicit_group = self._fault_cache_group_name(allow_remote_lookup=True)

        group_name = (
            explicit_group
            or conf.get("--group_name")
            or self._default_remote_cache_group()
        )
        member_id = params.get("member_id") or (cache.member_id if cache else "") or conf.get("--id", "")
        ip = params.get("ip") or params.get("listen_ip") or conf.get("--listen_ip") or (cache.host if cache else "")
        port = params.get("port") or params.get("listen_port") or conf.get("--listen_port") or ""

        return {
            "cache_name": cache_name,
            "cache": cache,
            "group_name": str(group_name or ""),
            "member_id": str(member_id or ""),
            "ip": str(ip or ""),
            "port": str(port or ""),
        }

    def _list_cache_members(self) -> Tuple[bool, List[Dict[str, Any]], str, str]:
        dingo_tool = self.dingo_tool_path
        mds_host = self.mds_addr.split(",")[0].split(":")[0]
        cmd = f"{dingo_tool} cache member list --mdsaddr {shlex.quote(str(self.mds_addr))} --format json"
        self.last_command = cmd

        rc, stdout, stderr = self.execute_command(mds_host, cmd, timeout=30)
        output = stdout + stderr
        if rc != 0:
            return False, [], cmd, output

        try:
            data = json.loads(stdout)
        except (json.JSONDecodeError, TypeError) as exc:
            return False, [], cmd, f"{output}\nFailed to parse cache member list: {exc}"

        members = data.get("result", {}).get("members", [])
        if not isinstance(members, list):
            return False, [], cmd, f"{output}\nInvalid cache member list payload"
        return True, members, cmd, output

    @staticmethod
    def _member_matches_identity(member: Dict[str, Any], identity: Dict[str, Any]) -> bool:
        member_id = identity.get("member_id") or ""
        ip = identity.get("ip") or ""
        port = identity.get("port") or ""

        if member_id and str(member.get("member_id") or "") != member_id:
            return False
        if ip and str(member.get("ip") or "") != ip:
            return False
        if port and str(member.get("port") or "") != port:
            return False
        return True

    @staticmethod
    def _member_weight_value(member: Optional[Dict[str, Any]]) -> Optional[str]:
        if not member:
            return None
        value = member.get("weight")
        if value is None:
            return "0"
        return str(value)

    def _filter_group_members(
        self,
        members: List[Dict[str, Any]],
        params: Dict[str, Any],
        identity: Dict[str, Any] = None,
    ) -> List[Dict[str, Any]]:
        identity = identity or self._cache_identity_from_params(params)
        group_name = identity.get("group_name") or ""
        group_members = members
        if group_name:
            group_members = [m for m in members if str(m.get("group_name") or "") == group_name]

        if params.get("cache"):
            if params.get("member_id") or params.get("member_ids"):
                return [m for m in group_members if self._member_matches_identity(m, identity)]

            member_id = identity.get("member_id") or ""
            if member_id:
                matched = [m for m in group_members if str(m.get("member_id") or "") == member_id]
                if matched:
                    return matched

            ip = identity.get("ip") or ""
            port = identity.get("port") or ""
            if ip and port:
                matched = [
                    m for m in group_members
                    if str(m.get("ip") or "") == ip and str(m.get("port") or "") == port
                ]
                if matched:
                    return matched

            return [m for m in group_members if self._member_matches_identity(m, identity)]
        return self._filter_cache_members(group_members, params)

    def _resolve_cache_member(
        self,
        params: Dict[str, Any],
        timeout: int = 30,
    ) -> Tuple[bool, Dict[str, Any], str, str]:
        identity = self._cache_identity_from_params(params)
        deadline = time.time() + max(1, timeout)
        last_cmd = ""
        last_output = ""

        while True:
            ok, members, cmd, output = self._list_cache_members()
            last_cmd = cmd
            last_output = output
            if ok:
                candidates = self._filter_group_members(members, params, identity)
                if candidates:
                    member = dict(candidates[0])
                    return True, {
                        "cache_name": identity.get("cache_name", ""),
                        "cache": identity.get("cache"),
                        "group_name": member.get("group_name") or identity.get("group_name", ""),
                        "member_id": member.get("member_id") or identity.get("member_id", ""),
                        "ip": str(member.get("ip") or identity.get("ip", "")),
                        "port": str(member.get("port") or identity.get("port", "")),
                        "weight": member.get("weight"),
                        "state": member.get("state"),
                    }, cmd, output

            if time.time() >= deadline:
                label = identity.get("cache_name") or identity.get("member_id") or identity.get("ip") or "<unknown>"
                return False, {}, last_cmd, f"{last_output}\nCache member not found: {label}"
            time.sleep(5)

    @allure.step("设置缓存节点权重")
    def _step_set_cache_weight(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        weight = params.get("weight")
        if weight is None:
            return {"success": False, "message": "set_cache_weight requires weight"}

        ok, member, list_cmd, list_output = self._resolve_cache_member(
            params,
            timeout=int(params.get("timeout", 30)),
        )
        if not ok:
            return {
                "success": False,
                "message": "Failed to resolve cache member for set_cache_weight",
                "command": list_cmd,
                "output": list_output,
            }

        current_weight = member.get("weight")
        if current_weight is not None and not params.get("_skip_weight_finalizer"):
            restore_params = {
                "weight": current_weight,
                "_skip_weight_finalizer": True,
                "group_name": member.get("group_name", ""),
                "member_id": member.get("member_id", ""),
                "ip": member.get("ip", ""),
                "port": member.get("port", ""),
            }
            self._register_case_finalizer(
                key=f"cache-weight:{member.get('member_id', '')}",
                step_name="set_cache_weight",
                desc=f"用例结束时恢复缓存成员 {member.get('member_id', '')} 权重",
                callback=self._step_set_cache_weight,
                params=restore_params,
            )

        dingo_tool = self.dingo_tool_path
        mds_host = self.mds_addr.split(",")[0].split(":")[0]
        cmd = (
            f"{dingo_tool} cache member set "
            f"--memberid {shlex.quote(str(member['member_id']))} "
            f"--ip {shlex.quote(str(member['ip']))} "
            f"--port {shlex.quote(str(member['port']))} "
            f"--weight {shlex.quote(str(weight))} "
            f"--mdsaddr {shlex.quote(str(self.mds_addr))} --format json"
        )
        self.last_command = cmd
        logger.info(
            "[set-cache-weight] member=%s %s:%s weight=%s",
            member.get("member_id"),
            member.get("ip"),
            member.get("port"),
            weight,
        )
        rc, stdout, stderr = self.execute_command(mds_host, cmd, timeout=30)
        output = stdout + stderr
        if rc != 0:
            return {
                "success": False,
                "message": f"Failed to set cache weight (rc={rc}): {stderr}",
                "command": cmd,
                "output": output,
            }

        return {
            "success": True,
            "message": f"Cache member {member.get('member_id')} weight set to {weight}",
            "command": cmd,
            "output": output,
        }

    @allure.step("验证缓存组成员状态")
    def _step_verify_cache_member(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        verify_dict = verify or {}
        identity = self._cache_identity_from_params(params)
        group_label = identity.get("group_name") or "<all-groups>"
        timeout = int(params.get("timeout", 60))
        deadline = time.time() + max(1, timeout)

        last_cmd = ""
        last_output = ""
        group_members: List[Dict[str, Any]] = []
        target_member: Optional[Dict[str, Any]] = None
        total = 0
        online = -1

        while True:
            ok, members, cmd, output = self._list_cache_members()
            last_cmd = cmd
            last_output = output
            if ok:
                group_members = self._filter_group_members(members, params, identity)
                total = len(group_members)
                online = len([m for m in group_members if self._member_state(m) == 1])
                target_member = group_members[0] if group_members else None

                all_met = True
                if "total_count" in verify_dict:
                    all_met = all_met and self._check_expect(str(total), str(verify_dict["total_count"]))
                if "online_count" in verify_dict:
                    all_met = all_met and self._check_expect(str(online), str(verify_dict["online_count"]))
                if "member_weight" in verify_dict:
                    expected_weight = str(verify_dict["member_weight"])
                    actual_weight = self._member_weight_value(target_member) or ""
                    all_met = all_met and actual_weight == expected_weight
                if all_met:
                    break

            if time.time() >= deadline:
                break
            time.sleep(5)

        verify_results = []
        all_passed = True

        if "total_count" in verify_dict:
            expect = str(verify_dict["total_count"])
            passed = self._check_expect(str(total), expect)
            verify_results.append(f"total_count: actual={total}, expect={expect} -> {'PASS' if passed else 'FAIL'}")
            all_passed = all_passed and passed

        if "online_count" in verify_dict:
            expect = str(verify_dict["online_count"])
            passed = self._check_expect(str(online), expect)
            verify_results.append(f"online_count: actual={online}, expect={expect} -> {'PASS' if passed else 'FAIL'}")
            all_passed = all_passed and passed

        if "member_weight" in verify_dict:
            expect = str(verify_dict["member_weight"])
            actual = self._member_weight_value(target_member) if target_member else "<missing>"
            passed = actual == expect
            label = target_member.get("member_id", "") if target_member else identity.get("cache_name", "")
            verify_results.append(
                f"member_weight({label}): actual={actual}, expect={expect} -> {'PASS' if passed else 'FAIL'}"
            )
            all_passed = all_passed and passed

        summary = "\n".join(verify_results) if verify_results else f"total={total}, online={online}"
        if not all_passed:
            return {
                "success": False,
                "message": f"Cache member verify failed for group {group_label}:\n{summary}",
                "command": last_cmd,
                "output": f"{last_output}\n{summary}",
            }

        return {
            "success": True,
            "message": f"Cache member verified for group {group_label}: {summary}",
            "command": last_cmd,
            "output": f"{last_output}\n{summary}",
        }

    def _cache_endpoint(self, cache_name: str, params: Dict[str, Any] = None) -> Tuple[Optional[RemoteCacheConfig], str, str, str]:
        params = params or {}
        cache = self._get_cache_by_name(cache_name)
        if not cache:
            return None, "", "", ""
        conf = self._get_effective_remote_cache_conf(cache)
        ip = str(params.get("ip") or params.get("listen_ip") or conf.get("--listen_ip") or cache.host)
        port = str(params.get("port") or params.get("listen_port") or conf.get("--listen_port") or "9300")
        return cache, cache.host, ip, port

    @staticmethod
    def _parse_used_bytes(raw: str) -> int:
        total = 0
        for line in raw.splitlines():
            if "used_bytes" not in line or ":" not in line:
                continue
            try:
                total += int(line.rsplit(":", 1)[-1].strip())
            except ValueError:
                continue
        return total

    def _query_cache_used_bytes(self, host: str, ip: str, port: str) -> Tuple[bool, int, str, str]:
        vars_url = f"http://{ip}:{port}/vars/*disk_cache*used_bytes*"
        cmd = f"curl -s {shlex.quote(vars_url)}"
        rc, stdout, stderr = self.execute_command(host, cmd, timeout=10)
        output = stdout + stderr
        if rc != 0:
            return False, 0, cmd, output
        return True, self._parse_used_bytes(stdout), cmd, output

    @allure.step("验证缓存节点数据量")
    def _step_verify_cache_node_usage(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        cache_name = params.get("cache", "cache1")
        cache, host, ip, port = self._cache_endpoint(cache_name, params)
        if not cache:
            return {"success": False, "message": f"Cache '{cache_name}' not found"}

        timeout = int(params.get("timeout", 30))
        deadline = time.time() + max(1, timeout)
        verify_dict = verify or {}
        last_cmd = ""
        last_output = ""
        used_bytes = 0

        while True:
            ok, used_bytes, cmd, output = self._query_cache_used_bytes(host, ip, port)
            last_cmd = cmd
            last_output = output
            if ok:
                expect_zero = verify_dict.get("used_bytes_eq_0")
                if expect_zero is None:
                    break
                should_zero = self._as_bool(expect_zero, default=False)
                if (used_bytes == 0) == should_zero:
                    break

            if time.time() >= deadline:
                break
            time.sleep(5)

        expect_zero = verify_dict.get("used_bytes_eq_0")
        if expect_zero is not None:
            should_zero = self._as_bool(expect_zero, default=False)
            passed = (used_bytes == 0) == should_zero
            if not passed:
                relation = "=0" if should_zero else ">0"
                return {
                    "success": False,
                    "message": f"{cache_name} used_bytes={used_bytes}, expected {relation}",
                    "command": last_cmd,
                    "output": last_output,
                }

        return {
            "success": True,
            "message": f"{cache_name} used_bytes={used_bytes}",
            "command": last_cmd,
            "output": f"{last_output}\nused_bytes={used_bytes}",
        }

    def _host_for_cache_member(self, ip: str, port: str) -> str:
        if self.env and self.env.remote_caches:
            for cache in self.env.remote_caches:
                conf = self._get_effective_remote_cache_conf(cache)
                conf_ip = str(conf.get("--listen_ip") or cache.host)
                conf_port = str(conf.get("--listen_port") or "")
                if conf_ip == str(ip) and conf_port == str(port):
                    return cache.host
        return str(ip)

    @allure.step("验证缓存数据按权重比例分布")
    def _step_verify_cache_weight_ratio(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        group_name = str(params.get("group_name") or params.get("group") or self._default_remote_cache_group())
        tolerance = float(params.get("tolerance", 0.3))
        ok, members, cmd, output = self._list_cache_members()
        if not ok:
            return {
                "success": False,
                "message": "Failed to list cache members for weight ratio verification",
                "command": cmd,
                "output": output,
            }

        group_members = [
            m for m in members
            if (not group_name or str(m.get("group_name") or "") == group_name)
            and self._member_state(m) == 1
        ]
        if not group_members:
            return {
                "success": False,
                "message": f"No online members in cache group '{group_name}'",
                "command": cmd,
                "output": output,
            }

        total_weight = sum(int(m.get("weight") or 0) for m in group_members)
        if total_weight == 0:
            return {
                "success": False,
                "message": "Total cache member weight is 0, cannot compute ratio",
                "command": cmd,
                "output": output,
            }

        node_usage = []
        command_outputs = [output]
        for member in group_members:
            ip = str(member.get("ip") or "")
            port = str(member.get("port") or "")
            host = self._host_for_cache_member(ip, port)
            used_ok, used_bytes, used_cmd, used_output = self._query_cache_used_bytes(host, ip, port)
            command_outputs.append(f"$ {used_cmd}\n{used_output}")
            if not used_ok:
                return {
                    "success": False,
                    "message": f"Failed to query cache usage for {ip}:{port}",
                    "command": used_cmd,
                    "output": "\n".join(command_outputs),
                }
            node_usage.append({
                "member_id": member.get("member_id", ""),
                "ip": ip,
                "port": port,
                "weight": int(member.get("weight") or 0),
                "used_bytes": used_bytes,
            })

        total_used = sum(n["used_bytes"] for n in node_usage)
        if total_used == 0:
            return {
                "success": False,
                "message": "Total used_bytes is 0, no data cached",
                "command": cmd,
                "output": "\n".join(command_outputs),
            }

        lines = []
        all_passed = True
        for node in node_usage:
            expected_ratio = node["weight"] / total_weight
            actual_ratio = node["used_bytes"] / total_used
            deviation = abs(actual_ratio - expected_ratio)
            passed = deviation <= tolerance
            all_passed = all_passed and passed
            used_mb = node["used_bytes"] / (1024 * 1024)
            lines.append(
                f"{node['ip']}:{node['port']} weight={node['weight']} "
                f"used={used_mb:.1f}MB ratio={actual_ratio:.2f} "
                f"expected_ratio={expected_ratio:.2f} deviation={deviation:.2f} "
                f"-> {'PASS' if passed else 'FAIL'}"
            )

        summary = "\n".join(lines)
        if not all_passed:
            return {
                "success": False,
                "message": f"Cache weight ratio verify failed (tolerance={tolerance}):\n{summary}",
                "command": cmd,
                "output": "\n".join(command_outputs + [summary]),
            }

        return {
            "success": True,
            "message": f"Cache data distributed by weight (tolerance={tolerance}):\n{summary}",
            "command": cmd,
            "output": "\n".join(command_outputs + [summary]),
        }

    @allure.step("等待缓存成员在线")
    def _step_wait_cache_members_online(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        expected = params.get("online_count")
        if expected is None and self.env and self.env.remote_caches:
            expected = len(self.env.remote_caches)
        verify_dict = dict(verify or {})
        if expected is not None:
            verify_dict.setdefault("online_count", expected)
        return self._step_verify_cache_member(params, verify_dict)

    @allure.step("恢复缓存集群")
    def _step_restore_cache_cluster(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        if not self.env or not self.env.remote_caches:
            return {"success": True, "message": "No remote caches configured"}

        outputs = []
        errors = []
        for index, _ in enumerate(self.env.remote_caches, 1):
            cache_name = f"cache{index}"
            result = self._step_start_cache({"cache": cache_name})
            outputs.append(f"{cache_name}: {result.get('message', '')}\n{result.get('output', '')}")
            if not result.get("success", True):
                errors.append(f"{cache_name}: {result.get('message', '')}")

        if errors:
            return {
                "success": False,
                "message": "Failed to restore cache cluster: " + "; ".join(errors),
                "output": "\n".join(outputs),
            }

        verify_result = self._step_wait_cache_members_online({
            "group_name": params.get("group_name") or params.get("group") or self._default_remote_cache_group(),
            "timeout": params.get("timeout", 60),
        })
        outputs.append(verify_result.get("output", ""))
        if not verify_result.get("success", True):
            return {
                "success": False,
                "message": "Cache cluster started but online verification failed: " + verify_result.get("message", ""),
                "output": "\n".join(outputs),
            }

        return {
            "success": True,
            "message": "Cache cluster restored",
            "output": "\n".join(outputs),
        }

"""Tests for the native fault executor."""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from src.config.models import ClientConfig, EnvironmentConfig, RemoteCacheConfig
from src.fault_test.executor import FaultTestExecutor
from src.test_runner.case_discovery import CaseDiscovery


def build_env():
    env = EnvironmentConfig(mds_addr="mds-host:6700", dingo_tool_path="/bin/dingo")
    env.clients = [
        ClientConfig(host="client-host", mount_path="/mnt/fs", client_conf_path="/conf/client.conf"),
    ]
    env.remote_caches = [
        RemoteCacheConfig(
            host="cache-host-1",
            remote_cache_conf={
                "--id": "member-1",
                "--group_name": "test-gn",
                "--listen_ip": "10.0.0.1",
                "--listen_port": "9301",
            },
        ),
        RemoteCacheConfig(
            host="cache-host-2",
            remote_cache_conf={
                "--id": "member-2",
                "--group_name": "test-gn",
                "--listen_ip": "10.0.0.2",
                "--listen_port": "9302",
            },
        ),
        RemoteCacheConfig(
            host="cache-host-3",
            remote_cache_conf={
                "--id": "member-3",
                "--group_name": "test-gn",
                "--listen_ip": "10.0.0.3",
                "--listen_port": "9303",
            },
        ),
    ]
    return env


class RecordingFaultExecutor(FaultTestExecutor):
    def __init__(self, env):
        super().__init__(env)
        self.commands = []

    def execute_command(self, host, cmd, timeout=300):
        self.commands.append((host, cmd, timeout))
        if "cache member list" in cmd:
            return 0, json.dumps({
                "result": {
                    "members": [
                        {
                            "member_id": "member-1",
                            "group_name": "test-gn",
                            "ip": "10.0.0.1",
                            "port": 9301,
                            "state": 1,
                            "weight": 100,
                        },
                        {
                            "member_id": "member-2",
                            "group_name": "test-gn",
                            "ip": "10.0.0.2",
                            "port": 9302,
                            "state": 1,
                            "weight": 300,
                        },
                    ]
                }
            }), ""
        if "cache member set" in cmd:
            return 0, json.dumps({"result": {}}), ""
        return 0, "", ""


class ZeroWeightFaultExecutor(RecordingFaultExecutor):
    def execute_command(self, host, cmd, timeout=300):
        self.commands.append((host, cmd, timeout))
        if "cache member list" in cmd:
            return 0, json.dumps({
                "result": {
                    "members": [
                        {
                            "member_id": "member-1",
                            "group_name": "test-gn",
                            "ip": "10.0.0.1",
                            "port": 9301,
                            "state": 1,
                            "weight": None,
                        }
                    ]
                }
            }), ""
        return 0, "", ""


class StaleMemberFaultExecutor(FaultTestExecutor):
    def __init__(self, env):
        super().__init__(env)
        self.commands = []
        self.members = [
            {
                "member_id": "member-1",
                "group_name": "test-gn",
                "ip": "10.0.0.1",
                "port": 9301,
                "state": 1,
                "weight": 100,
            },
            {
                "member_id": "stale-member",
                "group_name": "test-gn",
                "ip": "10.0.0.1",
                "port": 9301,
                "state": 3,
                "weight": 100,
                "locked": True,
            },
        ]

    def execute_command(self, host, cmd, timeout=300):
        self.commands.append((host, cmd, timeout))
        if "cache member list" in cmd:
            return 0, json.dumps({"result": {"members": self.members}}), ""
        if "cache member delete " in cmd:
            member_id = cmd.split("cache member delete ", 1)[1].split()[0]
            self.members = [
                member for member in self.members
                if member.get("member_id") != member_id
            ]
            return 0, json.dumps({"result": {}}), ""
        if "cache member unlock" in cmd or "cache member leave" in cmd:
            return 0, json.dumps({"result": {}}), ""
        return 0, "", ""


class IsolatedStaleMemberFaultExecutor(StaleMemberFaultExecutor):
    def __init__(self, env):
        super().__init__(env)
        self.members = [
            {
                "member_id": "isolated-offline",
                "group_name": "client-empty-member-auto-old-run",
                "ip": "10.0.0.1",
                "port": 51001,
                "state": 3,
            },
            {
                "member_id": "isolated-active",
                "group_name": "client-empty-member-auto-current-run",
                "ip": "10.0.0.1",
                "port": 51002,
                "state": 1,
            },
            {
                "member_id": "member-1",
                "group_name": "test-gn",
                "ip": "10.0.0.1",
                "port": 9301,
                "state": 1,
                "weight": 100,
            },
        ]


class TestFaultExecutor(unittest.TestCase):
    def test_before_suite_does_not_manage_shared_remote_cache(self):
        executor = RecordingFaultExecutor(build_env())

        result = executor.before_suite(["/tmp/fault.yaml"])

        self.assertTrue(result["success"], result)
        self.assertEqual(executor.commands, [])

    def test_fault_case_substitutes_cache_group_from_env(self):
        executor = FaultTestExecutor(build_env())
        case_path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "testcases/fault_test_cases/cache_cluster/shrink_cache_node.yaml",
        )

        test_case = executor.load_test_case(case_path)
        serialized = json.dumps(test_case.steps, ensure_ascii=False)

        self.assertNotIn("${cache_group}", serialized)
        self.assertIn("test-gn", serialized)

    def test_fault_cache_cluster_cases_validate(self):
        executor = FaultTestExecutor(build_env())
        case_paths = CaseDiscovery.discover_cases(executor.get_testcase_dir(), "cache_cluster")

        self.assertEqual(len(case_paths), 5)
        summary = executor.validate_cases(case_paths, strict_verify=True)

        self.assertTrue(summary.success, "\n".join(issue.format() for issue in summary.issues))

    def test_fault_isolated_cache_group_cases_validate(self):
        executor = FaultTestExecutor(build_env())
        case_paths = CaseDiscovery.discover_cases(executor.get_testcase_dir(), "isolated_cache_group")

        self.assertEqual(len(case_paths), 1)
        summary = executor.validate_cases(case_paths, strict_verify=True)

        self.assertTrue(summary.success, "\n".join(issue.format() for issue in summary.issues))

    def test_fault_smoke_case_uses_single_cache_node(self):
        executor = FaultTestExecutor(build_env())
        case_path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "testcases/fault_test_cases/isolated_cache_group/single_node/shrink_cache_node_smoke.yaml",
        )

        test_case = executor.load_test_case(case_path)
        serialized = json.dumps(test_case.steps, ensure_ascii=False)

        self.assertIn('"cache": "cache1"', serialized)
        self.assertNotIn('"cache": "cache2"', serialized)
        self.assertNotIn('"cache": "cache3"', serialized)
        self.assertIn("client-empty-member-auto-", serialized)
        self.assertNotIn("test-gn", serialized)

    def test_fault_cleanup_removes_stale_offline_member(self):
        env = EnvironmentConfig(mds_addr="mds-host:6700", dingo_tool_path="/bin/dingo")
        env.remote_caches = [
            RemoteCacheConfig(
                host="cache-host-1",
                remote_cache_conf={
                    "--id": "member-1",
                    "--group_name": "test-gn",
                    "--listen_ip": "10.0.0.1",
                    "--listen_port": "9301",
                },
            ),
        ]
        executor = StaleMemberFaultExecutor(env)

        result = executor._cleanup_stale_fault_cache_members()

        self.assertTrue(result["success"], result)
        self.assertEqual(
            [member["member_id"] for member in executor.members],
            ["member-1"],
        )
        command_text = "\n".join(cmd for _, cmd, _ in executor.commands)
        self.assertIn("cache member delete stale-member", command_text)

    def test_fault_smoke_before_suite_cleans_offline_isolated_members_only(self):
        executor = IsolatedStaleMemberFaultExecutor(build_env())
        with tempfile.TemporaryDirectory() as tmpdir:
            case_path = os.path.join(tmpdir, "smoke.yaml")
            with open(case_path, "w", encoding="utf-8") as f:
                f.write("case_name: smoke\nrun_level: smoke\nsteps: []\n")

            result = executor.before_suite([case_path])

        self.assertTrue(result["success"], result)
        self.assertEqual(
            [member["member_id"] for member in executor.members],
            ["isolated-active", "member-1"],
        )
        command_text = "\n".join(cmd for _, cmd, _ in executor.commands)
        self.assertIn("cache member delete isolated-offline", command_text)
        self.assertNotIn("cache member delete isolated-active", command_text)
        self.assertNotIn("cache member delete member-1", command_text)

    def test_fault_run_level_filter_is_exact_by_default(self):
        testcase_dir = "testcases/fault_test_cases"

        smoke = CaseDiscovery.discover_cases(testcase_dir, "cache_cluster", run_level="smoke")
        regression = CaseDiscovery.discover_cases(testcase_dir, "cache_cluster", run_level="regression")
        nightly = CaseDiscovery.discover_cases(testcase_dir, "cache_cluster", run_level="nightly")
        isolated_smoke = CaseDiscovery.discover_cases(testcase_dir, "isolated_cache_group", run_level="smoke")

        self.assertEqual(len(smoke), 0)
        self.assertEqual(len(regression), 3)
        self.assertEqual(len(nightly), 2)
        self.assertEqual(len(isolated_smoke), 1)
        self.assertTrue(set(smoke).isdisjoint(set(regression)))
        self.assertTrue(set(regression).isdisjoint(set(nightly)))

    def test_fault_run_level_filter_accepts_comma_separated_levels(self):
        testcase_dir = "testcases/fault_test_cases"

        regression_nightly = CaseDiscovery.discover_cases(
            testcase_dir,
            "cache_cluster",
            run_level="regression,nightly",
        )

        self.assertEqual(len(regression_nightly), 5)
        self.assertEqual(
            {
                CaseDiscovery._load_case_run_level(path)
                for path in regression_nightly
            },
            {"regression", "nightly"},
        )

    def test_fault_validate_cases_requires_metadata(self):
        executor = FaultTestExecutor(build_env())
        with tempfile.TemporaryDirectory() as tmpdir:
            case_path = os.path.join(tmpdir, "missing_metadata.yaml")
            with open(case_path, "w", encoding="utf-8") as f:
                f.write(
                    "case_name: missing metadata\n"
                    "steps:\n"
                    "- step_name: mount_client\n"
                    "  parameter:\n"
                    "    client: fs1\n"
                )

            summary = executor.validate_cases([case_path], strict_verify=True)

        messages = [issue.message for issue in summary.errors]
        self.assertIn("case_id is required", messages)
        self.assertIn("run_level is required", messages)

    def test_fault_executor_uses_native_cache_weight_steps(self):
        executor = RecordingFaultExecutor(build_env())

        result = executor.execute_step(
            "set_cache_weight",
            {"cache": "cache1", "weight": 600},
            {},
        )

        self.assertTrue(result["success"], result)
        commands = [cmd for _, cmd, _ in executor.commands]
        self.assertTrue(any("cache member list" in cmd for cmd in commands))
        self.assertTrue(any("cache member set" in cmd and "--weight 600" in cmd for cmd in commands))
        self.assertFalse(any("chaos_tool" in cmd or "chaos_clients" in cmd for cmd in commands))

    def test_fault_verify_cache_member_supports_member_weight(self):
        executor = RecordingFaultExecutor(build_env())

        result = executor.execute_step(
            "verify_cache_member",
            {"group_name": "test-gn", "cache": "cache1"},
            {"member_weight": 100},
        )

        self.assertTrue(result["success"], result)

    def test_fault_verify_cache_member_treats_null_weight_as_zero(self):
        executor = ZeroWeightFaultExecutor(build_env())

        result = executor.execute_step(
            "verify_cache_member",
            {"group_name": "test-gn", "cache": "cache1"},
            {"member_weight": 0},
        )

        self.assertTrue(result["success"], result)


if __name__ == "__main__":
    unittest.main()

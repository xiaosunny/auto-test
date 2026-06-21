"""Tests for cache node executor config resolution."""

import json
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from src.cache_node_test.executor import (
    CACHE_NODE_GROUP_PREFIX,
    CACHE_NODE_RUNTIME_PORT_END,
    CACHE_NODE_RUNTIME_PORT_START,
    CacheNodeTestExecutor,
)
from src.config.models import EnvironmentConfig, RemoteCacheConfig
from src.test_runner import command_executor
from src.test_runner.models import TestCase


class RecordingCacheNodeExecutor(CacheNodeTestExecutor):
    def __init__(self, env, remote_conf_text=''):
        super().__init__(env)
        self.remote_conf_text = remote_conf_text
        self.commands = []

    def execute_command(self, host, cmd, timeout=300):
        self.commands.append((host, cmd, timeout))
        if cmd.startswith('cat '):
            return 0, self.remote_conf_text, ''
        if cmd.startswith('ss -Htan '):
            return 1, '', ''
        return 0, '', ''


class DiskRecordingCacheNodeExecutor(RecordingCacheNodeExecutor):
    def execute_command(self, host, cmd, timeout=300):
        self.commands.append((host, cmd, timeout))
        if cmd.startswith('cat '):
            return 0, self.remote_conf_text, ''
        if cmd.startswith('ss -Htan '):
            return 1, '', ''
        if 'sudo losetup -f --show' in cmd:
            return 0, '/dev/loop7\n', ''
        if cmd.startswith('df -h '):
            return 0, 'Filesystem Size Used Avail Use% Mounted on\n/dev/loop7 500M 450M 50M 90% /runtime/mount\n', ''
        if cmd.startswith('df -B1 '):
            return 0, '/dev/loop7 524288000 104857600 419430400 20% /runtime/mount\n', ''
        if "os.statvfs" in cmd:
            return 0, '128000 64000 64000 4096\n', ''
        if "grep '/dingo-cache'" in cmd:
            return 0, 'user 123 1 0 00:00 ? 00:00:00 /dingo-cache --conf runtime\n', ''
        return 0, '', ''


class FillCeilDiskRecordingExecutor(DiskRecordingCacheNodeExecutor):
    def __init__(self, env, remote_conf_text=''):
        super().__init__(env, remote_conf_text)
        self.statvfs_calls = 0

    def execute_command(self, host, cmd, timeout=300):
        if "os.statvfs" in cmd:
            self.commands.append((host, cmd, timeout))
            self.statvfs_calls += 1
            if self.statvfs_calls == 1:
                return 0, '128000 64000 64000 4096\n', ''
            return 0, '128000 10000 10000 4096\n', ''
        return super().execute_command(host, cmd, timeout)


class LogRecordingCacheNodeExecutor(RecordingCacheNodeExecutor):
    def execute_command(self, host, cmd, timeout=300):
        self.commands.append((host, cmd, timeout))
        if cmd.startswith('cat '):
            return 0, self.remote_conf_text, ''
        if cmd.startswith('ss -Htan '):
            return 1, '', ''
        if 'grep ' in cmd and ' -l ' in cmd:
            return 0, '/runtime/log/dingo-cache.info.log.2\n', ''
        if 'grep ' in cmd and 'tail -1' in cmd:
            return 0, 'Disk usage is so high, stop(cache=Y)\n', ''
        return 0, '', ''


class CleanupRecordingCacheNodeExecutor(RecordingCacheNodeExecutor):
    def __init__(self, env, member_snapshots):
        super().__init__(env)
        self.member_snapshots = list(member_snapshots)
        self.dingo_commands = []

    def _list_cache_members_raw(self):
        if self.member_snapshots:
            members = self.member_snapshots.pop(0)
        else:
            members = []
        return None, members, 'member-list-output'

    def _run_dingo_cmd(self, cmd):
        self.dingo_commands.append(cmd)
        return 0, '{"error":{"code":0,"description":"success"}}', ''


class MemberListRecordingExecutor(RecordingCacheNodeExecutor):
    def __init__(self, env, members):
        super().__init__(env)
        self.members = members
        self.dingo_commands = []

    def _run_dingo_cmd(self, cmd):
        self.dingo_commands.append(cmd)
        return 0, json.dumps({'result': {'members': self.members}}), ''


class NegativeStartRecordingExecutor(RecordingCacheNodeExecutor):
    def __init__(
        self,
        env,
        start_rc=1,
        start_stdout='',
        start_stderr='start failed',
        process_running=False,
        members=None,
        remote_conf_text='',
    ):
        super().__init__(env, remote_conf_text=remote_conf_text)
        self.start_rc = start_rc
        self.start_stdout = start_stdout
        self.start_stderr = start_stderr
        self.process_running = process_running
        self.members = members or []
        self.cleanup_calls = []

    def execute_command(self, host, cmd, timeout=300):
        self.commands.append((host, cmd, timeout))
        if cmd.startswith('cat '):
            return 0, self.remote_conf_text, ''
        if cmd.startswith('ss -Htan '):
            return 1, '', ''
        if 'xargs -r kill' in cmd:
            return 0, '', ''
        if ' cache start ' in cmd:
            return self.start_rc, self.start_stdout, self.start_stderr
        if "grep '/dingo-cache'" in cmd:
            if self.process_running:
                return 0, 'tester 123 1 0 00:00 ? 00:00:00 /dingo-cache candidate\n', ''
            return 1, '', ''
        if cmd.startswith('rm -rf ') or cmd.startswith('mkdir -p ') or cmd.startswith('chmod '):
            return 0, '', ''
        return 0, '', ''

    def _list_cache_members_raw(self):
        return None, self.members, 'member-list-output'

    def _cleanup_mds_cache_members(self, *args, **kwargs):
        self.cleanup_calls.append((args, kwargs))
        return {'success': True, 'message': 'cleanup ok', 'output': 'cleanup-output'}


class FailureReasonLogExecutor(NegativeStartRecordingExecutor):
    def __init__(self, env, stdout_match='', error_matches=None, date_epoch=1000):
        super().__init__(env, start_rc=0, start_stdout='', start_stderr='')
        self.stdout_match = stdout_match
        self.error_matches = error_matches or []
        self.date_epoch = date_epoch

    def execute_command(self, host, cmd, timeout=300):
        self.commands.append((host, cmd, timeout))
        if cmd == 'date +%s':
            return 0, f'{self.date_epoch}\n', ''
        if cmd.startswith('find ') and "*.stdout" in cmd:
            return 0, '/runtime/log/start-failed.stdout\n', ''
        if cmd.startswith('find ') and "*ERROR*" in cmd:
            return 0, '/runtime/log/dingo-cache.ERROR\n', ''
        if cmd.startswith('grep -i -F -H') and 'start-failed.stdout' in cmd:
            if self.stdout_match:
                return 0, self.stdout_match + '\n', ''
            return 1, '', ''
        if cmd.startswith('grep -i -F -H') and 'dingo-cache.ERROR' in cmd:
            if self.error_matches:
                return 0, '\n'.join(self.error_matches) + '\n', ''
            return 1, '', ''
        return super().execute_command(host, cmd, timeout)


class DingoErrorRecordingExecutor(RecordingCacheNodeExecutor):
    def _run_dingo_cmd(self, cmd):
        return 0, '{"error":{"code":1,"description":"mds rejected"}}', ''


class FailingCaseCleanupExecutor(RecordingCacheNodeExecutor):
    def __init__(self, env, cleanup_delete_success=True):
        super().__init__(env)
        self.cleanup_delete_success = cleanup_delete_success
        self.dingo_commands = []
        self.deleted = False

    def load_test_case(self, yaml_path):
        return TestCase(
            case_name='remote_cache_10pct_threshold',
            desc='failing cache node disk case',
            steps=[
                {
                    'step_name': 'fail_step',
                    'desc': 'fail before yaml cleanup steps',
                    'parameter': {},
                    'verify': {},
                }
            ],
        )

    def get_step_handlers(self):
        handlers = super().get_step_handlers()
        handlers['fail_step'] = lambda params, verify=None: {'success': False, 'message': 'intentional failure'}
        return handlers

    def _pre_test_cleanup(self):
        return {'success': True, 'message': 'pre-cleanup skipped in test'}

    def _list_cache_members_raw(self):
        if self.deleted:
            return None, [], 'member-list-output'

        cache = self.env.remote_caches[0]
        conf = cache.remote_cache_conf or {}
        return None, [
            {
                'member_id': cache.member_id,
                'ip': conf.get('--listen_ip', '10.0.0.1'),
                'port': conf.get('--listen_port', '50020'),
                'group_name': self.runtime_cache_group,
                'state': 3,
                'locked': False,
            }
        ], 'member-list-output'

    def _run_dingo_cmd(self, cmd):
        self.dingo_commands.append(cmd)
        if 'cache member delete' in cmd:
            if not self.cleanup_delete_success:
                return 0, '{"error":{"code":1,"description":"delete failed"}}', ''
            self.deleted = True
        return 0, '{"error":{"code":0,"description":"success"}}', ''


class TestCacheNodeExecutorConfResolution(unittest.TestCase):
    def _env(self):
        env = EnvironmentConfig()
        env.mds_addr = '10.0.0.1:26900'
        env.remote_caches = [
            RemoteCacheConfig(
                host='cache-host',
                remote_cache_conf_path='/etc/dingo-cache.conf',
                remote_cache_conf={
                    '--id': 'yaml-id',
                    '--group_name': 'yaml-group',
                    '--listen_ip': '10.0.0.1',
                    '--listen_port': '50020',
                },
            )
        ]
        return env

    def test_smoke_only_before_suite_uses_fast_mds_cleanup(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            case_path = os.path.join(tmpdir, 'smoke.yaml')
            with open(case_path, 'w', encoding='utf-8') as f:
                f.write('case_name: smoke\nrun_level: smoke\nsteps: []\n')

            executor = NegativeStartRecordingExecutor(self._env())
            result = executor.before_suite([case_path])

        self.assertTrue(result['success'])
        self.assertEqual(len(executor.cleanup_calls), 1)
        _, kwargs = executor.cleanup_calls[0]
        self.assertFalse(kwargs['wait_offline'])
        self.assertEqual(kwargs['timeout'], 10)
        self.assertFalse(kwargs['strict'])
        self.assertTrue(kwargs['skip_active_without_wait'])

    def test_regression_before_suite_keeps_strict_mds_cleanup(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            case_path = os.path.join(tmpdir, 'regression.yaml')
            with open(case_path, 'w', encoding='utf-8') as f:
                f.write('case_name: regression\nrun_level: regression\nsteps: []\n')

            executor = NegativeStartRecordingExecutor(self._env())
            result = executor.before_suite([case_path])

        self.assertTrue(result['success'])
        self.assertEqual(len(executor.cleanup_calls), 1)
        _, kwargs = executor.cleanup_calls[0]
        self.assertTrue(kwargs['wait_offline'])
        self.assertEqual(kwargs['timeout'], 90)
        self.assertFalse(kwargs['strict'])
        self.assertNotIn('skip_active_without_wait', kwargs)

    def test_execute_command_respects_dry_run_with_ssh_user(self):
        env = self._env()
        env.ssh_user = 'tester'
        executor = CacheNodeTestExecutor(env)

        command_executor.set_dry_run(True)
        try:
            rc, stdout, stderr = executor.execute_command('cache-host', 'whoami')
        finally:
            command_executor.set_dry_run(False)

        self.assertEqual(rc, 0)
        self.assertEqual(stdout, 'dry_run')
        self.assertEqual(stderr, '')

    def test_parse_flagfile_remote_cache_conf(self):
        text = """
        --id=remote-id
        --group_name remote-group
        --listen_ip: 10.0.0.2
        --listen_port=50021
        """

        conf = CacheNodeTestExecutor._parse_remote_cache_conf_text(text)

        self.assertEqual(conf['--id'], 'remote-id')
        self.assertEqual(conf['--group_name'], 'remote-group')
        self.assertEqual(conf['--listen_ip'], '10.0.0.2')
        self.assertEqual(conf['--listen_port'], '50021')

    def test_parse_flagfile_remote_cache_conf_converts_legacy_loglevel(self):
        conf = CacheNodeTestExecutor._parse_remote_cache_conf_text("--loglevel=9\n")

        self.assertNotIn('--loglevel', conf)
        self.assertEqual(conf['--log_v'], '9')

    def test_conf_mode_reads_remote_cache_conf_path(self):
        executor = RecordingCacheNodeExecutor(
            self._env(),
            remote_conf_text="--id=remote-id\n--listen_ip=10.0.0.2\n",
        )
        cache = executor.env.remote_caches[0]
        executor._remember_cache_start('cache1', cache, 'conf', '/etc/dingo-cache.conf')

        conf = executor._get_effective_remote_cache_conf('cache1', cache, {})

        self.assertEqual(conf['--id'], 'remote-id')
        self.assertEqual(conf['--listen_ip'], '10.0.0.2')
        self.assertEqual(executor.commands[0][1], 'cat /etc/dingo-cache.conf')

    def test_args_mode_uses_start_args_before_yaml(self):
        executor = RecordingCacheNodeExecutor(self._env())
        cache = executor.env.remote_caches[0]
        executor._remember_cache_start('cache1', cache, 'args', args_dict={'--id': 'args-id'})

        conf = executor._get_effective_remote_cache_conf('cache1', cache, {})

        self.assertEqual(conf['--id'], 'args-id')
        self.assertEqual(executor.commands, [])

    def test_runtime_namespace_is_cache_node_scoped(self):
        executor = RecordingCacheNodeExecutor(self._env())

        executor._prepare_runtime_cache_namespace('/tmp/cache_start_with_conf.yaml')

        cache = executor.env.remote_caches[0]
        group_name = cache.remote_cache_conf['--group_name']
        self.assertTrue(group_name.startswith(f'{executor._cache_node_group_prefix()}-'))
        self.assertEqual(executor.runtime_cache_group, group_name)
        self.assertEqual(cache.remote_cache_conf['--id'], cache.member_id)
        self.assertNotEqual(cache.member_id, 'yaml-id')
        self.assertIn(group_name, cache.remote_cache_conf_path)
        self.assertTrue(cache.remote_cache_conf_path.endswith('/cache1.conf'))
        listen_port = int(cache.remote_cache_conf['--listen_port'])
        self.assertGreaterEqual(listen_port, CACHE_NODE_RUNTIME_PORT_START)
        self.assertLessEqual(listen_port, CACHE_NODE_RUNTIME_PORT_END)
        self.assertNotEqual(listen_port, 50020)

    def test_runtime_tmp_root_is_scoped_by_run_as_user(self):
        env = self._env()
        env.run_as_user = 'jenkins'
        executor = RecordingCacheNodeExecutor(env)

        executor._prepare_runtime_cache_namespace('/tmp/cache_start_with_conf.yaml')

        self.assertTrue(executor._runtime_tmp_dir.startswith('/tmp/dingofs-cache-node-tests-jenkins/'))
        self.assertIn('/tmp/dingofs-cache-node-tests-jenkins/', executor.env.remote_caches[0].remote_cache_conf_path)

    def test_runtime_group_prefix_is_environment_scoped(self):
        env_a = self._env()
        env_a.name = 'env_40_dingofs'
        env_a.mds_addr = '10.220.32.40:26900,10.220.32.41:26900,10.220.32.42:26900'
        env_b = self._env()
        env_b.name = 'env_40_dingofs-tikv'
        env_b.mds_addr = '10.220.32.40:26100,10.220.32.41:26100,10.220.32.42:26100'

        executor_a = RecordingCacheNodeExecutor(env_a)
        executor_b = RecordingCacheNodeExecutor(env_b)

        prefix_a = executor_a._cache_node_group_prefix()
        prefix_b = executor_b._cache_node_group_prefix()

        self.assertNotEqual(prefix_a, prefix_b)
        self.assertTrue(prefix_a.startswith(f'{CACHE_NODE_GROUP_PREFIX}-'))
        self.assertTrue(prefix_b.startswith(f'{CACHE_NODE_GROUP_PREFIX}-'))
        self.assertFalse(prefix_a.startswith(prefix_b))
        self.assertFalse(prefix_b.startswith(prefix_a))

        executor_a._prepare_runtime_cache_namespace('/tmp/cache_start_with_conf.yaml')
        executor_b._prepare_runtime_cache_namespace('/tmp/cache_start_with_conf.yaml')
        self.assertTrue(executor_a.runtime_cache_group.startswith(f'{prefix_a}-'))
        self.assertTrue(executor_b.runtime_cache_group.startswith(f'{prefix_b}-'))

    def test_before_suite_runs_stale_prefix_cleanup_and_case_pre_cleanup_skips(self):
        executor = RecordingCacheNodeExecutor(self._env())

        result = executor.before_suite(['/tmp/cache_start_with_conf.yaml'])
        command_count = len(executor.commands)
        pre_cleanup = executor._pre_test_cleanup()

        self.assertTrue(result['success'])
        self.assertTrue(executor._defer_mds_cleanup)
        self.assertTrue(pre_cleanup['success'])
        self.assertEqual(len(executor.commands), command_count)
        joined = '\n'.join(cmd for _, cmd, _ in executor.commands)
        self.assertIn(f"grep '{executor._cache_node_group_prefix()}'", joined)

    def test_runtime_port_base_is_derived_from_runtime_id(self):
        bases = {
            CacheNodeTestExecutor._runtime_port_base(f'20260512120000-{i:08x}', 3)
            for i in range(8)
        }

        self.assertGreater(len(bases), 1)
        for base in bases:
            self.assertGreaterEqual(base, CACHE_NODE_RUNTIME_PORT_START)
            self.assertLessEqual(base + 2, CACHE_NODE_RUNTIME_PORT_END)

    def test_runtime_port_allocator_skips_occupied_bucket(self):
        env = self._env()
        env.remote_caches.append(RemoteCacheConfig(
            host='cache-host-2',
            remote_cache_conf={'--listen_ip': '10.0.0.2', '--listen_port': '50020'},
        ))
        executor = RecordingCacheNodeExecutor(env)
        initial_base = executor._runtime_port_base('fixed-runtime', len(env.remote_caches))

        def fake_in_use(host, port):
            return int(port) in {initial_base, initial_base + 1}

        with patch.object(executor, '_is_tcp_port_in_use', side_effect=fake_in_use):
            allocated = executor._allocate_runtime_port_base('fixed-runtime', env.remote_caches)

        self.assertNotEqual(allocated, initial_base)
        self.assertGreaterEqual(allocated, CACHE_NODE_RUNTIME_PORT_START)
        self.assertLessEqual(allocated + 1, CACHE_NODE_RUNTIME_PORT_END)

    def test_runtime_port_range_stays_below_default_ephemeral_start(self):
        self.assertEqual(CACHE_NODE_RUNTIME_PORT_START, 30000)
        self.assertLess(CACHE_NODE_RUNTIME_PORT_END, 32768)

    def test_tcp_port_check_uses_all_tcp_states(self):
        executor = RecordingCacheNodeExecutor(self._env())

        self.assertFalse(executor._is_tcp_port_in_use('cache-host', 30032))

        self.assertEqual(len(executor.commands), 1)
        self.assertIn("ss -Htan", executor.commands[0][1])

    def test_runtime_port_allocator_does_not_reuse_reserved_bucket_in_suite(self):
        executor = RecordingCacheNodeExecutor(self._env())

        first = executor._allocate_runtime_port_base('fixed-runtime', executor.env.remote_caches)
        second = executor._allocate_runtime_port_base('fixed-runtime', executor.env.remote_caches)

        self.assertNotEqual(second, first)
        self.assertIn(first, executor._runtime_port_bases_in_use)
        self.assertIn(second, executor._runtime_port_bases_in_use)

    def test_placeholder_substitution_uses_runtime_group(self):
        executor = RecordingCacheNodeExecutor(self._env())
        executor._prepare_runtime_cache_namespace('/tmp/list_cache_members.yaml')

        value = executor._substitute_runtime_values(
            {'group': '${cache_group}', 'nested': ['${cache_group}']},
            {'${cache_group}': executor.runtime_cache_group},
        )

        self.assertEqual(value['group'], executor.runtime_cache_group)
        self.assertEqual(value['nested'], [executor.runtime_cache_group])

    def test_cleanup_refuses_client_protected_group(self):
        executor = RecordingCacheNodeExecutor(self._env())

        result = executor._step_cleanup_cache_members({'group': 'client-gn-auto'})

        self.assertFalse(result['success'])
        self.assertIn('protected cache group', result['message'])
        self.assertEqual(executor.commands, [])

    def test_runtime_conf_is_written_with_dynamic_group(self):
        executor = RecordingCacheNodeExecutor(
            self._env(),
            remote_conf_text=(
                "--cache_size_mb=1024\n"
                "--listen_ip=10.0.0.2\n"
                "--cache_dir=/data/cache\n"
                "--log_dir=/data/log\n"
            ),
        )
        executor._prepare_runtime_cache_namespace('/tmp/cache_start_with_conf.yaml')
        cache = executor.env.remote_caches[0]

        ok, conf_path = executor._ensure_runtime_cache_conf('cache1', cache)

        self.assertTrue(ok)
        self.assertEqual(conf_path, cache.remote_cache_conf_path)
        write_commands = [cmd for _, cmd, _ in executor.commands if 'printf %s' in cmd]
        self.assertEqual(len(write_commands), 1)
        self.assertIn(executor.runtime_cache_group, write_commands[0])
        self.assertIn('--cache_size_mb=1024', write_commands[0])
        self.assertIn(f"--cache_dir=/data/cache/{executor.runtime_cache_group}/cache1", write_commands[0])
        self.assertIn(f"--log_dir=/data/log/{executor.runtime_cache_group}/cache1", write_commands[0])

    def test_args_mode_uses_runtime_conf_for_conf_path_only_cache(self):
        env = self._env()
        env.remote_caches.append(RemoteCacheConfig(
            host='cache-host-2',
            remote_cache_conf_path='/etc/dingo-cache.conf',
        ))
        executor = DiskRecordingCacheNodeExecutor(
            env,
            remote_conf_text=(
                "--cache_size_mb=1024\n"
                "--listen_ip=10.0.0.2\n"
                "--cache_dir=/data/cache\n"
                "--log_dir=/data/log\n"
            ),
        )
        executor._prepare_runtime_cache_namespace('/tmp/cache_start_with_args.yaml')

        result = executor._step_start_cache({'cache': 'cache2', 'mode': 'args', 'daemonize': True})

        self.assertTrue(result['success'])
        start_commands = [cmd for _, cmd, _ in executor.commands if 'cache start' in cmd]
        self.assertEqual(len(start_commands), 1)
        self.assertIn(f"--group_name={executor.runtime_cache_group}", start_commands[0])
        self.assertIn(f"--cache_dir=/data/cache/{executor.runtime_cache_group}/cache2", start_commands[0])
        self.assertIn(f"--log_dir=/data/log/{executor.runtime_cache_group}/cache2", start_commands[0])

    def test_start_cache_waits_for_listen_port_before_start(self):
        class PortBusyOnceExecutor(DiskRecordingCacheNodeExecutor):
            def __init__(self, env):
                super().__init__(env)
                self.port_checks = 0

            def execute_command(self, host, cmd, timeout=300):
                if cmd.startswith('ss -Htan '):
                    self.commands.append((host, cmd, timeout))
                    self.port_checks += 1
                    if self.port_checks == 1:
                        return 0, '127.0.0.1:50020\n', ''
                    return 1, '', ''
                return super().execute_command(host, cmd, timeout)

        executor = PortBusyOnceExecutor(self._env())

        with patch('src.cache_node_test.executor.time.sleep') as sleep_mock:
            result = executor._step_start_cache({'cache': 'cache1', 'mode': 'args', 'daemonize': True})

        self.assertTrue(result['success'])
        self.assertGreaterEqual(executor.port_checks, 2)
        self.assertEqual(sleep_mock.call_args_list[0].args[0], 1)
        self.assertEqual(sleep_mock.call_args_list[1].args[0], 2)
        first_start_index = next(
            index for index, (_, cmd, _) in enumerate(executor.commands)
            if ' cache start ' in cmd
        )
        port_check_indexes = [
            index for index, (_, cmd, _) in enumerate(executor.commands)
            if cmd.startswith('ss -Htan ')
        ]
        self.assertTrue(port_check_indexes)
        self.assertLess(max(port_check_indexes), first_start_index)

    def test_list_cache_members_locked_target_missing_fails(self):
        executor = MemberListRecordingExecutor(self._env(), [])
        result = executor._step_list_cache_members({
            'expect_group': 'yaml-group',
            'expect_locked': {'cache': 'cache1', 'locked': True},
            'timeout': 1,
        })

        self.assertFalse(result['success'])
        self.assertIn('target not found', result['message'])

    def test_list_cache_members_expect_state_and_member_not_exists(self):
        env = self._env()
        cache = env.remote_caches[0]
        cache.member_id = 'yaml-id'
        members = [{
            'member_id': 'yaml-id',
            'group_name': 'yaml-group',
            'ip': '10.0.0.1',
            'port': '50020',
            'state': 3,
            'locked': False,
        }]
        executor = MemberListRecordingExecutor(env, members)

        state_result = executor._step_list_cache_members({
            'expect_group': 'yaml-group',
            'expect_state': {'cache': 'cache1', 'state': 3},
            'timeout': 1,
        })
        absent_result = executor._step_list_cache_members({
            'expect_group': 'yaml-group',
            'expect_member_not_exists': {'member_id': 'missing-id'},
            'timeout': 1,
        })
        present_absent_result = executor._step_list_cache_members({
            'expect_group': 'yaml-group',
            'expect_member_not_exists': {'cache': 'cache1'},
            'timeout': 1,
        })

        self.assertTrue(state_result['success'])
        self.assertTrue(absent_result['success'])
        self.assertFalse(present_absent_result['success'])

    def test_list_cache_members_target_check_falls_back_to_orphan_member(self):
        env = self._env()
        env.remote_caches[0].member_id = 'yaml-id'
        members = [{
            'member_id': 'yaml-id',
            'ip': '10.0.0.1',
            'port': '50020',
            'state': 3,
            'locked': True,
        }]
        executor = MemberListRecordingExecutor(env, members)

        result = executor._step_list_cache_members({
            'expect_group': 'yaml-group',
            'expect_state': {'cache': 'cache1', 'state': 3},
            'expect_locked': {'cache': 'cache1', 'locked': True},
            'timeout': 1,
        })

        self.assertTrue(result['success'])

    def test_list_cache_members_member_not_exists_fails_on_orphan_with_group_filter(self):
        env = self._env()
        env.remote_caches[0].member_id = 'yaml-id'
        members = [{
            'member_id': 'yaml-id',
            'ip': '10.0.0.1',
            'port': '50020',
            'state': 2,
            'locked': True,
        }]
        executor = MemberListRecordingExecutor(env, members)

        result = executor._step_list_cache_members({
            'expect_group': 'yaml-group',
            'expect_count': 0,
            'expect_member_not_exists': {'cache': 'cache1'},
            'timeout': 1,
        })

        self.assertFalse(result['success'])
        self.assertIn('Expected member not to exist in all MDS members', result['message'])

    def test_list_cache_members_legacy_expect_absent_checks_all_members(self):
        env = self._env()
        env.remote_caches[0].member_id = 'yaml-id'
        members = [{
            'member_id': 'yaml-id',
            'ip': '10.0.0.1',
            'port': '50020',
            'state': 2,
            'locked': True,
        }]
        executor = MemberListRecordingExecutor(env, members)

        result = executor._step_list_cache_members({
            'expect_group': 'yaml-group',
            'expect_count': 0,
            'expect_absent': {'cache': 'cache1'},
            'timeout': 1,
        })

        self.assertFalse(result['success'])
        self.assertIn('Expected member not to exist in all MDS members', result['message'])

    def test_member_management_json_business_error_fails(self):
        env = self._env()
        env.dingo_tool_path = '/usr/bin/dingo'
        env.remote_caches[0].member_id = 'yaml-id'
        executor = DingoErrorRecordingExecutor(env)

        result = executor._step_set_cache_member_weight({'cache': 'cache1', 'weight': 50})

        self.assertFalse(result['success'])
        self.assertIn('mds rejected', result['message'])

    def test_delete_member_case_uses_delete_step(self):
        case_path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            'testcases/cache_node_test_cases/verify_cache_member/delete_cache_member.yaml',
        )
        with open(case_path, 'r', encoding='utf-8') as f:
            content = f.read()

        self.assertIn('step_name: delete_cache_member', content)
        self.assertIn('expect_member_not_exists:', content)
        self.assertNotIn('expect_absent:', content)

    def test_cleanup_removes_runtime_member_without_group_name(self):
        env = self._env()
        env.dingo_tool_path = '/usr/bin/dingo'
        member_id = 'runtime-member-without-group'
        executor = CleanupRecordingCacheNodeExecutor(
            env,
            member_snapshots=[
                [{
                    'member_id': member_id,
                    'ip': '10.0.0.1',
                    'port': 52020,
                    'state': 3,
                    'locked': True,
                }],
                [],
            ],
        )

        result = executor._cleanup_mds_cache_members(
            target_member_ids=[member_id],
            wait_offline=True,
            strict=True,
        )

        self.assertTrue(result['success'])
        self.assertTrue(any('cache member unlock' in cmd for cmd in executor.dingo_commands))
        self.assertTrue(any(f'cache member delete {member_id}' in cmd for cmd in executor.dingo_commands))
        self.assertFalse(any('cache member leave' in cmd for cmd in executor.dingo_commands))

    def test_cleanup_endpoint_fallback_ignores_protected_group(self):
        env = self._env()
        env.dingo_tool_path = '/usr/bin/dingo'
        target_id = 'stale-cache-node-member'
        protected_id = 'protected-client-member'
        executor = CleanupRecordingCacheNodeExecutor(
            env,
            member_snapshots=[
                [
                    {
                        'member_id': target_id,
                        'ip': '10.0.0.1',
                        'port': 52020,
                        'state': 3,
                        'locked': True,
                    },
                    {
                        'member_id': protected_id,
                        'ip': '10.0.0.1',
                        'port': 52020,
                        'state': 3,
                        'group_name': 'client-gn-auto',
                        'locked': True,
                    },
                ],
                [],
            ],
        )

        result = executor._cleanup_mds_cache_members(
            group_prefix=CACHE_NODE_GROUP_PREFIX,
            target_endpoints=[('10.0.0.1', '52020')],
            wait_offline=True,
            strict=True,
        )

        self.assertTrue(result['success'])
        joined = '\n'.join(executor.dingo_commands)
        self.assertIn(f'cache member delete {target_id}', joined)
        self.assertNotIn(protected_id, joined)

    def test_cleanup_tracks_member_after_group_name_disappears(self):
        env = self._env()
        env.dingo_tool_path = '/usr/bin/dingo'
        member_id = 'runtime-member-lost-group'
        group_name = f'{CACHE_NODE_GROUP_PREFIX}-case'
        executor = CleanupRecordingCacheNodeExecutor(
            env,
            member_snapshots=[
                [{
                    'member_id': member_id,
                    'ip': '10.0.0.1',
                    'port': 52020,
                    'group_name': group_name,
                    'state': 2,
                    'locked': True,
                }],
                [{
                    'member_id': member_id,
                    'ip': '10.0.0.1',
                    'port': 52020,
                    'state': 3,
                    'locked': True,
                }],
                [],
            ],
        )

        with patch('src.cache_node_test.executor.time.sleep', return_value=None):
            result = executor._cleanup_mds_cache_members(
                group_name=group_name,
                wait_offline=True,
                strict=True,
            )

        self.assertTrue(result['success'])
        self.assertTrue(any(f'cache member delete {member_id}' in cmd for cmd in executor.dingo_commands))

    def test_deferred_case_cleanup_does_not_wait_for_mds_offline(self):
        executor = NegativeStartRecordingExecutor(self._env())
        executor._prepare_runtime_cache_namespace('/tmp/list_cache_members.yaml')
        executor._defer_mds_cleanup = True

        with patch('src.cache_node_test.executor.time.sleep') as sleep_mock:
            result = executor._cleanup_runtime_resources_after_case(case_succeeded=True)

        self.assertTrue(result['success'])
        self.assertEqual(len(executor.cleanup_calls), 1)
        _, kwargs = executor.cleanup_calls[0]
        self.assertFalse(kwargs['wait_offline'])
        self.assertFalse(kwargs['strict'])
        self.assertEqual(kwargs['timeout'], 10)
        self.assertTrue(kwargs['skip_active_without_wait'])
        sleep_mock.assert_not_called()

    def test_nonblocking_cleanup_defers_active_members_without_dingo_delete(self):
        env = self._env()
        env.dingo_tool_path = '/usr/bin/dingo'
        member_id = 'runtime-member-active'
        group_name = f'{CACHE_NODE_GROUP_PREFIX}-case'
        executor = CleanupRecordingCacheNodeExecutor(
            env,
            member_snapshots=[
                [{
                    'member_id': member_id,
                    'ip': '10.0.0.1',
                    'port': 52020,
                    'group_name': group_name,
                    'state': 1,
                    'locked': True,
                }],
            ],
        )

        result = executor._cleanup_mds_cache_members(
            group_name=group_name,
            wait_offline=False,
            strict=False,
            skip_active_without_wait=True,
        )

        self.assertTrue(result['success'])
        self.assertIn('Deferred 1 active cache members', result['message'])
        self.assertEqual(executor.dingo_commands, [])

    def test_after_suite_uses_recorded_member_targets_for_orphan_cleanup(self):
        env = self._env()
        env.dingo_tool_path = '/usr/bin/dingo'
        executor = CleanupRecordingCacheNodeExecutor(env, member_snapshots=[])
        executor._prepare_runtime_cache_namespace('/tmp/cache_start_with_conf.yaml')
        cache = executor.env.remote_caches[0]
        conf = cache.remote_cache_conf or {}
        member_id = cache.member_id
        executor.member_snapshots = [
            [{
                'member_id': member_id,
                'ip': conf.get('--listen_ip'),
                'port': conf.get('--listen_port'),
                'state': 3,
                'locked': True,
            }],
            [{
                'member_id': 'yaml-id',
                'ip': '10.0.0.1',
                'port': '50020',
                'group_name': 'yaml-group',
                'state': 1,
                'locked': False,
                'weight': 1,
            }],
            [{
                'member_id': 'yaml-id',
                'ip': '10.0.0.1',
                'port': '50020',
                'group_name': 'yaml-group',
                'state': 1,
                'locked': False,
                'weight': 1,
            }],
        ]
        executor._defer_mds_cleanup = True

        result = executor.after_suite()

        self.assertTrue(result['success'])
        self.assertFalse(executor._defer_mds_cleanup)
        self.assertTrue(any(f'cache member delete {member_id}' in cmd for cmd in executor.dingo_commands))

    def test_failed_case_still_deletes_runtime_mds_member(self):
        env = self._env()
        env.dingo_tool_path = '/usr/bin/dingo'
        executor = FailingCaseCleanupExecutor(env)

        result = executor.run_test_case('/tmp/remote_cache_10pct_threshold.yaml')

        self.assertFalse(result.success)
        self.assertIn('intentional failure', result.error_message)
        joined = '\n'.join(executor.dingo_commands)
        self.assertIn('cache member leave', joined)
        self.assertIn(f'cache member delete {env.remote_caches[0].member_id}', joined)
        self.assertTrue(executor.deleted)

    def test_failed_case_appends_mds_cleanup_error(self):
        env = self._env()
        env.dingo_tool_path = '/usr/bin/dingo'
        executor = FailingCaseCleanupExecutor(env, cleanup_delete_success=False)

        result = executor.run_test_case('/tmp/remote_cache_10pct_threshold.yaml')

        self.assertFalse(result.success)
        self.assertIn('intentional failure', result.error_message)
        self.assertIn('cleanup failed', result.error_message)
        self.assertIn('delete failed', result.error_message)

    def test_disk_setup_uses_runtime_unique_path_without_global_losetup(self):
        executor = DiskRecordingCacheNodeExecutor(self._env())
        executor._prepare_runtime_cache_namespace('/tmp/remote_cache_10pct_threshold.yaml')

        result = executor._step_setup_test_disk({'cache': 'cache1', 'size_mb': 500})

        self.assertTrue(result['success'])
        resource = executor._disk_test_resources['cache1']
        self.assertIn(executor.runtime_cache_group, resource['img_path'])
        self.assertTrue(resource['img_path'].endswith('/cache1/disk/disk.img'))
        self.assertTrue(resource['mount_dir'].endswith('/cache1/disk/mount'))
        self.assertEqual(resource['loop_dev'], '/dev/loop7')
        joined = '\n'.join(cmd for _, cmd, _ in executor.commands)
        self.assertIn('sudo losetup -f --show', joined)
        self.assertNotIn('losetup -D', joined)
        self.assertNotIn('/tmp/cache_disk_test', joined)

    def test_start_cache_with_options_uses_generated_cache_dir(self):
        env = self._env()
        env.dingo_tool_path = '/usr/bin/dingo'
        executor = DiskRecordingCacheNodeExecutor(env, remote_conf_text="--cache_size_mb=1024\n")
        executor._prepare_runtime_cache_namespace('/tmp/remote_cache_10pct_threshold.yaml')
        setup_result = executor._step_setup_test_disk({'cache': 'cache1', 'size_mb': 500})
        self.assertTrue(setup_result['success'])

        result = executor._step_start_cache_with_options({
            'cache': 'cache1',
            'cache_size_mb': 40,
            'free_space_ratio': 0.10,
            'daemonize': True,
        })

        self.assertTrue(result['success'])
        resource = executor._disk_test_resources['cache1']
        start_commands = [
            cmd for _, cmd, _ in executor.commands
            if 'cache start --conf' in cmd and '--free_space_ratio=0.1' in cmd
        ]
        self.assertEqual(len(start_commands), 1)
        self.assertIn(f"--cache_dir={resource['cache_dir']}", start_commands[0])

    def test_fill_test_disk_rounds_up_partial_mb(self):
        executor = FillCeilDiskRecordingExecutor(self._env())
        executor._prepare_runtime_cache_namespace('/tmp/remote_cache_10pct_threshold.yaml')

        result = executor._step_fill_test_disk({
            'cache': 'cache1',
            'free_space_ratio': 0.10,
            'min_free_mb': 10,
        })

        self.assertTrue(result['success'])
        dd_commands = [cmd for _, cmd, _ in executor.commands if cmd.startswith('dd if=/dev/zero')]
        self.assertEqual(len(dd_commands), 1)
        self.assertIn('count=206', dd_commands[0])

    def test_parse_cache_var_value_matches_exact_var_name(self):
        output = 'other_var: 9\ndingofs_disk_cache_0_cache_full : 1\n'

        value = CacheNodeTestExecutor._parse_cache_var_value(output, 'dingofs_disk_cache_0_cache_full')
        missing = CacheNodeTestExecutor._parse_cache_var_value(output, 'disk_cache_0_cache_full')
        bare = CacheNodeTestExecutor._parse_cache_var_value('1\n', 'dingofs_disk_cache_0_cache_full')

        self.assertEqual(value, '1')
        self.assertEqual(missing, '')
        self.assertEqual(bare, '1')

    def test_check_cache_log_searches_recent_logs(self):
        env = self._env()
        env.remote_caches[0].remote_cache_conf['--log_dir'] = '/runtime/log'
        executor = LogRecordingCacheNodeExecutor(env)

        with patch('src.cache_node_test.executor.time.sleep', lambda _seconds: None):
            result = executor._step_check_cache_log(
                {'cache': 'cache1', 'timeout': 1},
                {'pattern': 'stop(cache=Y'},
            )

        self.assertTrue(result['success'])
        grep_commands = [cmd for _, cmd, _ in executor.commands if 'grep -F' in cmd]
        self.assertTrue(any('head -5' in cmd for cmd in grep_commands))

    def test_cleanup_disk_resource_detaches_recorded_and_img_loop_only(self):
        executor = DiskRecordingCacheNodeExecutor(self._env())
        executor._prepare_runtime_cache_namespace('/tmp/remote_cache_10pct_threshold.yaml')
        setup_result = executor._step_setup_test_disk({'cache': 'cache1', 'size_mb': 500})
        self.assertTrue(setup_result['success'])
        resource = dict(executor._disk_test_resources['cache1'])

        result = executor._step_cleanup_test_disk({'cache': 'cache1'})

        self.assertTrue(result['success'])
        self.assertEqual(executor._disk_test_resources, {})
        joined = '\n'.join(cmd for _, cmd, _ in executor.commands)
        self.assertIn('sudo losetup -d /dev/loop7', joined)
        self.assertIn(f"sudo losetup -j {resource['img_path']}", joined)
        self.assertNotIn('losetup -D', joined)
        self.assertNotIn('/tmp/cache_test_loop_dev.txt', joined)

    def test_start_cache_expect_fail_removes_arg_after_runtime_defaults(self):
        executor = NegativeStartRecordingExecutor(self._env())
        executor._prepare_runtime_cache_namespace('/tmp/missing_required_params.yaml')

        with patch('src.cache_node_test.executor.time.sleep', lambda _seconds: None):
            result = executor._step_start_cache_expect_fail(
                {
                    'cache': 'cache1',
                    'mode': 'args',
                    'remove_args': ['--id'],
                    'post_start_wait_s': 0,
                },
                {'process_not_running': True, 'candidate_member_absent': True},
            )

        self.assertTrue(result['success'])
        start_commands = [cmd for _, cmd, _ in executor.commands if ' cache start ' in cmd]
        self.assertEqual(len(start_commands), 1)
        self.assertNotIn('--id=', start_commands[0])
        self.assertIn(f"--group_name={executor.runtime_cache_group}", start_commands[0])
        self.assertIn('--mds_addrs=10.0.0.1:26900', start_commands[0])

    def test_start_cache_expect_fail_keeps_empty_override_value(self):
        executor = NegativeStartRecordingExecutor(self._env())
        executor._prepare_runtime_cache_namespace('/tmp/group_name_empty.yaml')

        with patch('src.cache_node_test.executor.time.sleep', lambda _seconds: None):
            result = executor._step_start_cache_expect_fail(
                {
                    'cache': 'cache1',
                    'mode': 'args',
                    'override_args': {'--group_name': ''},
                    'post_start_wait_s': 0,
                },
                {'process_not_running': True, 'candidate_member_absent': True},
            )

        self.assertTrue(result['success'])
        start_commands = [cmd for _, cmd, _ in executor.commands if ' cache start ' in cmd]
        self.assertEqual(len(start_commands), 1)
        self.assertIn('--group_name=', start_commands[0])

    def test_runtime_replacements_use_effective_runtime_dirs(self):
        env = self._env()
        env.remote_caches[0].remote_cache_conf['--cache_dir'] = '/data/cache'
        env.remote_caches[0].remote_cache_conf['--log_dir'] = '/data/log'
        executor = RecordingCacheNodeExecutor(env)
        executor._prepare_runtime_cache_namespace('/tmp/listen_port_conflict.yaml')

        replacements = executor._runtime_replacements()

        self.assertEqual(
            replacements['${cache1_cache_dir}'],
            f'/data/cache/{executor.runtime_cache_group}/cache1',
        )
        self.assertEqual(
            replacements['${cache1_log_dir}'],
            f'/data/log/{executor.runtime_cache_group}/cache1',
        )

    def test_start_cache_expect_fail_can_prepare_cache_dir_as_file(self):
        executor = NegativeStartRecordingExecutor(self._env())
        executor._prepare_runtime_cache_namespace('/tmp/cache_dir_path_is_file.yaml')

        with patch('src.cache_node_test.executor.time.sleep', lambda _seconds: None):
            result = executor._step_start_cache_expect_fail(
                {
                    'cache': 'cache1',
                    'mode': 'args',
                    'override_args': {'--cache_dir': '/tmp/dingo-cache-file'},
                    'prepare_cache_dir': {
                        'type': 'file',
                        'path': '/tmp/dingo-cache-file',
                        'mode': '600',
                    },
                    'post_start_wait_s': 0,
                },
                {'process_not_running': True, 'candidate_member_absent': True},
            )

        self.assertTrue(result['success'])
        joined_commands = '\n'.join(cmd for _, cmd, _ in executor.commands)
        self.assertIn(': > /tmp/dingo-cache-file', joined_commands)
        self.assertIn('chmod 600 /tmp/dingo-cache-file', joined_commands)

    def test_start_cache_expect_fail_matches_failure_reason_from_stdout_file(self):
        env = self._env()
        env.remote_caches[0].remote_cache_conf['--log_dir'] = '/runtime/log'
        executor = FailureReasonLogExecutor(
            env,
            stdout_match='/runtime/log/start-failed.stdout: Permission denied: cache_dir',
        )
        executor._prepare_runtime_cache_namespace('/tmp/cache_dir_permission_denied.yaml')

        with patch('src.cache_node_test.executor.time.sleep', lambda _seconds: None):
            result = executor._step_start_cache_expect_fail(
                {'cache': 'cache1', 'mode': 'args', 'post_start_wait_s': 0},
                {
                    'process_not_running': True,
                    'candidate_member_absent': True,
                    'failure_reason_contains_any': ['Permission denied'],
                },
            )

        self.assertTrue(result['success'])
        self.assertIn('failure_reason matched from recent stdout', result['output'])
        command_text = '\n'.join(cmd for _, cmd, _ in executor.commands)
        self.assertIn("*.stdout", command_text)

    def test_start_cache_expect_fail_requires_error_log_line_time_in_window(self):
        env = self._env()
        env.remote_caches[0].remote_cache_conf['--log_dir'] = '/runtime/log'
        start_epoch = int(time.mktime(datetime(2026, 5, 14, 19, 14, 40).timetuple()))
        executor = FailureReasonLogExecutor(
            env,
            error_matches=[
                '/runtime/log/dingo-cache.ERROR:E20260514 19:00:00.000000 Permission denied',
                '/runtime/log/dingo-cache.ERROR:E20260514 19:14:50.000000 Permission denied',
            ],
            date_epoch=start_epoch,
        )
        executor._prepare_runtime_cache_namespace('/tmp/cache_dir_permission_denied.yaml')

        with patch('src.cache_node_test.executor.time.sleep', lambda _seconds: None):
            result = executor._step_start_cache_expect_fail(
                {'cache': 'cache1', 'mode': 'args', 'post_start_wait_s': 0},
                {
                    'process_not_running': True,
                    'candidate_member_absent': True,
                    'failure_reason_contains_any': ['Permission denied'],
                    'failure_reason_window_s': 20,
                },
            )

        self.assertTrue(result['success'])
        self.assertIn('19:14:50', result['output'])
        self.assertIn('failure_reason matched from recent ERROR log', result['output'])

    def test_start_cache_expect_fail_fails_when_failure_reason_is_missing(self):
        env = self._env()
        env.remote_caches[0].remote_cache_conf['--log_dir'] = '/runtime/log'
        executor = FailureReasonLogExecutor(env)
        executor._prepare_runtime_cache_namespace('/tmp/cache_dir_permission_denied.yaml')

        with patch('src.cache_node_test.executor.time.sleep', lambda _seconds: None):
            result = executor._step_start_cache_expect_fail(
                {'cache': 'cache1', 'mode': 'args', 'post_start_wait_s': 0},
                {
                    'process_not_running': True,
                    'candidate_member_absent': True,
                    'failure_reason_contains_any': ['Permission denied'],
                },
            )

        self.assertFalse(result['success'])
        self.assertIn('failure reason not found', result['message'])

    def test_start_cache_expect_fail_can_allow_running_process_when_reason_matches(self):
        executor = NegativeStartRecordingExecutor(
            self._env(),
            start_rc=0,
            start_stdout='',
            start_stderr='Permission denied: cache_dir',
            process_running=True,
        )
        executor._prepare_runtime_cache_namespace('/tmp/cache_dir_permission_denied.yaml')

        with patch('src.cache_node_test.executor.time.sleep', lambda _seconds: None):
            result = executor._step_start_cache_expect_fail(
                {'cache': 'cache1', 'mode': 'args', 'post_start_wait_s': 0},
                {
                    'process_not_running': False,
                    'candidate_member_absent': True,
                    'failure_reason_contains_any': ['Permission denied'],
                },
            )

        self.assertTrue(result['success'])
        self.assertTrue(any('xargs -r kill -9' in cmd for _, cmd, _ in executor.commands))

    def test_start_cache_expect_fail_fails_when_process_keeps_running(self):
        executor = NegativeStartRecordingExecutor(
            self._env(),
            start_rc=0,
            start_stdout='started',
            start_stderr='',
            process_running=True,
        )
        executor._prepare_runtime_cache_namespace('/tmp/listen_port_conflict.yaml')

        with patch('src.cache_node_test.executor.time.sleep', lambda _seconds: None):
            result = executor._step_start_cache_expect_fail(
                {'cache': 'cache1', 'mode': 'args', 'post_start_wait_s': 0},
                {'process_not_running': True, 'candidate_member_absent': True},
            )

        self.assertFalse(result['success'])
        self.assertIn('process is still running', result['message'])
        self.assertTrue(any('xargs -r kill -9' in cmd for _, cmd, _ in executor.commands))

    def test_start_cache_expect_fail_supports_duplicate_member_id_count(self):
        env = self._env()
        env.remote_caches.append(RemoteCacheConfig(
            host='cache-host-2',
            remote_cache_conf_path='/etc/dingo-cache-2.conf',
            remote_cache_conf={
                '--id': 'yaml-id-2',
                '--group_name': 'yaml-group',
                '--listen_ip': '10.0.0.2',
                '--listen_port': '50021',
            },
        ))
        executor = NegativeStartRecordingExecutor(env)
        executor._prepare_runtime_cache_namespace('/tmp/duplicate_member_id.yaml')
        cache1_id = env.remote_caches[0].member_id
        executor.members = [{
            'member_id': cache1_id,
            'group_name': executor.runtime_cache_group,
            'ip': env.remote_caches[0].remote_cache_conf['--listen_ip'],
            'port': env.remote_caches[0].remote_cache_conf['--listen_port'],
            'state': 1,
        }]

        with patch('src.cache_node_test.executor.time.sleep', lambda _seconds: None):
            result = executor._step_start_cache_expect_fail(
                {
                    'cache': 'cache2',
                    'mode': 'args',
                    'override_args': {'--id': cache1_id},
                    'post_start_wait_s': 0,
                },
                {
                    'process_not_running': True,
                    'candidate_member_absent': False,
                    'member_id': cache1_id,
                    'member_id_count': 1,
                },
            )

        self.assertTrue(result['success'])
        start_commands = [cmd for _, cmd, _ in executor.commands if ' cache start ' in cmd]
        self.assertEqual(len(start_commands), 1)
        self.assertIn(f'--id={cache1_id}', start_commands[0])
        self.assertIn(f"--listen_port={env.remote_caches[1].remote_cache_conf['--listen_port']}", start_commands[0])


if __name__ == '__main__':
    unittest.main()

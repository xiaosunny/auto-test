"""Tests for client executor file path mapping."""

import json
import os
import sys
import unittest
from unittest.mock import patch
import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from src.client_test.executor import ClientTestExecutor
from src.config.models import ClientConfig, EnvironmentConfig, RemoteCacheConfig
from src.test_runner.models import TestCase


class RecordingMountClientExecutor(ClientTestExecutor):
    def __init__(self, env):
        super().__init__(env)
        self.mount_params = []

    def _step_mount_client(self, params, verify=None):
        self.mount_params.append(dict(params))
        return {'success': True, 'message': 'mounted'}


class RecordingClientExecutor(ClientTestExecutor):
    def __init__(self, env):
        super().__init__(env)
        self.commands = []

    def execute_command(self, host, cmd, timeout=300):
        self.commands.append((host, cmd, timeout))
        if "mount | grep" in cmd:
            return 0, "DingoFS:fs on /mnt/fs type fuse.dingofs\n", ''
        if ' dd ' in f' {cmd} ':
            return 0, '1048576 bytes copied\n', ''
        return 0, '', ''


class ChecksumDdRecordingClientExecutor(RecordingClientExecutor):
    checksum = '0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef'

    def execute_command(self, host, cmd, timeout=300):
        self.commands.append((host, cmd, timeout))
        if cmd.startswith('sha256sum '):
            if '/home/dingofs/mount_dingofs' in cmd:
                return 1, '', 'mount checksum should not run during write'
            return 0, f'{self.checksum}  /tmp/dingofs_dd_checksum_source.dat\n', ''
        if ' dd ' in f' {cmd} ':
            return 0, '1048576 bytes copied\n', ''
        return 0, '', ''


class ReadChecksumDdRecordingClientExecutor(RecordingClientExecutor):
    checksum = 'fedcba9876543210fedcba9876543210fedcba9876543210fedcba9876543210'

    def execute_command(self, host, cmd, timeout=300):
        self.commands.append((host, cmd, timeout))
        if cmd.startswith('sha256sum '):
            return 0, f'{self.checksum}  /home/dingofs/mount_dingofs/client1/checksum.dat\n', ''
        if ' dd ' in f' {cmd} ':
            return 0, '1048576 bytes copied, 0.01 s, 104 MB/s\n', ''
        return 0, '', ''


class StatsDdRecordingClientExecutor(RecordingClientExecutor):
    checksum = '1111111111111111111111111111111111111111111111111111111111111111'
    stats_row = (
        '0 0 0 0 1 0 0 1M 0 0 0 0 0 0 1M 1 0 0 0 0 0.0%\n'
    )

    def execute_command(self, host, cmd, timeout=300):
        self.commands.append((host, cmd, timeout))
        if cmd.startswith('sha256sum '):
            return 0, f'{self.checksum}  /tmp/dingofs_dd_checksum_source.dat\n', ''
        if cmd.startswith('cat /tmp/dingofs_stats_verify_'):
            return 0, self.stats_row, ''
        if 'dingo fs stats' in cmd:
            return 0, '', ''
        if ' dd ' in f' {cmd} ':
            return 0, '1048576 bytes copied, 0.01 s, 104 MB/s\n', ''
        return 0, '', ''


class MutationRecordingClientExecutor(RecordingClientExecutor):
    checksums = [
        'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
        'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb',
        'cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc',
    ]

    def __init__(self, env):
        super().__init__(env)
        self.checksum_index = 0

    def execute_command(self, host, cmd, timeout=300):
        self.commands.append((host, cmd, timeout))
        if cmd.startswith('sha256sum '):
            if '/home/dingofs/mount_dingofs' in cmd:
                return 1, '', 'mount checksum should not provide mutation expectation'
            checksum = self.checksums[min(self.checksum_index, len(self.checksums) - 1)]
            self.checksum_index += 1
            return 0, f'{checksum}  /tmp/dingofs_mutation_expected.dat\n', ''
        if cmd.startswith('test ! -e '):
            return 0, '', ''
        return 0, 'ok\n', ''


class FioRecordingClientExecutor(RecordingClientExecutor):
    def execute_command(self, host, cmd, timeout=300):
        self.commands.append((host, cmd, timeout))
        if cmd.startswith('fio '):
            rw_key = 'read' if '--rw=read' in cmd or '--rw=randread' in cmd else 'write'
            return 0, json.dumps({
                'jobs': [
                    {
                        rw_key: {
                            'bw_bytes': 1024 * 1024,
                            'iops': 256.0,
                            'lat_ns': {'mean': 1000},
                        }
                    }
                ]
            }), ''
        return 0, '', ''


class DiskMountRecordingClientExecutor(ClientTestExecutor):
    def __init__(self, env):
        super().__init__(env)
        self.commands = []
        self.mounts = []

    def execute_command(self, host, cmd, timeout=300):
        self.commands.append((host, cmd, timeout))
        return 0, '', ''

    def _do_mount(self, host, dingo_tool, mds_addr, fs_name, mount_path, extra_args, daemonize):
        self.mounts.append({
            'host': host,
            'dingo_tool': dingo_tool,
            'mds_addr': mds_addr,
            'fs_name': fs_name,
            'mount_path': mount_path,
            'extra_args': extra_args,
            'daemonize': daemonize,
        })
        return {'success': True, 'message': 'mounted', 'command': extra_args}


class DiskRecordingClientExecutor(ClientTestExecutor):
    def __init__(self, env):
        super().__init__(env)
        self.commands = []

    def execute_command(self, host, cmd, timeout=300):
        self.commands.append((host, cmd, timeout))
        if 'losetup -f --show' in cmd:
            return 0, '/dev/loop77\n', ''
        if cmd.startswith('df -B1 '):
            return 0, 'loop0 524288000 10485760 513802240 2% /tmp/disk/mount\n', ''
        if 'statvfs' in cmd:
            return 0, '128000 128000 126000 4096\n', ''
        if cmd.startswith('df -h '):
            return 0, 'Filesystem Size Used Avail Use% Mounted on\nloop0 500M 450M 50M 90% /tmp/disk/mount\n', ''
        return 0, '', ''


class SudoFallbackCleanupExecutor(RecordingClientExecutor):
    def execute_command(self, host, cmd, timeout=300):
        self.commands.append((host, cmd, timeout))
        if 'sudo -n' in cmd:
            return 0, '', ''
        if '-exec rm -rf -- {} +' in cmd:
            return 1, '', 'permission denied'
        return 0, '', ''


class CacheMemberExecutor(RecordingClientExecutor):
    def __init__(self, env, members):
        super().__init__(env)
        self.members = members

    def execute_command(self, host, cmd, timeout=300):
        self.commands.append((host, cmd, timeout))
        if 'cache member list' in cmd:
            return 0, json.dumps({'result': {'members': self.members}}), ''
        if 'cache member unlock' in cmd:
            return 0, json.dumps({'result': {}}), ''
        if 'cache member leave' in cmd:
            return 0, json.dumps({'result': {}}), ''
        if 'cache member delete' in cmd:
            member_id = cmd.split('cache member delete ', 1)[1].split()[0]
            self.members = [m for m in self.members if m.get('member_id') != member_id]
            return 0, json.dumps({'result': {}}), ''
        return 0, '', ''


class StartCacheExecutor(RecordingClientExecutor):
    def execute_command(self, host, cmd, timeout=300):
        self.commands.append((host, cmd, timeout))
        if 'ps -ef' in cmd and 'dingo-cache' in cmd:
            started = any('cache start' in command for _, command, _ in self.commands)
            if started:
                return 0, 'dingo-cache --id cache-id-1\n', ''
            return 1, '', ''
        if 'cache start' in cmd:
            return 0, '', ''
        return 0, '', ''


class StartCacheWithRemoteConfExecutor(StartCacheExecutor):
    def __init__(self, env, remote_conf_text):
        super().__init__(env)
        self.remote_conf_text = remote_conf_text

    def execute_command(self, host, cmd, timeout=300):
        if cmd.startswith('cat '):
            self.commands.append((host, cmd, timeout))
            return 0, self.remote_conf_text, ''
        return super().execute_command(host, cmd, timeout)


class RemoteConfClientExecutor(RecordingClientExecutor):
    def __init__(self, env, remote_conf_text, flag_values=None):
        super().__init__(env)
        self.remote_conf_text = remote_conf_text
        self.flag_values = flag_values or {}

    def execute_command(self, host, cmd, timeout=300):
        self.commands.append((host, cmd, timeout))
        if cmd.startswith('cat '):
            return 0, self.remote_conf_text, ''
        for flag_name, flag_value in self.flag_values.items():
            if f'/flags/{flag_name}' in cmd and 'setvalue=' not in cmd:
                return 0, f'{flag_name}: {flag_value}\n', ''
        if '/*disk_cache*used_bytes*' in cmd:
            return 0, 'dingofs_disk_cache_0_used_bytes: 0\n', ''
        return 0, '', ''


class CacheDiskRatioExecutor(RecordingClientExecutor):
    def __init__(self, env, vars_output, du_outputs=None):
        super().__init__(env)
        self.vars_output = vars_output
        self.du_outputs = du_outputs or {}

    def execute_command(self, host, cmd, timeout=300):
        self.commands.append((host, cmd, timeout))
        if '/*disk_cache*used_bytes*' in cmd:
            return 0, self.vars_output, ''
        if cmd.startswith('du -sb '):
            path = cmd.split('du -sb ', 1)[1].strip("'")
            value = self.du_outputs.get(path, 0)
            return 0, f'{value}\t{path}\n', ''
        return 0, '', ''


class ClientProcessExecutor(RecordingClientExecutor):
    def __init__(self, env, process_output='', mount_output='', mount_rc=1):
        super().__init__(env)
        self.process_output = process_output
        self.mount_output = mount_output
        self.mount_rc = mount_rc

    def execute_command(self, host, cmd, timeout=300):
        self.commands.append((host, cmd, timeout))
        if "ps -ef | grep dingo-client" in cmd and "awk '{print $2}'" in cmd and "kill -" not in cmd:
            return 0, self.process_output, ''
        if "ps -ef | grep dingo-client" in cmd and "kill -" not in cmd:
            return 0, self.process_output, ''
        if "kill -" in cmd:
            return 0, '', ''
        if cmd.startswith("mount | grep "):
            return self.mount_rc, self.mount_output, ''
        return 0, '', ''


class SmoothUpgradeExecutor(RecordingClientExecutor):
    target_binary = '/home/dingofs/.dingo/components/dingo-client/v1/dingo-client'

    def __init__(self, env, process_pid='1234', exe_path=None, mount_present=True):
        super().__init__(env)
        self.process_pid = process_pid
        self.exe_path = exe_path or self.target_binary
        self.mount_present = mount_present

    def execute_command(self, host, cmd, timeout=300):
        self.commands.append((host, cmd, timeout))
        if cmd.startswith('test -x '):
            return 0, '', ''
        if cmd.startswith('readlink -f /proc/'):
            return 0, f'{self.exe_path}\n', ''
        if cmd.startswith('readlink -f '):
            return 0, f'{self.target_binary}\n', ''
        if "ps -ef | grep dingo-client" in cmd and "awk '{print $2}'" in cmd:
            return 0, f'{self.process_pid}\n', ''
        if cmd.startswith("mount | grep "):
            if self.mount_present:
                return 0, 'DingoFS:fs on /home/dingofs/mount_dingofs type fuse.dingofs\n', ''
            return 1, '', ''
        if self.target_binary in cmd:
            return 0, '', ''
        return 0, '', ''


class ForceKillUmountExecutor(RecordingClientExecutor):
    def __init__(self, env):
        super().__init__(env)
        self.umount_calls = 0

    def execute_command(self, host, cmd, timeout=300):
        self.commands.append((host, cmd, timeout))
        if ' fs umount -l ' in cmd:
            self.umount_calls += 1
            if self.umount_calls == 1:
                return 124, '', ''
            return 0, '', ''
        if 'ps -ef | grep dingo-client' in cmd:
            return 0, '', ''
        return 0, '', ''


class PreCleanupRecordingClientExecutor(ClientTestExecutor):
    def __init__(
        self,
        env,
        mount_output='',
        process_output='',
        mount_probe_rc=1,
        process_probe_rc=1,
        raise_on_probe=False,
        umount_rc=0,
    ):
        super().__init__(env)
        self.commands = []
        self.mount_output = mount_output
        self.process_output = process_output
        self.mount_probe_rc = mount_probe_rc
        self.process_probe_rc = process_probe_rc
        self.raise_on_probe = raise_on_probe
        self.umount_rc = umount_rc

    def execute_command(self, host, cmd, timeout=300):
        self.commands.append((host, cmd, timeout))
        if "mount | grep" in cmd:
            if self.raise_on_probe:
                raise RuntimeError("probe failed")
            return self.mount_probe_rc, self.mount_output, 'mount probe stderr'
        if "ps -ef | grep -E 'dingo-client|dingo fs mount'" in cmd and '| grep -v grep' in cmd and 'xargs -r kill -9' not in cmd:
            if self.raise_on_probe:
                raise RuntimeError("probe failed")
            return self.process_probe_rc, self.process_output, 'process probe stderr'
        if ' fs umount -l ' in cmd:
            return self.umount_rc, '', 'fusermount3: entry not found in /etc/mtab'
        if "ps -ef | grep -E 'dingo-client|dingo fs mount'" in cmd and 'xargs -r kill -9' in cmd:
            return 0, '', ''
        if 'umount -l ' in cmd:
            return 0, '', ''
        return 0, '', ''


class LocalCacheApiExecutor(RecordingClientExecutor):
    def __init__(
        self,
        env,
        query_rc=0,
        query_output='dingofs_disk_cache_0_used_bytes: 0\n',
        flag_values=None,
    ):
        super().__init__(env)
        self.query_rc = query_rc
        self.query_output = query_output
        self.flag_values = flag_values or {}

    def execute_command(self, host, cmd, timeout=300):
        self.commands.append((host, cmd, timeout))
        for flag_name, flag_value in self.flag_values.items():
            if f'/flags/{flag_name}' in cmd and 'setvalue=' not in cmd:
                return 0, f'{flag_name}: {flag_value}\n', ''
        if '/*disk_cache*used_bytes*' in cmd:
            return self.query_rc, self.query_output if self.query_rc == 0 else '', '' if self.query_rc == 0 else 'curl failed'
        return 0, '', ''


class ManagedRemoteCacheExecutor(RecordingClientExecutor):
    def __init__(self, env):
        super().__init__(env)
        self.cleanup_params = []
        self.stop_count = 0
        self.start_count = 0
        self.verify_count = 0

    def _step_stop_cache(self, params, verify=None):
        self.stop_count += 1
        return {'success': True, 'message': 'stopped'}

    def _step_cleanup_cache_members(self, params, verify=None):
        self.cleanup_params.append(dict(params))
        return {'success': True, 'message': 'cleaned'}

    def _step_start_cache(self, params, verify=None):
        self.start_count += 1
        return {'success': True, 'message': 'started'}

    def _verify_expected_remote_cache_members_online(self, group_name, expected_members, timeout=180):
        self.verify_count += 1
        return {'success': True, 'message': 'ready'}


class ReusableManagedRemoteCacheExecutor(ManagedRemoteCacheExecutor):
    def __init__(self, env, members):
        super().__init__(env)
        self.members = members

    def execute_command(self, host, cmd, timeout=300):
        self.commands.append((host, cmd, timeout))
        if 'cache member list' in cmd:
            return 0, json.dumps({'result': {'members': self.members}}), ''
        return 0, '', ''


class SuiteManagedRemoteCacheExecutor(ManagedRemoteCacheExecutor):
    def __init__(self, env, cases):
        super().__init__(env)
        self.cases = cases

    def load_test_case(self, case_path):
        return self.cases[case_path]


class ClientIOMountGroupExecutor(ClientTestExecutor):
    def __init__(self, env, cases):
        super().__init__(env)
        self.cases = cases
        self.events = []
        self.mounted_groups = set()
        self.failures_remaining = {}
        self.cleanup_failures_remaining = 0
        self._client_io_mount_groups = {
            'single_client_io': {
                'name': 'single_client_io',
                'path_prefix': 'client_io/single_client_io',
                'clients': ['fs1'],
                'reuse_existing': True,
                'keep_after_suite': False,
                'teardown_dirty_after_case': True,
                'cleanup_timeout': 600,
                'dirty_cleanup_timeout': 60,
                'diagnostic_log_tail_lines': 10,
                'dirty_step_names': ['fio_write', 'fio_read', 'fio_write_clients', 'fio_read_clients'],
                'dirty_error_patterns': ['Software caused connection abort', 'Input/output error'],
            },
            'multi_client_io': {
                'name': 'multi_client_io',
                'path_prefix': 'client_io/multi_client_io',
                'clients': ['fs1', 'fs2'],
                'reuse_existing': True,
                'keep_after_suite': False,
                'teardown_dirty_after_case': True,
                'cleanup_timeout': 600,
                'dirty_cleanup_timeout': 60,
                'diagnostic_log_tail_lines': 10,
                'dirty_step_names': ['fio_write_clients', 'fio_read_clients'],
                'dirty_error_patterns': ['Software caused connection abort', 'Input/output error'],
            },
        }

    def load_test_case(self, case_path):
        return self.cases[case_path]

    def execute_command(self, host, cmd, timeout=300):
        self.events.append(('command', host, cmd, timeout))
        return 0, '', ''

    def _prepare_managed_remote_cache_for_case(self, steps, test_case=None):
        return {'success': True, 'message': 'prepared'}

    def _check_client_io_mount_group_reusable(self, group_name):
        self.events.append(('reuse_check', group_name))
        if group_name in self.mounted_groups:
            return {'success': True, 'message': 'mounted'}
        return {'success': False, 'message': 'not mounted'}

    def _run_client_io_group_setup(self, group_name):
        result = super()._run_client_io_group_setup(group_name)
        if result.get('success'):
            self.mounted_groups.add(group_name)
        return result

    def _teardown_client_io_mount_group(self, group_name, reason=''):
        result = super()._teardown_client_io_mount_group(group_name, reason=reason)
        if result.get('success'):
            self.mounted_groups.discard(group_name)
        return result

    def _collect_client_io_mount_group_diagnostics(self, group_name, reason=''):
        self.events.append(('diagnostics', group_name, reason))
        return {'success': True, 'message': 'diagnostics collected', 'output': reason}

    def _maybe_fail(self, step_name):
        remaining = self.failures_remaining.get(step_name, 0)
        if remaining <= 0:
            return None
        self.failures_remaining[step_name] = remaining - 1
        return {
            'success': False,
            'message': f"{step_name} failed",
            'output': 'fio: Software caused connection abort',
        }

    def _step_mount_client(self, params, verify=None):
        self.events.append(('mount_client', params.get('client')))
        return {'success': True, 'message': 'mounted'}

    def _step_verify_mount(self, params, verify=None):
        self.events.append(('verify_mount', params.get('client')))
        return {'success': True, 'message': 'verified'}

    def _step_cleanup_client_data(self, params, verify=None):
        self.events.append(('cleanup_client_data', params.get('client')))
        self.events.append(('cleanup_timeout', params.get('timeout')))
        if self.cleanup_failures_remaining > 0:
            self.cleanup_failures_remaining -= 1
            return {'success': False, 'message': 'cleanup failed'}
        return {'success': True, 'message': 'cleaned'}

    def _step_stop_and_umount(self, params, verify=None):
        self.events.append(('stop_and_umount', params.get('client')))
        return {'success': True, 'message': 'unmounted'}

    def _step_mount_clients(self, params, verify=None):
        self.events.append(('mount_clients', tuple(params.get('clients', []))))
        return {'success': True, 'message': 'mounted'}

    def _step_verify_clients(self, params, verify=None):
        self.events.append(('verify_clients', tuple(params.get('clients', []))))
        return {'success': True, 'message': 'verified'}

    def _step_cleanup_clients_data(self, params, verify=None):
        self.events.append(('cleanup_clients_data', tuple(params.get('clients', []))))
        self.events.append(('cleanup_timeout', params.get('timeout')))
        if self.cleanup_failures_remaining > 0:
            self.cleanup_failures_remaining -= 1
            return {'success': False, 'message': 'cleanup failed'}
        return {'success': True, 'message': 'cleaned'}

    def _step_stop_and_umount_clients(self, params, verify=None):
        self.events.append(('stop_and_umount_clients', tuple(params.get('clients', []))))
        return {'success': True, 'message': 'unmounted'}

    def _step_fio_write(self, params, verify=None):
        self.events.append(('fio_write', params.get('client')))
        failure = self._maybe_fail('fio_write')
        if failure:
            return failure
        return {'success': True, 'message': 'wrote'}

    def _step_fio_read(self, params, verify=None):
        self.events.append(('fio_read', params.get('client')))
        failure = self._maybe_fail('fio_read')
        if failure:
            return failure
        return {'success': True, 'message': 'read'}

    def _step_fio_write_clients(self, params, verify=None):
        self.events.append(('fio_write_clients', tuple(params.get('clients', []))))
        failure = self._maybe_fail('fio_write_clients')
        if failure:
            return failure
        return {'success': True, 'message': 'wrote'}

    def _step_fio_read_clients(self, params, verify=None):
        self.events.append(('fio_read_clients', tuple(params.get('clients', []))))
        failure = self._maybe_fail('fio_read_clients')
        if failure:
            return failure
        return {'success': True, 'message': 'read'}


class FinalizerClientExecutor(ClientTestExecutor):
    def __init__(self, env, cases):
        super().__init__(env)
        self.cases = cases
        self.events = []

    def load_test_case(self, case_path):
        return self.cases[case_path]

    def _pre_test_cleanup(self):
        self.events.append(('pre_cleanup',))

    def _prepare_managed_remote_cache_for_case(self, steps, test_case=None):
        return {'success': True, 'message': 'prepared'}

    def _do_mount(self, host, dingo_tool, mds_addr, fs_name, mount_path, extra_args, daemonize):
        self.events.append(('do_mount', host, mount_path, extra_args))
        return {'success': True, 'message': 'mounted', 'command': extra_args}

    def _step_stop_and_umount(self, params, verify=None):
        client_name = params.get('client', 'fs1')
        self.events.append(('stop_and_umount', client_name))
        self._mark_case_finalizer_done(f"mount:{client_name}")
        return {'success': True, 'message': 'unmounted', 'command': 'umount'}

    def get_step_handlers(self):
        handlers = super().get_step_handlers()
        handlers['fail_step'] = self._step_fail
        return handlers

    def _step_fail(self, params, verify=None):
        self.events.append(('fail_step',))
        return {'success': False, 'message': 'intentional failure'}


class TestClientExecutorPaths(unittest.TestCase):
    def setUp(self):
        env = EnvironmentConfig()
        env.clients = [
            ClientConfig(host='host1', mount_path='/home/dingofs/mount_dingofs', client_conf_path='/conf1'),
            ClientConfig(host='host2', mount_path='/mnt/dingo', client_conf_path='/conf2'),
        ]
        self.executor = ClientTestExecutor(env)
        self.env = env

    def test_pre_cleanup_skips_when_no_mount_or_process_residue(self):
        executor = PreCleanupRecordingClientExecutor(self.env)

        executor._pre_test_cleanup()

        commands = [cmd for _, cmd, _ in executor.commands]
        self.assertTrue(any("mount | grep" in cmd for cmd in commands))
        self.assertTrue(any("dingo-client|dingo fs mount" in cmd for cmd in commands))
        self.assertFalse(any(' fs umount -l ' in cmd for cmd in commands))
        self.assertFalse(any('xargs -r kill -9' in cmd for cmd in commands))
        self.assertFalse(any(' umount -l ' in cmd and ' fs umount -l ' not in cmd for cmd in commands))

    def test_pre_cleanup_runs_cleanup_when_mount_residue_seen(self):
        executor = PreCleanupRecordingClientExecutor(
            self.env,
            mount_output='DingoFS:fs on /home/dingofs/mount_dingofs type fuse.dingofs\n',
            mount_probe_rc=0,
        )

        executor._pre_test_cleanup()

        commands = [cmd for _, cmd, _ in executor.commands]
        self.assertTrue(any(' fs umount -l ' in cmd for cmd in commands))
        self.assertFalse(any('xargs -r kill -9' in cmd for cmd in commands))

    def test_pre_cleanup_runs_cleanup_when_process_residue_seen(self):
        executor = PreCleanupRecordingClientExecutor(
            self.env,
            process_output='jenkins 123 1 0 dingo-client /home/dingofs/mount_dingofs\n',
            process_probe_rc=0,
        )

        executor._pre_test_cleanup()

        commands = [cmd for _, cmd, _ in executor.commands]
        self.assertTrue(any(' fs umount -l ' in cmd for cmd in commands))

    def test_pre_cleanup_probe_failure_falls_back_to_force_cleanup(self):
        executor = PreCleanupRecordingClientExecutor(
            self.env,
            raise_on_probe=True,
            umount_rc=1,
        )

        with patch('src.client_test.mixins.suite_lifecycle.time.sleep'):
            executor._pre_test_cleanup()

        commands = [cmd for _, cmd, _ in executor.commands]
        self.assertTrue(any(' fs umount -l ' in cmd for cmd in commands))
        self.assertTrue(any('xargs -r kill -9' in cmd for cmd in commands))
        self.assertTrue(any(' umount -l ' in cmd and ' fs umount -l ' not in cmd for cmd in commands))

    def test_pre_cleanup_probe_nonzero_falls_back_to_cleanup(self):
        executor = PreCleanupRecordingClientExecutor(self.env, mount_probe_rc=2)

        executor._pre_test_cleanup()

        commands = [cmd for _, cmd, _ in executor.commands]
        self.assertTrue(any(' fs umount -l ' in cmd for cmd in commands))

    def test_cache_mode_dd_steps_verify_checksum_and_direct_reads(self):
        root = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            'testcases/client_test_cases/verify_client/cache/mode',
        )
        non_direct_cache_read_cases = {'local_disk_cache_cto.yaml'}
        case_files = [
            os.path.join(root, name)
            for name in os.listdir(root)
            if name.endswith('.yaml')
        ]
        self.assertGreater(len(case_files), 0)

        missing = []
        for case_path in sorted(case_files):
            with open(case_path, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f) or {}
            for index, step in enumerate(data.get('steps', []), 1):
                if not isinstance(step, dict):
                    continue
                step_name = step.get('step_name')
                if step_name not in {'dd_write_with_verify', 'dd_read_with_verify'}:
                    continue
                params = step.get('parameter') or {}
                label = f"{os.path.basename(case_path)} step {index} {step_name}"
                if params.get('checksum') is not True:
                    missing.append(f"{label}: checksum=true required")
                if (
                    step_name == 'dd_read_with_verify'
                    and os.path.basename(case_path) not in non_direct_cache_read_cases
                    and params.get('direct') is not True
                ):
                    missing.append(f"{label}: direct=true required")

        self.assertEqual(missing, [])

    def test_cache_consistency_cases_verify_content_and_cache_baseline(self):
        root = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            'testcases/client_test_cases/verify_client/cache/consistency',
        )
        case_files = [
            os.path.join(root, name)
            for name in os.listdir(root)
            if name.endswith('.yaml')
        ]
        self.assertEqual(len(case_files), 5)

        consistency_cases = {
            'local_cache_consistency_append.yaml',
            'local_cache_consistency_overwrite.yaml',
            'local_cache_consistency_rename_recreate_old.yaml',
            'local_cache_consistency_truncate.yaml',
            'local_cache_consistency_unlink_recreate.yaml',
        }

        problems = []
        for case_path in sorted(case_files):
            with open(case_path, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f) or {}
            basename = os.path.basename(case_path)
            read_steps = []

            if basename in consistency_cases:
                desc = str(data.get('desc') or '')
                if '本地磁盘缓存已缓存旧内容' not in desc:
                    problems.append(f'{basename}: desc must document cached old-content baseline')
                if '不依赖 blockcache 计数作为通过条件' in desc:
                    problems.append(f'{basename}: desc must not say blockcache counters are irrelevant')

                mount_steps = [
                    step for step in data.get('steps', [])
                    if isinstance(step, dict) and step.get('step_name') == 'mount_client'
                ]
                for mount_index, step in enumerate(mount_steps, 1):
                    params = step.get('parameter') or {}
                    override_args = params.get('override_args') or {}
                    cache_dir = str(override_args.get('--cache_dir') or '')
                    if '${run_id}' not in cache_dir:
                        problems.append(f'{basename} mount {mount_index}: runtime-unique --cache_dir required')
                    if params.get('cleanup_cache_dirs') is not True:
                        problems.append(f'{basename} mount {mount_index}: cleanup_cache_dirs=true required')

            for index, step in enumerate(data.get('steps', []), 1):
                if not isinstance(step, dict):
                    continue
                step_name = step.get('step_name')
                if step_name != 'dd_read_with_verify':
                    continue
                read_steps.append(step)
                params = step.get('parameter') or {}
                verify = step.get('verify') or {}
                label = f"{os.path.basename(case_path)} step {index}"
                if params.get('checksum') is not True:
                    problems.append(f'{label}: checksum=true required')
                if params.get('direct') is not True:
                    problems.append(f'{label}: direct=true required')

            if basename in consistency_cases:
                expected_read_verifies = [
                    {'object_get': '>0', 'blockcache_cache': '>0', 'remotecache_load': '=0'},
                    {'blockcache_load': '>0', 'object_get': '<=4M', 'remotecache_load': '=0'},
                ]
                if len(read_steps) < len(expected_read_verifies):
                    problems.append(f'{basename}: at least two read steps required for cache baseline')
                for read_index, expected_verify in enumerate(expected_read_verifies, 1):
                    if read_index > len(read_steps):
                        continue
                    verify = read_steps[read_index - 1].get('verify') or {}
                    for key, expected in expected_verify.items():
                        if verify.get(key) != expected:
                            problems.append(
                                f'{basename} read {read_index}: {key}={expected} required'
                            )
                for read_index, step in enumerate(read_steps[2:], 3):
                    verify = step.get('verify') or {}
                    post_change_blockcache = sorted(key for key in verify if str(key).startswith('blockcache_'))
                    if post_change_blockcache:
                        problems.append(
                            f'{basename} read {read_index}: do not force post-change blockcache strategy: {post_change_blockcache}'
                        )

        self.assertEqual(problems, [])

    def test_local_disk_cache_cases_verify_source_path_and_blockcache_counters(self):
        repo_root = os.path.dirname(os.path.dirname(__file__))
        cases = {
            'testcases/client_test_cases/verify_client/cache/mode/local_disk_cache_cto.yaml': {
                'object_get': ['>0', '<=4M'],
                'read_direct': False,
                'require_drop_page_cache_before_read': True,
                'blockcache': [
                    ('blockcache_cache', '>0'),
                    ('blockcache_load', '>0'),
                ],
            },
            'testcases/client_test_cases/verify_client/cache/expiry/local_disk_cache_expire_fallback.yaml': {
                'object_get': ['>0', '<=4M', '>0', '<=4M'],
                'read_direct': True,
                'require_drop_page_cache_before_read': False,
                'blockcache': [
                    ('blockcache_cache', '>0'),
                    ('blockcache_load', '>0'),
                    ('blockcache_cache', '>0'),
                    ('blockcache_load', '>0'),
                ],
            },
        }

        problems = []
        for relpath, expectations in cases.items():
            case_path = os.path.join(repo_root, relpath)
            with open(case_path, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f) or {}

            mount_steps = [
                step for step in data.get('steps', [])
                if isinstance(step, dict) and step.get('step_name') == 'mount_client'
            ]
            for mount_index, step in enumerate(mount_steps, 1):
                mount_params = step.get('parameter') or {}
                override_args = mount_params.get('override_args') or {}
                cache_dir = str(override_args.get('--cache_dir') or '')
                if '${run_id}' not in cache_dir:
                    problems.append(f'{os.path.basename(case_path)} mount {mount_index}: runtime-unique --cache_dir required')
                if mount_params.get('cleanup_cache_dirs') is not True:
                    problems.append(f'{os.path.basename(case_path)} mount {mount_index}: cleanup_cache_dirs=true required')

            read_steps = [
                (index, step) for index, step in enumerate(data.get('steps', []))
                if isinstance(step, dict) and step.get('step_name') == 'dd_read_with_verify'
            ]
            label = os.path.basename(case_path)
            actual_object_gets = []
            for read_index, (step_index, step) in enumerate(read_steps, 1):
                params = step.get('parameter') or {}
                verify = step.get('verify') or {}
                expected_blockcache = expectations.get('blockcache')
                if expected_blockcache is None:
                    forbidden = sorted(key for key in verify if str(key).startswith('blockcache_'))
                    if forbidden:
                        problems.append(f'{label} read {read_index}: blockcache counters are not stable assertions: {forbidden}')
                else:
                    if read_index > len(expected_blockcache):
                        problems.append(f'{label} read {read_index}: unexpected extra read step')
                    else:
                        expected_key, expected_value = expected_blockcache[read_index - 1]
                        if verify.get(expected_key) != expected_value:
                            problems.append(
                                f'{label} read {read_index}: {expected_key}={expected_value} required'
                            )
                if params.get('checksum') is not True:
                    problems.append(f'{label} read {read_index}: checksum=true required')
                expected_direct = expectations['read_direct']
                if params.get('direct') is not expected_direct:
                    expected_direct_text = str(expected_direct).lower()
                    problems.append(f'{label} read {read_index}: direct={expected_direct_text} required for local disk cache path')
                previous_step = data.get('steps', [])[step_index - 1] if step_index > 0 else {}
                previous_is_drop = isinstance(previous_step, dict) and previous_step.get('step_name') == 'drop_page_cache'
                if expectations['require_drop_page_cache_before_read'] and not previous_is_drop:
                    problems.append(f'{label} read {read_index}: drop_page_cache required immediately before read')
                if not expectations['require_drop_page_cache_before_read'] and previous_is_drop:
                    problems.append(f'{label} read {read_index}: active drop_page_cache should not be immediately before read')
                if verify.get('remotecache_load') != '=0':
                    problems.append(f'{label} read {read_index}: remotecache_load=0 required')
                actual_object_gets.append(verify.get('object_get'))

            expected_object_gets = expectations['object_get']
            if actual_object_gets != expected_object_gets:
                problems.append(
                    f'{label}: object_get sequence {actual_object_gets} != {expected_object_gets}'
                )

        self.assertEqual(problems, [])

    def test_local_stage_remote_fill_true_writeback_verifies_local_stage_then_remote_fallback(self):
        repo_root = os.path.dirname(os.path.dirname(__file__))
        case_path = os.path.join(
            repo_root,
            'testcases/client_test_cases/verify_client/cache/mode/local_stage_remote_fill_true_writeback.yaml',
        )
        with open(case_path, 'r', encoding='utf-8') as f:
            data = yaml.safe_load(f) or {}

        problems = []
        desc = str(data.get('desc') or '')
        if '共享远程缓存组' not in desc:
            problems.append('case desc must document shared remote cache group')
        if '本地 stage' not in desc:
            problems.append('case desc must document local stage write path')
        if '远程缓存兜底' not in desc:
            problems.append('case desc must document remote cache fallback')

        mount_steps = [
            step for step in data.get('steps', [])
            if isinstance(step, dict) and step.get('step_name') == 'mount_client'
        ]
        self.assertGreaterEqual(len(mount_steps), 1)
        for mount_index, step in enumerate(mount_steps, 1):
            params = step.get('parameter') or {}
            override_args = params.get('override_args') or {}
            label = f'mount {mount_index}'
            if override_args.get('--cache_store') != 'disk':
                problems.append(f'{label}: --cache_store=disk required')
            if override_args.get('--enable_cache') is not False:
                problems.append(f'{label}: --enable_cache=false required')
            if override_args.get('--fill_group_cache') is not True:
                problems.append(f'{label}: --fill_group_cache=true required')
            if override_args.get('--vfs_data_writeback') is not True:
                problems.append(f'{label}: --vfs_data_writeback=true required')
            cache_dir = str(override_args.get('--cache_dir') or '')
            if '${run_id}' not in cache_dir:
                problems.append(f'{label}: runtime-unique --cache_dir required')
            if params.get('cleanup_cache_dirs') is not True:
                problems.append(f'{label}: cleanup_cache_dirs=true required')

        write_step = next(
            (
                step for step in data.get('steps', [])
                if isinstance(step, dict) and step.get('step_name') == 'dd_write_with_verify'
            ),
            {},
        )
        write_verify = write_step.get('verify') or {}
        expected_write_verify = {
            'fuse_write': '>0',
            'object_put': '>0',
            'blockcache_stage': '>0',
            'remotecache_cache': '=0',
            'remotecache_stage': '=0',
            'blockcache_cache': '=0',
        }
        for key, expected in expected_write_verify.items():
            if write_verify.get(key) != expected:
                problems.append(f'write verify {key}: {write_verify.get(key)!r} != {expected!r}')

        read_steps = [
            step for step in data.get('steps', [])
            if isinstance(step, dict) and step.get('step_name') == 'dd_read_with_verify'
        ]
        self.assertEqual(len(read_steps), 3)

        expected_read_verifies = [
            {'blockcache_load': '>0', 'remotecache_load': '=0', 'object_get': '=0'},
            {'blockcache_load': '>0', 'remotecache_load': '=0', 'object_get': '=0'},
            {'remotecache_load': '>0', 'blockcache_load': '=0', 'object_get': '=0'},
        ]

        for read_index, (step, expected_verify) in enumerate(zip(read_steps, expected_read_verifies), 1):
            params = step.get('parameter') or {}
            verify = step.get('verify') or {}
            label = f'read {read_index}'
            if params.get('checksum') is not True:
                problems.append(f'{label}: checksum=true required')
            if params.get('direct') is not True:
                problems.append(f'{label}: direct=true required')
            for key, expected in expected_verify.items():
                if verify.get(key) != expected:
                    problems.append(f'{label} verify {key}: {verify.get(key)!r} != {expected!r}')

        self.assertEqual(problems, [])

    def test_explicit_empty_cache_group_cases_disable_shared_cache_group(self):
        root = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            'testcases/client_test_cases',
        )
        missing = []

        for current_root, dirs, files in os.walk(root):
            dirs[:] = [name for name in dirs if name != 'common']
            for name in files:
                if not name.endswith(('.yaml', '.yml')):
                    continue
                case_path = os.path.join(current_root, name)
                with open(case_path, 'r', encoding='utf-8') as f:
                    data = yaml.safe_load(f) or {}

                has_empty_cache_group = False
                for step in data.get('steps', []):
                    if not isinstance(step, dict):
                        continue
                    params = step.get('parameter') or {}
                    sources = [
                        params.get('override_args') or {},
                        params.get('args') or {},
                    ]
                    if any(source.get('--cache_group') == '' for source in sources):
                        has_empty_cache_group = True
                        break

                if has_empty_cache_group and data.get('shared_cache_group') is not False:
                    missing.append(os.path.relpath(case_path, root))

        self.assertEqual(missing, [])

    def test_explicit_empty_cache_group_cases_document_non_shared_cache_group(self):
        root = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            'testcases/client_test_cases',
        )
        missing = []

        for current_root, dirs, files in os.walk(root):
            dirs[:] = [name for name in dirs if name != 'common']
            for name in files:
                if not name.endswith(('.yaml', '.yml')):
                    continue
                case_path = os.path.join(current_root, name)
                with open(case_path, 'r', encoding='utf-8') as f:
                    data = yaml.safe_load(f) or {}

                has_empty_cache_group = False
                for step in data.get('steps', []):
                    if not isinstance(step, dict):
                        continue
                    params = step.get('parameter') or {}
                    sources = [
                        params.get('override_args') or {},
                        params.get('args') or {},
                    ]
                    if any(source.get('--cache_group') == '' for source in sources):
                        has_empty_cache_group = True
                        break

                desc = str(data.get('desc') or '')
                if has_empty_cache_group and '不使用共享远程缓存组' not in desc:
                    missing.append(os.path.relpath(case_path, root))

        self.assertEqual(missing, [])

    def test_non_shared_cache_group_cases_document_non_shared_cache_group(self):
        root = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            'testcases/client_test_cases',
        )
        missing = []

        for current_root, dirs, files in os.walk(root):
            dirs[:] = [name for name in dirs if name != 'common']
            for name in files:
                if not name.endswith(('.yaml', '.yml')):
                    continue
                case_path = os.path.join(current_root, name)
                with open(case_path, 'r', encoding='utf-8') as f:
                    data = yaml.safe_load(f) or {}

                desc = str(data.get('desc') or '')
                if data.get('shared_cache_group') is False and '不使用共享远程缓存组' not in desc:
                    missing.append(os.path.relpath(case_path, root))

        self.assertEqual(missing, [])

    def test_write_mode_cases_isolate_remote_cache_group(self):
        root = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            'testcases/client_test_cases/verify_client/write_mode',
        )
        missing = []

        for name in sorted(os.listdir(root)):
            if not name.endswith(('.yaml', '.yml')):
                continue
            case_path = os.path.join(root, name)
            with open(case_path, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f) or {}

            if data.get('shared_cache_group') is not False:
                missing.append(f'{name}: shared_cache_group=false required')

            for index, step in enumerate(data.get('steps', []), 1):
                if not isinstance(step, dict) or step.get('step_name') != 'mount_client':
                    continue
                override_args = (step.get('parameter') or {}).get('override_args') or {}
                if not override_args:
                    continue
                label = f'{name} step {index}'
                if override_args.get('--cache_group') != '':
                    missing.append(f'{label}: --cache_group must be empty')
                if override_args.get('--fill_group_cache') is not False:
                    missing.append(f'{label}: --fill_group_cache=false required')

            if 'write_back' in name:
                first_mount = next(
                    (
                        step for step in data.get('steps', [])
                        if isinstance(step, dict) and step.get('step_name') == 'mount_client'
                    ),
                    {},
                )
                first_override = (first_mount.get('parameter') or {}).get('override_args') or {}
                if first_override.get('--enable_stage') is not True:
                    missing.append(f'{name}: writeback mount requires --enable_stage=true')

            for index, step in enumerate(data.get('steps', []), 1):
                if not isinstance(step, dict):
                    continue
                if step.get('step_name') not in {'dd_write_with_verify', 'dd_read_with_verify'}:
                    continue
                filename = str((step.get('parameter') or {}).get('filename') or '')
                if '${run_id}' not in filename:
                    missing.append(f'{name} step {index}: filename must include ${{run_id}}')

        self.assertEqual(missing, [])

    def test_dd_stats_expect_supports_bounded_byte_thresholds(self):
        self.assertTrue(self.executor._check_expect('580K', '<=4M'))
        self.assertTrue(self.executor._check_expect('4M', '<=4M'))
        self.assertFalse(self.executor._check_expect('5M', '<=4M'))
        self.assertTrue(self.executor._check_expect('50M', '>=49M'))
        self.assertTrue(self.executor._check_expect('0.0%', '=0'))
        self.assertTrue(self.executor._check_expect('100.0%', '100.0%'))

    def test_fs_client_name_maps_to_client_subdir(self):
        path = self.executor._build_client_file_path(
            self.env.clients[0],
            'fs1',
            'test.dat',
        )
        self.assertEqual(path, '/home/dingofs/mount_dingofs/client1/test.dat')

    def test_leading_slash_stays_under_client_subdir(self):
        path = self.executor._build_client_file_path(
            self.env.clients[1],
            'fs2',
            '/nested/test.dat',
        )
        self.assertEqual(path, '/mnt/dingo/client2/nested/test.dat')

    def test_non_fs_client_name_uses_name_as_subdir(self):
        path = self.executor._build_client_file_path(
            self.env.clients[0],
            'custom',
            'test.dat',
        )
        self.assertEqual(path, '/home/dingofs/mount_dingofs/custom/test.dat')

    def test_dd_write_uses_client_subdir_and_creates_parent(self):
        executor = RecordingClientExecutor(self.env)
        result = executor._step_dd_write({'client': 'fs1', 'filename': 'test.dat'})

        self.assertTrue(result['success'])
        commands = [cmd for _, cmd, _ in executor.commands]
        self.assertIn('mkdir -p /home/dingofs/mount_dingofs/client1', commands)
        self.assertTrue(any(
            'of=/home/dingofs/mount_dingofs/client1/test.dat' in cmd
            for cmd in commands
        ))

    def test_dd_write_with_verify_checksum_uses_temp_source_without_mount_checksum(self):
        executor = ChecksumDdRecordingClientExecutor(self.env)

        result = executor._step_dd_write_with_verify({
            'client': 'fs1',
            'filename': 'checksum.dat',
            'bs': '1M',
            'count': 1,
            'checksum': True,
        }, {})

        self.assertTrue(result['success'], result)
        self.assertEqual(
            executor.file_checksums['checksum.dat'],
            ChecksumDdRecordingClientExecutor.checksum,
        )

        commands = [cmd for _, cmd, _ in executor.commands]
        checksum_commands = [cmd for cmd in commands if cmd.startswith('sha256sum ')]
        self.assertEqual(len(checksum_commands), 1)
        self.assertIn('/tmp/dingofs_dd_checksum_', checksum_commands[0])
        self.assertNotIn('/home/dingofs/mount_dingofs/client1/checksum.dat', checksum_commands[0])

        source_commands = [
            cmd for cmd in commands
            if cmd.startswith('dd if=/dev/urandom') and 'of=/tmp/dingofs_dd_checksum_' in cmd
        ]
        self.assertEqual(len(source_commands), 1)

        write_commands = [
            cmd for cmd in commands
            if ' dd ' in f' {cmd} ' and 'of=/home/dingofs/mount_dingofs/client1/checksum.dat' in cmd
        ]
        self.assertEqual(len(write_commands), 1)
        self.assertIn('if=/tmp/dingofs_dd_checksum_', write_commands[0])
        self.assertFalse(any('dingo fs stats' in cmd for cmd in commands))
        self.assertFalse(any("pkill -f 'dingo fs stats'" in cmd for cmd in commands))

    def test_dd_read_with_verify_checksum_fast_path_skips_stats(self):
        executor = ReadChecksumDdRecordingClientExecutor(self.env)
        executor.file_checksums['checksum.dat'] = ReadChecksumDdRecordingClientExecutor.checksum

        result = executor._step_dd_read_with_verify({
            'client': 'fs1',
            'filename': 'checksum.dat',
            'bs': '1M',
            'checksum': True,
            'direct': True,
        }, {})

        self.assertTrue(result['success'], result)
        commands = [cmd for _, cmd, _ in executor.commands]
        self.assertTrue(any(
            cmd.startswith('LC_ALL=C dd ')
            and 'if=/home/dingofs/mount_dingofs/client1/checksum.dat' in cmd
            and 'iflag=direct' in cmd
            for cmd in commands
        ))
        self.assertTrue(any(
            cmd.startswith('sha256sum ')
            and '/home/dingofs/mount_dingofs/client1/checksum.dat' in cmd
            for cmd in commands
        ))
        self.assertFalse(any('dingo fs stats' in cmd for cmd in commands))

    def test_dd_write_with_verify_rules_still_collect_stats(self):
        executor = StatsDdRecordingClientExecutor(self.env)

        with patch('src.client_test.mixins.io_dd_ops.time.sleep'):
            result = executor._step_dd_write_with_verify({
                'client': 'fs1',
                'filename': 'checksum.dat',
                'bs': '1M',
                'count': 1,
                'checksum': True,
            }, {'fuse_write': '>0'})

        self.assertTrue(result['success'], result)
        commands = [cmd for _, cmd, _ in executor.commands]
        self.assertTrue(any('dingo fs stats' in cmd for cmd in commands))
        self.assertTrue(any("pkill -f 'dingo fs stats'" in cmd for cmd in commands))

    def test_mutate_file_overwrite_records_expected_source_checksum(self):
        executor = MutationRecordingClientExecutor(self.env)

        result = executor._step_mutate_file({
            'client': 'fs1',
            'filename': 'consistency/overwrite.dat',
            'operation': 'overwrite',
            'bs': '1M',
            'count': 1,
            'checksum_key': 'consistency/overwrite.dat',
        })

        self.assertTrue(result['success'], result)
        self.assertEqual(
            executor.file_checksums['consistency/overwrite.dat'],
            MutationRecordingClientExecutor.checksums[0],
        )
        self.assertIn('consistency/overwrite.dat', executor.file_expected_sources)

        commands = [cmd for _, cmd, _ in executor.commands]
        self.assertTrue(any(
            cmd.startswith('dd if=/dev/urandom') and 'of=/tmp/dingofs_mutation_expected_' in cmd
            for cmd in commands
        ))
        self.assertTrue(any(
            cmd.startswith('sha256sum /tmp/dingofs_mutation_expected_')
            for cmd in commands
        ))
        self.assertFalse(any(
            cmd.startswith('sha256sum ') and '/home/dingofs/mount_dingofs' in cmd
            for cmd in commands
        ))
        self.assertTrue(any(
            'of=/home/dingofs/mount_dingofs/client1/consistency/overwrite.dat' in cmd
            for cmd in commands
        ))

    def test_mutate_file_append_updates_checksum_from_expected_source(self):
        executor = MutationRecordingClientExecutor(self.env)
        first = executor._step_mutate_file({
            'client': 'fs1',
            'filename': 'consistency/append.dat',
            'operation': 'overwrite',
            'bs': '1M',
            'count': 1,
            'checksum_key': 'consistency/append.dat',
        })
        second = executor._step_mutate_file({
            'client': 'fs1',
            'filename': 'consistency/append.dat',
            'operation': 'append',
            'bs': '1M',
            'count': 1,
            'checksum_key': 'consistency/append.dat',
        })

        self.assertTrue(first['success'], first)
        self.assertTrue(second['success'], second)
        self.assertEqual(
            executor.file_checksums['consistency/append.dat'],
            MutationRecordingClientExecutor.checksums[2],
        )
        commands = [cmd for _, cmd, _ in executor.commands]
        self.assertTrue(any(
            cmd.startswith('cat /tmp/dingofs_mutation_expected_')
            and '> /tmp/dingofs_mutation_expected_' in cmd
            for cmd in commands
        ))
        self.assertTrue(any(
            cmd.startswith('cat /tmp/dingofs_mutation_append_')
            and '>> /home/dingofs/mount_dingofs/client1/consistency/append.dat' in cmd
            for cmd in commands
        ))

    def test_mutate_file_rename_moves_checksum_key(self):
        executor = MutationRecordingClientExecutor(self.env)
        first = executor._step_mutate_file({
            'client': 'fs1',
            'filename': 'consistency/old.dat',
            'operation': 'overwrite',
            'bs': '1M',
            'count': 1,
            'checksum_key': 'consistency/old.dat',
        })
        renamed = executor._step_mutate_file({
            'client': 'fs1',
            'filename': 'consistency/old.dat',
            'operation': 'rename',
            'target_filename': 'consistency/new.dat',
            'checksum_key': 'consistency/old.dat',
            'target_checksum_key': 'consistency/new.dat',
        })

        self.assertTrue(first['success'], first)
        self.assertTrue(renamed['success'], renamed)
        self.assertNotIn('consistency/old.dat', executor.file_checksums)
        self.assertEqual(
            executor.file_checksums['consistency/new.dat'],
            MutationRecordingClientExecutor.checksums[0],
        )
        commands = [cmd for _, cmd, _ in executor.commands]
        self.assertTrue(any(
            cmd == (
                'mv /home/dingofs/mount_dingofs/client1/consistency/old.dat '
                '/home/dingofs/mount_dingofs/client1/consistency/new.dat'
            )
            for cmd in commands
        ))

    def test_verify_file_absent_checks_client_subdir(self):
        executor = MutationRecordingClientExecutor(self.env)

        result = executor._step_verify_file_absent({
            'client': 'fs1',
            'filename': 'consistency/deleted.dat',
        })

        self.assertTrue(result['success'], result)
        commands = [cmd for _, cmd, _ in executor.commands]
        self.assertIn(
            'test ! -e /home/dingofs/mount_dingofs/client1/consistency/deleted.dat',
            commands,
        )

    def test_dd_read_uses_client_subdir(self):
        executor = RecordingClientExecutor(self.env)
        result = executor._step_dd_read({'client': 'fs2', 'filename': 'test.dat'})

        self.assertTrue(result['success'])
        commands = [cmd for _, cmd, _ in executor.commands]
        self.assertTrue(any(
            'if=/mnt/dingo/client2/test.dat' in cmd
            for cmd in commands
        ))

    def test_fio_clients_pass_runtime_and_fio_timeout(self):
        executor = FioRecordingClientExecutor(self.env)

        result = executor._step_fio_read_clients({
            'clients': ['fs1'],
            'filename_prefix': 'rand_test',
            'size': '100M',
            'bs': '4k',
            'rw': 'randread',
            'runtime': 60,
            'fio_timeout': 180,
        })

        self.assertTrue(result['success'])
        fio_calls = [
            (cmd, timeout)
            for _, cmd, timeout in executor.commands
            if cmd.startswith('fio ')
        ]
        self.assertEqual(len(fio_calls), 1)
        self.assertIn('--runtime=60 --time_based', fio_calls[0][0])
        self.assertEqual(fio_calls[0][1], 180)

    def test_fio_mixed_clients_runs_read_and_write_operations(self):
        executor = FioRecordingClientExecutor(self.env)

        result = executor._step_fio_mixed_clients({
            'size': '64M',
            'bs': '1M',
            'direct': True,
            'verify_data': 'md5',
            'operations': [
                {'op': 'read', 'client': 'fs1', 'filename': 'seed.dat'},
                {'op': 'write', 'client': 'fs2', 'filename': 'new.dat'},
            ],
        })

        self.assertTrue(result['success'])
        fio_commands = [cmd for _, cmd, _ in executor.commands if cmd.startswith('fio ')]
        self.assertEqual(len(fio_commands), 2)
        commands = '\n'.join(fio_commands)
        self.assertIn('--filename=/home/dingofs/mount_dingofs/client1/seed.dat', commands)
        self.assertIn('--rw=read', commands)
        self.assertIn('--filename=/mnt/dingo/client2/new.dat', commands)
        self.assertIn('--rw=write', commands)
        self.assertIn('--verify=md5', commands)

    def test_client_io_fio_cases_enable_data_verification(self):
        repo_root = os.path.dirname(os.path.dirname(__file__))
        client_io_root = os.path.join(repo_root, 'testcases/client_test_cases/client_io')
        fio_steps = {
            'fio_write',
            'fio_read',
            'fio_write_clients',
            'fio_read_clients',
            'fio_mixed_clients',
        }

        problems = []
        for root, _dirs, files in os.walk(client_io_root):
            for filename in files:
                if not filename.endswith(('.yaml', '.yml')):
                    continue
                case_path = os.path.join(root, filename)
                with open(case_path, 'r', encoding='utf-8') as f:
                    data = yaml.safe_load(f) or {}

                for step_index, step in enumerate(data.get('steps') or [], 1):
                    if not isinstance(step, dict) or step.get('step_name') not in fio_steps:
                        continue
                    params = step.get('parameter') or {}
                    operations = params.get('operations') or []
                    has_step_verify_data = bool(params.get('verify_data'))
                    has_operation_verify_data = (
                        bool(operations)
                        and all(isinstance(op, dict) and op.get('verify_data') for op in operations)
                    )
                    if not (has_step_verify_data or has_operation_verify_data):
                        relpath = os.path.relpath(case_path, repo_root)
                        problems.append(
                            f"{relpath}:step {step_index}:{step.get('step_name')} "
                            "requires verify_data for functional data validation"
                        )

        self.assertEqual(problems, [])

    def test_cleanup_client_data_clears_client_subdir_only(self):
        executor = RecordingClientExecutor(self.env)
        result = executor._step_cleanup_client_data({'client': 'fs1'})

        self.assertTrue(result['success'])
        commands = [cmd for _, cmd, _ in executor.commands]
        self.assertIn(
            'cd /tmp && mkdir -p /home/dingofs/mount_dingofs/client1 && '
            'find /home/dingofs/mount_dingofs/client1 -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +',
            commands,
        )
        self.assertIn(
            'cd /tmp && find /home/dingofs/mount_dingofs/client1 -mindepth 1 -maxdepth 1 -print -quit 2>/dev/null',
            commands,
        )
        self.assertFalse(any('sudo -n' in cmd for cmd in commands))
        self.assertEqual(result['output'], '/home/dingofs/mount_dingofs/client1')

    def test_cleanup_client_data_uses_sudo_fallback_after_normal_cleanup_failure(self):
        executor = SudoFallbackCleanupExecutor(self.env)
        result = executor._step_cleanup_client_data({'client': 'fs1'})

        self.assertTrue(result['success'])
        commands = [cmd for _, cmd, _ in executor.commands]
        self.assertIn(
            'cd /tmp && mkdir -p /home/dingofs/mount_dingofs/client1 && '
            'find /home/dingofs/mount_dingofs/client1 -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +',
            commands,
        )
        self.assertIn(
            'cd /tmp && sudo -n mkdir -p /home/dingofs/mount_dingofs/client1 && '
            'sudo -n find /home/dingofs/mount_dingofs/client1 -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +',
            commands,
        )

    def test_cleanup_clients_data_runs_for_each_client_subdir(self):
        executor = RecordingClientExecutor(self.env)
        result = executor._step_cleanup_clients_data({'clients': ['fs1', 'fs2']})

        self.assertTrue(result['success'])
        commands = '\n'.join(cmd for _, cmd, _ in executor.commands)
        self.assertIn('/home/dingofs/mount_dingofs/client1', commands)
        self.assertIn('/mnt/dingo/client2', commands)
        self.assertIn('-exec rm -rf -- {} +', commands)

    def test_mount_clients_defaults_to_conf_mode(self):
        executor = RecordingMountClientExecutor(self.env)
        result = executor._step_mount_clients({'clients': ['fs1', 'fs2']})

        self.assertTrue(result['success'])
        modes_by_client = {p['client']: p['mode'] for p in executor.mount_params}
        self.assertEqual(modes_by_client, {'fs1': 'conf', 'fs2': 'conf'})

    def test_mount_clients_preserves_explicit_args_mode_and_override_args(self):
        executor = RecordingMountClientExecutor(self.env)
        result = executor._step_mount_clients({
            'clients': ['fs1'],
            'mode': 'args',
            'override_args': {'--cache_store': 'none'},
        })

        self.assertTrue(result['success'])
        self.assertEqual(executor.mount_params[0]['mode'], 'args')
        self.assertEqual(executor.mount_params[0]['override_args'], {'--cache_store': 'none'})

    def test_mount_client_args_mode_merges_override_args(self):
        env = EnvironmentConfig(mds_addr='mds:1')
        env.clients = [
            ClientConfig(
                host='host1',
                fs_name='fs',
                mount_path='/mnt/fs',
                dingo_tool_path='/bin/dingo',
                client_conf={'--cache_store': 'disk', '--enable_cache': True},
            )
        ]
        executor = RecordingClientExecutor(env)

        result = executor._step_mount_client({
            'client': 'fs1',
            'mode': 'args',
            'override_args': {'--cache_store': 'none'},
        })

        self.assertTrue(result['success'])
        mount_commands = [cmd for _, cmd, _ in executor.commands if ' fs mount ' in cmd]
        self.assertEqual(len(mount_commands), 1)
        self.assertIn('--cache_store=none', mount_commands[0])
        self.assertIn('--enable_cache=true', mount_commands[0])

    def test_set_client_dingo_tool_path_affects_mount_and_restores(self):
        env = EnvironmentConfig(mds_addr='mds:6900', dingo_tool_path='/env/dingo')
        env.clients = [
            ClientConfig(
                host='host1',
                fs_name='fs',
                mount_path='/mnt/fs',
                client_conf_path='/conf/client.conf',
            )
        ]
        executor = DiskMountRecordingClientExecutor(env)

        result = executor._step_set_client_dingo_tool_path({
            'client': 'fs1',
            'dingo_tool_path': '/opt/dingo-new/bin/dingo',
        })

        self.assertTrue(result['success'], result)
        self.assertEqual(env.clients[0].dingo_tool_path, '/opt/dingo-new/bin/dingo')
        self.assertIn(('host1', 'test -x /opt/dingo-new/bin/dingo', 30), executor.commands)

        mount = executor._step_mount_client({'client': 'fs1'})
        self.assertTrue(mount['success'], mount)
        self.assertEqual(executor.mounts[-1]['dingo_tool'], '/opt/dingo-new/bin/dingo')

        restore = executor._step_restore_client_dingo_tool_path({'client': 'fs1'})
        self.assertTrue(restore['success'], restore)
        self.assertEqual(env.clients[0].dingo_tool_path, '')

        mount = executor._step_mount_client({'client': 'fs1'})
        self.assertTrue(mount['success'], mount)
        self.assertEqual(executor.mounts[-1]['dingo_tool'], '/env/dingo')

    def test_execute_step_rejects_unknown_verify_key(self):
        result = self.executor.execute_step(
            'fio_read',
            {'client': 'fs1'},
            {'iops_mxa': 120},
        )

        self.assertFalse(result['success'])
        self.assertIn('unsupported verify key', result['message'])

    def test_validate_cases_warns_or_errors_on_unknown_verify_key(self):
        cases = {
            '/tmp/bad_verify.yaml': TestCase(
                case_name='bad verify',
                metadata={
                    'case_id': 'TC-CLIENT-UNIT-001',
                    'run_level': 'smoke',
                },
                steps=[
                    {
                        'step_name': 'mount_client',
                        'parameter': {'client': 'fs1'},
                    },
                    {
                        'step_name': 'fio_read',
                        'parameter': {'client': 'fs1'},
                        'verify': {'iops_mxa': 120},
                    },
                ],
            )
        }
        executor = SuiteManagedRemoteCacheExecutor(self.env, cases)

        summary = executor.validate_cases(['/tmp/bad_verify.yaml'])
        self.assertTrue(summary.success)
        self.assertEqual(len(summary.warnings), 1)
        self.assertIn('iops_mxa', summary.warnings[0].message)

        strict_summary = executor.validate_cases(['/tmp/bad_verify.yaml'], strict_verify=True)
        self.assertFalse(strict_summary.success)
        self.assertEqual(len(strict_summary.errors), 1)

    def test_validate_cases_requires_client_case_metadata(self):
        cases = {
            '/tmp/missing_meta.yaml': TestCase(
                case_name='missing metadata',
                steps=[{'step_name': 'fio_read', 'parameter': {'client': 'fs1'}}],
            )
        }
        executor = SuiteManagedRemoteCacheExecutor(self.env, cases)

        summary = executor.validate_cases(['/tmp/missing_meta.yaml'], strict_verify=True)

        self.assertFalse(summary.success)
        messages = [issue.message for issue in summary.errors]
        self.assertIn('case_id is required', messages)
        self.assertIn('run_level is required', messages)

    def test_validate_cases_rejects_duplicate_case_id(self):
        cases = {
            '/tmp/case1.yaml': TestCase(
                case_name='case 1',
                metadata={'case_id': 'TC-CLIENT-UNIT-002', 'run_level': 'smoke'},
                steps=[{'step_name': 'fio_read', 'parameter': {'client': 'fs1'}}],
            ),
            '/tmp/case2.yaml': TestCase(
                case_name='case 2',
                metadata={'case_id': 'TC-CLIENT-UNIT-002', 'run_level': 'regression'},
                steps=[{'step_name': 'fio_read', 'parameter': {'client': 'fs1'}}],
            ),
        }
        executor = SuiteManagedRemoteCacheExecutor(self.env, cases)

        summary = executor.validate_cases(['/tmp/case1.yaml', '/tmp/case2.yaml'], strict_verify=True)

        self.assertFalse(summary.success)
        self.assertTrue(any('duplicate case_id' in issue.message for issue in summary.errors))

    def test_validate_cases_rejects_invalid_run_level(self):
        cases = {
            '/tmp/bad_level.yaml': TestCase(
                case_name='bad level',
                metadata={'case_id': 'TC-CLIENT-UNIT-003', 'run_level': 'daily'},
                steps=[{'step_name': 'fio_read', 'parameter': {'client': 'fs1'}}],
            )
        }
        executor = SuiteManagedRemoteCacheExecutor(self.env, cases)

        summary = executor.validate_cases(['/tmp/bad_level.yaml'], strict_verify=True)

        self.assertFalse(summary.success)
        self.assertTrue(any('invalid run_level' in issue.message for issue in summary.errors))

    def test_validate_cases_requires_explicit_timeout_for_large_fio(self):
        cases = {
            '/tmp/large_fio.yaml': TestCase(
                case_name='large fio',
                metadata={'case_id': 'TC-CLIENT-UNIT-100', 'run_level': 'nightly'},
                steps=[
                    {'step_name': 'mount_client', 'parameter': {'client': 'fs1'}},
                    {
                        'step_name': 'fio_write',
                        'parameter': {'client': 'fs1', 'size': '20G'},
                    },
                ],
            )
        }
        executor = SuiteManagedRemoteCacheExecutor(self.env, cases)

        summary = executor.validate_cases(['/tmp/large_fio.yaml'], strict_verify=True)

        self.assertFalse(summary.success)
        self.assertTrue(any('fio_timeout is required for fio size >= 20G' in issue.message for issue in summary.errors))

    def test_validate_cases_rejects_too_small_timeout_for_100g_fio(self):
        cases = {
            '/tmp/large_fio.yaml': TestCase(
                case_name='large fio',
                metadata={'case_id': 'TC-CLIENT-UNIT-101', 'run_level': 'nightly'},
                steps=[
                    {'step_name': 'mount_clients', 'parameter': {'clients': ['fs1', 'fs2', 'fs3']}},
                    {
                        'step_name': 'fio_write_clients',
                        'parameter': {'clients': ['fs1', 'fs2', 'fs3'], 'size': '100G', 'fio_timeout': 600},
                    },
                ],
            )
        }
        executor = SuiteManagedRemoteCacheExecutor(self.env, cases)

        summary = executor.validate_cases(['/tmp/large_fio.yaml'], strict_verify=True)

        self.assertFalse(summary.success)
        self.assertTrue(any('fio_timeout must be >= 1200 for fio size >= 100G' in issue.message for issue in summary.errors))

    def test_validate_cases_rejects_fio_timeout_smaller_than_runtime_buffer(self):
        cases = {
            '/tmp/runtime_fio.yaml': TestCase(
                case_name='runtime fio',
                metadata={'case_id': 'TC-CLIENT-UNIT-102', 'run_level': 'nightly'},
                steps=[
                    {'step_name': 'mount_client', 'parameter': {'client': 'fs1'}},
                    {
                        'step_name': 'fio_read',
                        'parameter': {'client': 'fs1', 'size': '100M', 'runtime': 60, 'fio_timeout': 100},
                    },
                ],
            )
        }
        executor = SuiteManagedRemoteCacheExecutor(self.env, cases)

        summary = executor.validate_cases(['/tmp/runtime_fio.yaml'], strict_verify=True)

        self.assertFalse(summary.success)
        self.assertTrue(any('fio_timeout must be at least runtime + 60s' in issue.message for issue in summary.errors))

    def test_validate_cases_accepts_large_fio_timeout_budget(self):
        cases = {
            '/tmp/large_fio.yaml': TestCase(
                case_name='large fio',
                metadata={'case_id': 'TC-CLIENT-UNIT-103', 'run_level': 'nightly'},
                steps=[
                    {'step_name': 'mount_client', 'parameter': {'client': 'fs1'}},
                    {
                        'step_name': 'fio_read',
                        'parameter': {'client': 'fs1', 'size': '100G', 'fio_timeout': 1800},
                    },
                ],
            )
        }
        executor = SuiteManagedRemoteCacheExecutor(self.env, cases)

        summary = executor.validate_cases(['/tmp/large_fio.yaml'], strict_verify=True)

        self.assertTrue(summary.success, [issue.format() for issue in summary.issues])

    def test_validate_cases_rejects_io_before_mount_for_normal_case(self):
        cases = {
            '/tmp/bad_flow.yaml': TestCase(
                case_name='bad flow',
                metadata={'case_id': 'TC-CLIENT-UNIT-004', 'run_level': 'smoke'},
                steps=[{'step_name': 'fio_read', 'parameter': {'client': 'fs1'}}],
            )
        }
        executor = SuiteManagedRemoteCacheExecutor(self.env, cases)

        summary = executor.validate_cases(['/tmp/bad_flow.yaml'], strict_verify=True)

        self.assertFalse(summary.success)
        self.assertTrue(any('requires mounted client' in issue.message for issue in summary.errors))

    def test_validate_cases_requires_exit_verify_after_kill_client(self):
        cases = {
            '/tmp/bad_kill.yaml': TestCase(
                case_name='bad kill',
                metadata={'case_id': 'TC-CLIENT-UNIT-005', 'run_level': 'smoke'},
                steps=[
                    {'step_name': 'mount_client', 'parameter': {'client': 'fs1'}},
                    {'step_name': 'kill_client', 'parameter': {'client': 'fs1'}},
                ],
            )
        }
        executor = SuiteManagedRemoteCacheExecutor(self.env, cases)

        summary = executor.validate_cases(['/tmp/bad_kill.yaml'], strict_verify=True)

        self.assertFalse(summary.success)
        self.assertTrue(any('must be followed by verify_client_exited' in issue.message for issue in summary.errors))

    def test_validate_cases_requires_cache_mutation_metadata(self):
        cases = {
            '/tmp/bad_cache_mutation.yaml': TestCase(
                case_name='bad cache mutation',
                metadata={'case_id': 'TC-CLIENT-UNIT-006', 'run_level': 'smoke'},
                steps=[
                    {'step_name': 'mount_client', 'parameter': {'client': 'fs1'}},
                    {'step_name': 'clear_remote_cache_via_api', 'parameter': {}},
                ],
            )
        }
        executor = SuiteManagedRemoteCacheExecutor(self.env, cases)

        summary = executor.validate_cases(['/tmp/bad_cache_mutation.yaml'], strict_verify=True)

        self.assertFalse(summary.success)
        self.assertTrue(any('cache-mutating step requires' in issue.message for issue in summary.errors))

    def test_kill_client_fails_when_no_process_matches_mount(self):
        executor = ClientProcessExecutor(self.env, process_output='')

        result = executor._step_kill_client({'client': 'fs1', 'signal': 15})

        self.assertFalse(result['success'])
        self.assertIn('No dingo-client process found', result['message'])
        self.assertFalse(any('kill -15' in cmd for _, cmd, _ in executor.commands))

    def test_verify_client_exited_requires_process_and_mount_to_be_gone(self):
        executor = ClientProcessExecutor(
            self.env,
            process_output='',
            mount_output='dingofs on /home/dingofs/mount_dingofs type fuse\n',
            mount_rc=0,
        )

        with patch('src.client_test.mixins.process_ops.time.sleep', return_value=None):
            result = executor._step_verify_client_exited({'client': 'fs1', 'timeout': 3})

        self.assertFalse(result['success'])
        self.assertIn('still present', result['message'])

    def test_verify_client_exited_passes_after_process_exit_and_unmount(self):
        executor = ClientProcessExecutor(self.env, process_output='', mount_output='', mount_rc=1)

        with patch('src.client_test.mixins.process_ops.time.sleep', return_value=None):
            result = executor._step_verify_client_exited({'client': 'fs1', 'timeout': 3})

        self.assertTrue(result['success'], result)
        self.assertIn('unmounted', result['message'])

    def test_smooth_upgrade_client_runs_target_binary_without_unmount(self):
        env = EnvironmentConfig(mds_addr='mds-host:6900')
        env.smooth_upgrade_target_client_binary = SmoothUpgradeExecutor.target_binary
        env.clients = [
            ClientConfig(
                host='host1',
                fs_name='fs',
                mount_path='/home/dingofs/mount_dingofs',
                client_conf_path='/conf/client.conf',
            )
        ]
        executor = SmoothUpgradeExecutor(env)

        result = executor._step_smooth_upgrade_client({
            'client': 'fs1',
            'override_args': {
                '--cache_store': 'disk',
                '--cache_group': '',
                '--vfs_data_writeback': True,
            },
        })

        self.assertTrue(result['success'], result)
        commands = [cmd for _, cmd, _ in executor.commands]
        self.assertIn(f'test -x {SmoothUpgradeExecutor.target_binary}', commands)
        upgrade_commands = [
            cmd for cmd in commands
            if SmoothUpgradeExecutor.target_binary in cmd and 'mds://mds-host:6900/fs' in cmd
        ]
        self.assertEqual(len(upgrade_commands), 1)
        upgrade_cmd = upgrade_commands[0]
        self.assertIn('mds://mds-host:6900/fs', upgrade_cmd)
        self.assertIn('/home/dingofs/mount_dingofs', upgrade_cmd)
        self.assertIn('--conf /conf/client.conf', upgrade_cmd)
        self.assertIn('--cache_group=', upgrade_cmd)
        self.assertIn('--vfs_data_writeback=true', upgrade_cmd)
        self.assertIn('--daemonize=true', upgrade_cmd)
        self.assertFalse(any('umount' in cmd for cmd in commands))

    def test_verify_client_process_exe_accepts_target_binary(self):
        self.env.smooth_upgrade_target_client_binary = SmoothUpgradeExecutor.target_binary
        executor = SmoothUpgradeExecutor(self.env)

        with patch('src.client_test.mixins.process_ops.time.sleep', return_value=None):
            result = executor._step_verify_client_process_exe({
                'client': 'fs1',
                'timeout': 3,
            })

        self.assertTrue(result['success'], result)
        commands = [cmd for _, cmd, _ in executor.commands]
        self.assertTrue(any("ps -ef | grep dingo-client" in cmd for cmd in commands))
        self.assertTrue(any('readlink -f /proc/1234/exe' == cmd for cmd in commands))

    def test_verify_client_process_exe_fails_on_unexpected_binary(self):
        self.env.smooth_upgrade_target_client_binary = SmoothUpgradeExecutor.target_binary
        executor = SmoothUpgradeExecutor(
            self.env,
            exe_path='/home/dingofs/.dingo/components/dingo-client/main/dingo-client',
        )

        with patch('src.client_test.mixins.process_ops.time.sleep', return_value=None):
            result = executor._step_verify_client_process_exe({
                'client': 'fs1',
                'timeout': 3,
            })

        self.assertFalse(result['success'])
        self.assertIn('expected', result['message'])

    def test_smooth_upgrade_yaml_is_not_a_remount_flow(self):
        repo_root = os.path.dirname(os.path.dirname(__file__))
        case_path = os.path.join(
            repo_root,
            'testcases/client_test_cases/verify_client/upgrade/client_smooth_upgrade_remount.yaml',
        )
        with open(case_path, 'r', encoding='utf-8') as f:
            data = yaml.safe_load(f) or {}

        steps = [
            step for step in data.get('steps', [])
            if isinstance(step, dict)
        ]
        names = [step.get('step_name') for step in steps]
        self.assertIn('smooth_upgrade_client', names)
        upgrade_index = names.index('smooth_upgrade_client')
        self.assertNotIn('stop_and_umount', names[:upgrade_index])
        self.assertIn('verify_client_process_exe', names[upgrade_index + 1:])
        upgrade_params = steps[upgrade_index].get('parameter') or {}
        verify_params = steps[names.index('verify_client_process_exe')].get('parameter') or {}
        self.assertNotIn('target_client_binary', upgrade_params)
        self.assertNotIn('expected_exe_path', verify_params)

    def test_clear_local_cache_via_api_restores_flags_after_query_failure(self):
        env = EnvironmentConfig()
        env.clients = [
            ClientConfig(
                host='host1',
                mount_path='/mnt/fs',
                client_conf={'--vfs_dummy_server_port': 10800},
            )
        ]
        executor = LocalCacheApiExecutor(env, query_rc=1)

        with patch('src.client_test.mixins.cache_usage_ops.time.sleep', return_value=None):
            result = executor._step_clear_local_cache_via_api({'client': 'fs1', 'timeout': 5})

        self.assertFalse(result['success'])
        commands = [cmd for _, cmd, _ in executor.commands]
        self.assertTrue(any('cache_expire_s?setvalue=259200' in cmd for cmd in commands))
        self.assertTrue(any('cache_cleanup_expire_interval_ms?setvalue=1000' in cmd for cmd in commands))

    def test_clear_local_cache_via_api_restores_original_flags(self):
        env = EnvironmentConfig()
        env.clients = [
            ClientConfig(
                host='host1',
                mount_path='/mnt/fs',
                client_conf={'--vfs_dummy_server_port': 10800},
            )
        ]
        executor = LocalCacheApiExecutor(env, flag_values={
            'cache_expire_s': '7200',
            'cache_cleanup_expire_interval_ms': '250',
        })

        with patch('src.client_test.mixins.cache_usage_ops.time.sleep', return_value=None):
            result = executor._step_clear_local_cache_via_api({'client': 'fs1', 'timeout': 5})

        self.assertTrue(result['success'], result)
        commands = [cmd for _, cmd, _ in executor.commands]
        self.assertTrue(any('/flags/cache_expire_s' in cmd and 'setvalue=' not in cmd for cmd in commands))
        self.assertTrue(any('/flags/cache_cleanup_expire_interval_ms' in cmd and 'setvalue=' not in cmd for cmd in commands))
        self.assertTrue(any('cache_expire_s?setvalue=7200' in cmd for cmd in commands))
        self.assertTrue(any('cache_cleanup_expire_interval_ms?setvalue=250' in cmd for cmd in commands))

    def test_parse_cache_flag_value_supports_brpc_table_output(self):
        raw = (
            "Name | Value | Description | Defined At\n"
            "---- | ----- | ----------- | ----------\n"
            "cache_expire_s (R) | 259200 | expiration seconds | cache.cpp\n"
        )

        self.assertEqual(ClientTestExecutor._parse_cache_flag_value('cache_expire_s', raw), '259200')

    def test_non_client_io_failure_runs_mount_finalizer(self):
        env = EnvironmentConfig(mds_addr='mds:6900', dingo_tool_path='/usr/bin/dingo')
        env.clients = [
            ClientConfig(
                host='host1',
                fs_name='fs-test',
                mount_path='/mnt/fs-test',
                client_conf_path='/conf/client.conf',
            )
        ]
        case_path = '/tmp/finalizer_failure.yaml'
        cases = {
            case_path: TestCase(
                case_name='finalizer failure case',
                steps=[
                    {
                        'step_name': 'mount_client',
                        'parameter': {'client': 'fs1'},
                    },
                    {
                        'step_name': 'fail_step',
                        'parameter': {},
                    },
                ],
            )
        }
        executor = FinalizerClientExecutor(env, cases)

        result = executor.run_test_case(case_path)

        self.assertFalse(result.success)
        self.assertIn(('stop_and_umount', 'fs1'), executor.events)
        self.assertTrue(any(step.step_name == 'finalizer_stop_and_umount' for step in result.step_results))

    def test_mount_client_with_disk_resource_injects_runtime_cache_dir(self):
        env = EnvironmentConfig(mds_addr='mds:1')
        env.clients = [
            ClientConfig(
                host='host1',
                fs_name='fs',
                mount_path='/mnt/fs',
                dingo_tool_path='/bin/dingo',
                client_conf_path='/conf/client.conf',
            )
        ]
        executor = DiskMountRecordingClientExecutor(env)
        executor._disk_runtime_tmp_dir = '/tmp/dingo-client-disk-test-run'

        result = executor._step_mount_client({
            'client': 'fs1',
            'mode': 'conf',
            'disk_resource': True,
            'override_args': {'--cache_store': 'disk'},
        })

        self.assertTrue(result['success'])
        self.assertEqual(len(executor.mounts), 1)
        self.assertIn(
            '--cache_dir=/tmp/dingo-client-disk-test-run/fs1/disk/mount/cache_data',
            executor.mounts[0]['extra_args'],
        )
        self.assertTrue(any(
            cmd == 'mkdir -p /tmp/dingo-client-disk-test-run/fs1/disk/mount/cache_data'
            for _, cmd, _ in executor.commands
        ))

    def test_mount_client_creates_multi_local_cache_dir_paths_without_size_suffix(self):
        env = EnvironmentConfig(mds_addr='mds:1')
        env.clients = [
            ClientConfig(
                host='host1',
                fs_name='fs',
                mount_path='/mnt/fs',
                dingo_tool_path='/bin/dingo',
                client_conf_path='/conf/client.conf',
            )
        ]
        executor = DiskMountRecordingClientExecutor(env)

        result = executor._step_mount_client({
            'client': 'fs1',
            'mode': 'conf',
            'override_args': {
                '--cache_store': 'disk',
                '--cache_group': '',
                '--cache_dir': '/mnt/cache1/dingofs-data:10240,/mnt/cache2/dingofs-data:20480',
            },
        })

        self.assertTrue(result['success'], result)
        commands = [cmd for _, cmd, _ in executor.commands]
        self.assertIn('mkdir -p /mnt/cache1/dingofs-data', commands)
        self.assertIn('mkdir -p /mnt/cache2/dingofs-data', commands)
        self.assertFalse(any('mkdir -p /mnt/cache1/dingofs-data:10240' in cmd for cmd in commands))
        self.assertIn(
            '--cache_dir=/mnt/cache1/dingofs-data:10240,/mnt/cache2/dingofs-data:20480',
            executor.mounts[0]['extra_args'],
        )

    def test_client_disk_resource_setup_fill_cleanup_uses_scoped_loop_cleanup(self):
        env = EnvironmentConfig()
        env.clients = [
            ClientConfig(
                host='host1',
                fs_name='fs',
                mount_path='/mnt/fs',
                dingo_tool_path='/bin/dingo',
                client_conf_path='/conf/client.conf',
            )
        ]
        executor = DiskRecordingClientExecutor(env)
        executor._disk_runtime_tmp_dir = '/tmp/dingo-client-disk-test-run'

        setup = executor._step_setup_test_disk({'client': 'fs1', 'size_mb': 64})
        fill = executor._step_fill_test_disk({'client': 'fs1', 'free_space_ratio': 0.10, 'min_free_mb': 5})
        cleanup = executor._step_cleanup_test_disk({'client': 'fs1'})

        self.assertTrue(setup['success'])
        self.assertTrue(fill['success'])
        self.assertTrue(cleanup['success'])
        command_text = '\n'.join(cmd for _, cmd, _ in executor.commands)
        self.assertIn('/tmp/dingo-client-disk-test-run/fs1/disk/disk.img', command_text)
        self.assertIn('grep /mnt/fs', command_text)
        self.assertIn('losetup -j /tmp/dingo-client-disk-test-run/fs1/disk/disk.img', command_text)
        self.assertNotIn('losetup -D', command_text)

    def test_prepare_client_path_for_disk_cache_dir_sets_mode_and_cleanup(self):
        env = EnvironmentConfig()
        env.clients = [
            ClientConfig(
                host='host1',
                fs_name='fs',
                mount_path='/mnt/fs',
                dingo_tool_path='/bin/dingo',
                client_conf_path='/conf/client.conf',
            )
        ]
        executor = DiskRecordingClientExecutor(env)
        executor._disk_runtime_tmp_dir = '/tmp/dingo-client-disk-test-run'
        executor._begin_case_finalizers(enabled=True)

        result = executor._step_prepare_client_path({
            'client': 'fs1',
            'path_kind': 'disk_cache_dir',
            'type': 'directory',
            'mode': '000',
            'clean_before': True,
            'restore_mode': '700',
        })

        self.assertTrue(result['success'], result)
        command_text = '\n'.join(cmd for _, cmd, _ in executor.commands)
        cache_dir = '/tmp/dingo-client-disk-test-run/fs1/disk/mount/cache_data'
        self.assertIn(f'rm -rf {cache_dir}', command_text)
        self.assertIn(f'mkdir -p {cache_dir}', command_text)
        self.assertIn(f'chmod 000 {cache_dir}', command_text)
        self.assertEqual(len(executor._case_finalizers), 1)
        self.assertEqual(executor._case_finalizers[0]['step_name'], 'cleanup_client_path')
        self.assertEqual(executor._case_finalizers[0]['params']['mode'], '700')

    def test_cleanup_client_path_restores_mode_and_marks_finalizer_done(self):
        env = EnvironmentConfig()
        env.clients = [
            ClientConfig(
                host='host1',
                fs_name='fs',
                mount_path='/mnt/fs',
                dingo_tool_path='/bin/dingo',
                client_conf_path='/conf/client.conf',
            )
        ]
        executor = DiskRecordingClientExecutor(env)
        executor._disk_runtime_tmp_dir = '/tmp/dingo-client-disk-test-run'
        cache_dir = '/tmp/dingo-client-disk-test-run/fs1/disk/mount/cache_data'
        executor._case_finalizer_keys.add(f'client-path:fs1:{cache_dir}')

        result = executor._step_cleanup_client_path({
            'client': 'fs1',
            'path_kind': 'disk_cache_dir',
            'mode': '700',
        })

        self.assertTrue(result['success'], result)
        command_text = '\n'.join(cmd for _, cmd, _ in executor.commands)
        self.assertIn(f'chmod 700 {cache_dir}', command_text)
        self.assertNotIn(f'client-path:fs1:{cache_dir}', executor._case_finalizer_keys)

    def test_stop_and_umount_force_kill_matches_dingo_client_process(self):
        env = EnvironmentConfig()
        env.clients = [
            ClientConfig(
                host='host1',
                fs_name='fs',
                mount_path='/mnt/fs',
                dingo_tool_path='/bin/dingo',
                client_conf_path='/conf/client.conf',
            )
        ]
        executor = ForceKillUmountExecutor(env)

        with patch('src.client_test.mixins.mount_ops.time.sleep', return_value=None):
            result = executor._step_stop_and_umount({'client': 'fs1'})

        self.assertTrue(result['success'], result)
        kill_commands = [
            cmd for _, cmd, _ in executor.commands
            if 'xargs -r kill -9' in cmd
        ]
        self.assertEqual(len(kill_commands), 1)
        self.assertIn('grep dingo-client', kill_commands[0])
        self.assertIn('grep /mnt/fs', kill_commands[0])
        self.assertNotIn('grep /bin/dingo', kill_commands[0])

    def test_client_io_single_group_reuses_mount_across_cases_and_tears_down_at_suite_end(self):
        root = self.executor._client_testcase_root()
        case1 = os.path.join(root, 'client_io/single_client_io/case1.yaml')
        case2 = os.path.join(root, 'client_io/single_client_io/case2.yaml')
        cases = {
            case1: TestCase(
                case_name='single 1',
                steps=[
                    {'step_name': 'fio_write', 'parameter': {'client': 'fs1'}},
                    {'step_name': 'fio_read', 'parameter': {'client': 'fs1'}},
                ],
            ),
            case2: TestCase(
                case_name='single 2',
                steps=[
                    {'step_name': 'fio_write', 'parameter': {'client': 'fs1'}},
                    {'step_name': 'fio_read', 'parameter': {'client': 'fs1'}},
                ],
            ),
        }
        executor = ClientIOMountGroupExecutor(self.env, cases)

        result1 = executor.run_test_case(case1)
        result2 = executor.run_test_case(case2)

        self.assertTrue(result1.success)
        self.assertTrue(result2.success)
        self.assertEqual(executor.events.count(('mount_client', 'fs1')), 1)
        self.assertEqual(executor.events.count(('verify_mount', 'fs1')), 1)
        self.assertEqual(executor.events.count(('cleanup_client_data', 'fs1')), 2)
        self.assertNotIn(('stop_and_umount', 'fs1'), executor.events)

        teardown = executor.after_suite(None)

        self.assertTrue(teardown['success'])
        self.assertEqual(executor.events.count(('stop_and_umount', 'fs1')), 1)

    def test_client_io_group_switch_tears_down_previous_group(self):
        root = self.executor._client_testcase_root()
        single_case = os.path.join(root, 'client_io/single_client_io/case.yaml')
        multi_case = os.path.join(root, 'client_io/multi_client_io/case.yaml')
        cases = {
            single_case: TestCase(
                case_name='single',
                steps=[
                    {'step_name': 'fio_write', 'parameter': {'client': 'fs1'}},
                    {'step_name': 'fio_read', 'parameter': {'client': 'fs1'}},
                ],
            ),
            multi_case: TestCase(
                case_name='multi',
                steps=[
                    {'step_name': 'fio_write_clients', 'parameter': {'clients': ['fs1', 'fs2']}},
                    {'step_name': 'fio_read_clients', 'parameter': {'clients': ['fs1', 'fs2']}},
                ],
            ),
        }
        executor = ClientIOMountGroupExecutor(self.env, cases)

        self.assertTrue(executor.run_test_case(single_case).success)
        self.assertTrue(executor.run_test_case(multi_case).success)

        stop_index = executor.events.index(('stop_and_umount', 'fs1'))
        mount_multi_index = executor.events.index(('mount_clients', ('fs1', 'fs2')))
        self.assertLess(stop_index, mount_multi_index)
        self.assertEqual(executor.events.count(('cleanup_client_data', 'fs1')), 1)
        self.assertEqual(executor.events.count(('cleanup_clients_data', ('fs1', 'fs2'))), 1)

    def test_client_io_dirty_failure_collects_diagnostics_cleans_and_tears_down(self):
        root = self.executor._client_testcase_root()
        case1 = os.path.join(root, 'client_io/multi_client_io/case1.yaml')
        case2 = os.path.join(root, 'client_io/multi_client_io/case2.yaml')
        cases = {
            case1: TestCase(
                case_name='multi dirty',
                steps=[
                    {'step_name': 'fio_write_clients', 'parameter': {'clients': ['fs1', 'fs2']}},
                    {'step_name': 'fio_read_clients', 'parameter': {'clients': ['fs1', 'fs2']}},
                ],
            ),
            case2: TestCase(
                case_name='multi clean',
                steps=[
                    {'step_name': 'fio_write_clients', 'parameter': {'clients': ['fs1', 'fs2']}},
                    {'step_name': 'fio_read_clients', 'parameter': {'clients': ['fs1', 'fs2']}},
                ],
            ),
        }
        executor = ClientIOMountGroupExecutor(self.env, cases)
        executor.failures_remaining['fio_read_clients'] = 1

        result1 = executor.run_test_case(case1)
        result2 = executor.run_test_case(case2)

        self.assertFalse(result1.success)
        self.assertTrue(result2.success)
        self.assertEqual(executor.events.count(('mount_clients', ('fs1', 'fs2'))), 2)
        self.assertEqual(executor.events.count(('stop_and_umount_clients', ('fs1', 'fs2'))), 1)
        diagnostics_index = executor.events.index(('diagnostics', 'multi_client_io', result1.error_message))
        cleanup_index = executor.events.index(('cleanup_clients_data', ('fs1', 'fs2')))
        teardown_index = executor.events.index(('stop_and_umount_clients', ('fs1', 'fs2')))
        self.assertLess(diagnostics_index, cleanup_index)
        self.assertLess(cleanup_index, teardown_index)
        self.assertIn(('cleanup_timeout', 60), executor.events)

    def test_client_io_pending_cleanup_runs_after_remount_before_next_case(self):
        root = self.executor._client_testcase_root()
        case1 = os.path.join(root, 'client_io/multi_client_io/pending1.yaml')
        case2 = os.path.join(root, 'client_io/multi_client_io/pending2.yaml')
        cases = {
            case1: TestCase(
                case_name='multi dirty cleanup failed',
                steps=[
                    {'step_name': 'fio_write_clients', 'parameter': {'clients': ['fs1', 'fs2']}},
                    {'step_name': 'fio_read_clients', 'parameter': {'clients': ['fs1', 'fs2']}},
                ],
            ),
            case2: TestCase(
                case_name='multi after pending cleanup',
                steps=[
                    {'step_name': 'fio_write_clients', 'parameter': {'clients': ['fs1', 'fs2']}},
                    {'step_name': 'fio_read_clients', 'parameter': {'clients': ['fs1', 'fs2']}},
                ],
            ),
        }
        executor = ClientIOMountGroupExecutor(self.env, cases)
        executor.failures_remaining['fio_read_clients'] = 1
        executor.cleanup_failures_remaining = 1

        result1 = executor.run_test_case(case1)
        result2 = executor.run_test_case(case2)

        self.assertFalse(result1.success)
        self.assertTrue(result2.success)
        self.assertEqual(executor.events.count(('mount_clients', ('fs1', 'fs2'))), 2)
        first_teardown = executor.events.index(('stop_and_umount_clients', ('fs1', 'fs2')))
        second_mount = executor.events.index(
            ('mount_clients', ('fs1', 'fs2')),
            executor.events.index(('mount_clients', ('fs1', 'fs2'))) + 1,
        )
        pending_cleanup = executor.events.index(
            ('cleanup_clients_data', ('fs1', 'fs2')),
            second_mount,
        )
        second_case_write = executor.events.index(
            ('fio_write_clients', ('fs1', 'fs2')),
            pending_cleanup,
        )
        self.assertLess(first_teardown, second_mount)
        self.assertLess(second_mount, pending_cleanup)
        self.assertLess(pending_cleanup, second_case_write)
        self.assertIn(('cleanup_timeout', 600), executor.events)

    def test_mount_client_injects_env_shared_cache_group_by_default(self):
        env = EnvironmentConfig(
            mds_addr='mds:1',
            remote_caches=[
                RemoteCacheConfig(remote_cache_conf={'--group_name': 'client-gn-auto'}),
            ],
        )
        env.clients = [
            ClientConfig(
                host='host1',
                fs_name='fs',
                mount_path='/mnt/fs',
                dingo_tool_path='/bin/dingo',
                client_conf_path='/conf/client.conf',
            )
        ]
        executor = RecordingClientExecutor(env)
        executor.shared_cache_group_name = 'client-gn-auto'

        result = executor._step_mount_client({'client': 'fs1', 'mode': 'conf'})

        self.assertTrue(result['success'])
        mount_commands = [cmd for _, cmd, _ in executor.commands if ' fs mount ' in cmd]
        self.assertEqual(len(mount_commands), 1)
        self.assertIn('--cache_group=client-gn-auto', mount_commands[0])

    def test_mount_client_keeps_explicit_empty_cache_group(self):
        env = EnvironmentConfig(
            mds_addr='mds:1',
            remote_caches=[
                RemoteCacheConfig(remote_cache_conf={'--group_name': 'client-gn-auto'}),
            ],
        )
        env.clients = [
            ClientConfig(
                host='host1',
                fs_name='fs',
                mount_path='/mnt/fs',
                dingo_tool_path='/bin/dingo',
                client_conf_path='/conf/client.conf',
            )
        ]
        executor = RecordingClientExecutor(env)
        executor.shared_cache_group_name = 'client-gn-auto'

        result = executor._step_mount_client({
            'client': 'fs1',
            'mode': 'conf',
            'override_args': {'--cache_group': ''},
        })

        self.assertTrue(result['success'])
        mount_commands = [cmd for _, cmd, _ in executor.commands if ' fs mount ' in cmd]
        self.assertEqual(len(mount_commands), 1)
        self.assertIn('--cache_group=', mount_commands[0])
        self.assertNotIn('--cache_group=client-gn-auto', mount_commands[0])

    def test_verify_cache_member_accepts_offline_members(self):
        env = EnvironmentConfig(
            mds_addr='mds-host:26900',
            dingo_tool_path='/usr/bin/dingo',
            remote_caches=[
                RemoteCacheConfig(remote_cache_conf={'--group_name': 'client-gn-auto'}),
            ],
        )
        members = [
            {
                'member_id': 'member-1',
                'group_name': 'client-gn-auto',
                'state': 3,
                'ip': '10.0.0.1',
                'port': 50020,
            }
        ]
        executor = CacheMemberExecutor(env, members)

        result = executor._step_verify_cache_member(
            {},
            {'total_count': '>0', 'online_count': '=0'},
        )

        self.assertTrue(result['success'])
        self.assertIn("total_count: actual=1, expect=>0", result['output'])
        self.assertIn("online_count: actual=0, expect==0", result['output'])
        self.assertEqual(executor.commands[0][0], 'mds-host')

    def test_cleanup_cache_members_deletes_offline_members(self):
        env = EnvironmentConfig(
            mds_addr='mds-host:26900',
            dingo_tool_path='/usr/bin/dingo',
            remote_caches=[
                RemoteCacheConfig(remote_cache_conf={'--group_name': 'client-gn-auto'}),
            ],
        )
        members = [
            {
                'member_id': 'member-1',
                'group_name': 'client-gn-auto',
                'state': 3,
                'locked': True,
                'ip': '10.0.0.1',
                'port': 50020,
            }
        ]
        executor = CacheMemberExecutor(env, members)

        result = executor._step_cleanup_cache_members(
            {'group_name': 'client-gn-auto', 'timeout': 5},
        )

        self.assertTrue(result['success'])
        command_text = '\n'.join(cmd for _, cmd, _ in executor.commands)
        self.assertIn('cache member unlock', command_text)
        self.assertIn('cache member leave', command_text)
        self.assertIn('cache member delete member-1', command_text)
        self.assertEqual(executor.members, [])

    def test_cleanup_cache_members_can_filter_by_endpoint(self):
        env = EnvironmentConfig(
            mds_addr='mds-host:26900',
            dingo_tool_path='/usr/bin/dingo',
            remote_caches=[
                RemoteCacheConfig(remote_cache_conf={'--group_name': 'client-gn-auto'}),
            ],
        )
        members = [
            {
                'member_id': 'member-1',
                'group_name': 'client-gn-auto',
                'state': 3,
                'ip': '10.0.0.1',
                'port': 50020,
            },
            {
                'member_id': 'member-2',
                'group_name': 'client-gn-auto',
                'state': 3,
                'ip': '10.0.0.2',
                'port': 50020,
            },
        ]
        executor = CacheMemberExecutor(env, members)

        result = executor._step_cleanup_cache_members(
            {'group_name': 'client-gn-auto', 'ip': '10.0.0.1', 'port': 50020, 'timeout': 5},
        )

        self.assertTrue(result['success'])
        command_text = '\n'.join(cmd for _, cmd, _ in executor.commands)
        self.assertIn('cache member delete member-1', command_text)
        self.assertNotIn('cache member delete member-2', command_text)
        self.assertEqual([member['member_id'] for member in executor.members], ['member-2'])

    def test_cleanup_cache_members_can_filter_orphan_member_without_group(self):
        env = EnvironmentConfig(
            mds_addr='mds-host:26900',
            dingo_tool_path='/usr/bin/dingo',
        )
        members = [
            {
                'member_id': 'member-1',
                'state': 3,
                'ip': '10.0.0.1',
                'port': 50020,
                'locked': True,
            },
            {
                'member_id': 'member-2',
                'state': 3,
                'ip': '10.0.0.2',
                'port': 50020,
            },
        ]
        executor = CacheMemberExecutor(env, members)

        result = executor._step_cleanup_cache_members(
            {'ip': '10.0.0.1', 'port': 50020, 'timeout': 5},
        )

        self.assertTrue(result['success'])
        command_text = '\n'.join(cmd for _, cmd, _ in executor.commands)
        self.assertIn('cache member unlock', command_text)
        self.assertIn('cache member delete member-1', command_text)
        self.assertNotIn('cache member leave', command_text)
        self.assertEqual([member['member_id'] for member in executor.members], ['member-2'])

    def test_cleanup_cache_members_can_defer_active_members_without_delete(self):
        env = EnvironmentConfig(
            mds_addr='mds-host:26900',
            dingo_tool_path='/usr/bin/dingo',
            remote_caches=[
                RemoteCacheConfig(remote_cache_conf={'--group_name': 'client-gn-auto'}),
            ],
        )
        members = [
            {
                'member_id': 'member-active',
                'group_name': 'client-gn-auto',
                'state': 1,
                'locked': True,
                'ip': '10.0.0.1',
                'port': 50020,
            }
        ]
        executor = CacheMemberExecutor(env, members)

        result = executor._step_cleanup_cache_members(
            {
                'group_name': 'client-gn-auto',
                'timeout': 5,
                'wait_offline': False,
                'skip_active_without_wait': True,
            },
        )

        self.assertTrue(result['success'])
        self.assertIn('Deferred 1 active cache members', result['message'])
        command_text = '\n'.join(cmd for _, cmd, _ in executor.commands)
        self.assertNotIn('cache member unlock', command_text)
        self.assertNotIn('cache member leave', command_text)
        self.assertNotIn('cache member delete member-active', command_text)
        self.assertEqual([member['member_id'] for member in executor.members], ['member-active'])

    def test_verify_cache_member_can_filter_by_endpoint(self):
        env = EnvironmentConfig(
            mds_addr='mds-host:26900',
            dingo_tool_path='/usr/bin/dingo',
            remote_caches=[
                RemoteCacheConfig(remote_cache_conf={'--group_name': 'client-gn-auto'}),
            ],
        )
        members = [
            {
                'member_id': 'member-1',
                'group_name': 'client-gn-auto',
                'state': 1,
                'ip': '10.0.0.1',
                'port': 50020,
            },
            {
                'member_id': 'member-2',
                'group_name': 'client-gn-auto',
                'state': 3,
                'ip': '10.0.0.2',
                'port': 50020,
            },
        ]
        executor = CacheMemberExecutor(env, members)

        result = executor._step_verify_cache_member(
            {'group_name': 'client-gn-auto', 'ip': '10.0.0.2', 'port': 50020, 'timeout': 5},
            {'total_count': '1', 'online_count': '=0'},
        )

        self.assertTrue(result['success'])
        self.assertIn("total_count: actual=1, expect=1", result['output'])
        self.assertIn("online_count: actual=0, expect==0", result['output'])

    def test_start_cache_uses_member_args_when_remote_conf_exists(self):
        env = EnvironmentConfig(
            mds_addr='mds-host:26900',
            dingo_tool_path='/usr/bin/dingo',
            remote_caches=[
                RemoteCacheConfig(
                    host='cache-host',
                    dingo_tool_path='/usr/bin/dingo',
                    remote_cache_conf_path='/etc/dingo-cache.conf',
                    remote_cache_conf={
                        '--id': 'cache-id-1',
                        '--group_name': 'client-gn-auto',
                        '--listen_ip': '10.0.0.1',
                        '--listen_port': 50020,
                    },
                ),
            ],
        )
        executor = StartCacheExecutor(env)

        result = executor._step_start_cache({
            'cache': 'cache1',
            'override_args': {'--group_name': 'override-group'},
        })

        self.assertTrue(result['success'])
        start_commands = [cmd for _, cmd, _ in executor.commands if 'cache start' in cmd]
        self.assertEqual(len(start_commands), 1)
        self.assertIn('--id cache-id-1', start_commands[0])
        self.assertIn('--conf /etc/dingo-cache.conf', start_commands[0])
        self.assertIn('--group_name override-group', start_commands[0])

    def test_start_cache_generates_member_id_when_missing(self):
        env = EnvironmentConfig(
            mds_addr='mds-host:26900',
            dingo_tool_path='/usr/bin/dingo',
            remote_caches=[
                RemoteCacheConfig(
                    host='cache-host',
                    dingo_tool_path='/usr/bin/dingo',
                    remote_cache_conf_path='/etc/dingo-cache.conf',
                    remote_cache_conf={
                        '--group_name': 'client-gn-auto',
                        '--listen_ip': '10.0.0.1',
                        '--listen_port': 50020,
                    },
                ),
            ],
        )
        executor = StartCacheExecutor(env)

        result = executor._step_start_cache({
            'cache': 'cache1',
            'override_args': {'--group_name': 'override-group'},
        })

        self.assertTrue(result['success'])
        start_commands = [cmd for _, cmd, _ in executor.commands if 'cache start' in cmd]
        self.assertEqual(len(start_commands), 1)
        member_id = env.remote_caches[0].member_id
        self.assertTrue(member_id)
        self.assertIn(f'--id {member_id}', start_commands[0])
        self.assertIn('--conf /etc/dingo-cache.conf', start_commands[0])
        self.assertIn('--group_name override-group', start_commands[0])

    def test_start_cache_converts_legacy_loglevel_arg(self):
        env = EnvironmentConfig(
            mds_addr='mds-host:26900',
            dingo_tool_path='/usr/bin/dingo',
            remote_caches=[
                RemoteCacheConfig(
                    host='cache-host',
                    dingo_tool_path='/usr/bin/dingo',
                    remote_cache_conf_path='/etc/dingo-cache.conf',
                    remote_cache_conf={
                        '--id': 'cache-id-1',
                        '--group_name': 'client-gn-auto',
                        '--listen_ip': '10.0.0.1',
                        '--listen_port': 50020,
                    },
                ),
            ],
        )
        executor = StartCacheWithRemoteConfExecutor(env, '--loglevel=9\n')

        result = executor._step_start_cache({'cache': 'cache1'})

        self.assertTrue(result['success'])
        start_commands = [cmd for _, cmd, _ in executor.commands if 'cache start' in cmd]
        self.assertEqual(len(start_commands), 1)
        self.assertNotIn('--loglevel', start_commands[0])
        self.assertIn('--log_v 9', start_commands[0])

    def test_managed_remote_cache_group_reads_conf_path(self):
        env = EnvironmentConfig(
            remote_caches=[
                RemoteCacheConfig(
                    host='cache-host',
                    remote_cache_conf_path='/etc/dingo-cache.conf',
                ),
            ],
        )
        executor = RemoteConfClientExecutor(env, '--group_name test-gn-auto\n--listen_port 50020\n')

        result = executor._resolve_managed_remote_cache_group()

        self.assertTrue(result['success'])
        self.assertEqual(result['group_name'], 'test-gn-auto')
        self.assertEqual(executor.commands[0][1], 'cat /etc/dingo-cache.conf')

    def test_clear_remote_cache_via_api_reads_conf_path(self):
        env = EnvironmentConfig(
            remote_caches=[
                RemoteCacheConfig(
                    host='cache-host',
                    remote_cache_conf_path='/etc/dingo-cache.conf',
                ),
            ],
        )
        executor = RemoteConfClientExecutor(
            env,
            '--group_name test-gn-auto\n--listen_ip 10.0.0.1\n--listen_port 50020\n',
            flag_values={
                'cache_expire_s': '3600',
                'cache_cleanup_expire_interval_ms': '200',
            },
        )

        with patch('src.client_test.mixins.cache_usage_ops.time.sleep', return_value=None):
            result = executor._step_clear_remote_cache_via_api({})

        self.assertTrue(result['success'], result)
        commands = [cmd for _, cmd, _ in executor.commands]
        self.assertIn('cat /etc/dingo-cache.conf', commands)
        self.assertTrue(any('http://10.0.0.1:50020/flags/cache_expire_s' in cmd for cmd in commands))
        self.assertTrue(any('cache_expire_s?setvalue=3600' in cmd for cmd in commands))
        self.assertTrue(any('cache_cleanup_expire_interval_ms?setvalue=200' in cmd for cmd in commands))
        self.assertFalse(any('http://10.0.0.1:9300/' in cmd for cmd in commands))

    def test_start_isolated_cache_creates_multi_cache_dir_paths_without_size_suffix(self):
        env = EnvironmentConfig(
            mds_addr='mds:1',
            remote_caches=[
                RemoteCacheConfig(
                    host='cache-host',
                    dingo_tool_path='/bin/dingo',
                    remote_cache_conf_path='/etc/dingo-cache.conf',
                    remote_cache_conf={
                        '--group_name': 'client-gn-auto',
                        '--listen_ip': '10.0.0.1',
                        '--listen_port': 50020,
                        '--log_dir': '/tmp/dingo-cache-log',
                    },
                ),
            ],
        )
        executor = StartCacheExecutor(env)

        result = executor._step_start_isolated_cache({
            'cache': 'cache1',
            'override_args': {
                '--cache_dir': '/mnt/cache1/data:10240,/mnt/cache2/data:20480',
            },
        })

        self.assertTrue(result['success'], result)
        commands = [cmd for _, cmd, _ in executor.commands]
        self.assertIn('mkdir -p /mnt/cache1/data', commands)
        self.assertIn('mkdir -p /mnt/cache2/data', commands)
        self.assertFalse(any('mkdir -p /mnt/cache1/data:10240' in cmd for cmd in commands))
        start_commands = [cmd for cmd in commands if 'cache start' in cmd]
        self.assertEqual(len(start_commands), 1)
        self.assertIn("--cache_dir /mnt/cache1/data:10240,/mnt/cache2/data:20480", start_commands[0])

    def test_start_isolated_cache_supports_args_without_conf_path(self):
        env = EnvironmentConfig(
            mds_addr='mds:1',
            remote_caches=[
                RemoteCacheConfig(
                    host='cache-host',
                    dingo_tool_path='/bin/dingo',
                    remote_cache_conf={
                        '--group_name': 'client-gn-auto',
                        '--listen_ip': '10.0.0.1',
                        '--listen_port': 50020,
                    },
                ),
            ],
        )
        executor = StartCacheExecutor(env)

        result = executor._step_start_isolated_cache({
            'cache': 'cache1',
            'override_args': {
                '--cache_dir': '/mnt/cache1/data:10240,/mnt/cache2/data:20480',
            },
        })

        self.assertTrue(result['success'], result)
        start_commands = [cmd for _, cmd, _ in executor.commands if 'cache start' in cmd]
        self.assertEqual(len(start_commands), 1)
        self.assertNotIn('--conf ', start_commands[0])
        self.assertIn('--group_name ', start_commands[0])
        self.assertIn('--cache_dir /mnt/cache1/data:10240,/mnt/cache2/data:20480', start_commands[0])

    def test_verify_cache_disk_dir_size_ratio_uses_isolated_cache_context(self):
        env = EnvironmentConfig(
            remote_caches=[
                RemoteCacheConfig(
                    host='cache-host',
                    remote_cache_conf={
                        '--listen_ip': '10.0.0.1',
                        '--listen_port': 50020,
                    },
                ),
            ],
        )
        mib = 1024 * 1024
        executor = CacheDiskRatioExecutor(
            env,
            '\n'.join([
                f'dingofs_disk_cache_0_used_bytes: {100 * mib}',
                f'dingofs_disk_cache_1_used_bytes: {200 * mib}',
            ]),
        )
        executor._isolated_cache_contexts['cache1'] = {
            '--listen_ip': '10.0.0.2',
            '--listen_port': '51001',
            '--cache_dir': '/mnt/cache1/data:10240,/mnt/cache2/data:20480',
        }

        result = executor._step_verify_cache_disk_dir_size_ratio({
            'cache': 'cache1',
            'tolerance': 0.02,
            'min_total_used_mb': 1,
        })

        self.assertTrue(result['success'], result)
        self.assertIn('expected_ratio=0.333', result['message'])
        commands = [cmd for _, cmd, _ in executor.commands]
        self.assertTrue(any('http://10.0.0.2:51001/vars/' in cmd for cmd in commands))

    def test_verify_cache_disk_dir_size_ratio_supports_local_client_endpoint(self):
        env = EnvironmentConfig()
        env.clients = [
            ClientConfig(
                host='client-host',
                fs_name='fs',
                mount_path='/mnt/fs',
                client_conf={
                    '--vfs_dummy_server_port': '11000',
                    '--cache_dir': '/mnt/cache1/data:10240,/mnt/cache2/data:20480',
                },
            )
        ]
        mib = 1024 * 1024
        executor = CacheDiskRatioExecutor(
            env,
            '\n'.join([
                f'dingofs_disk_cache_0_used_bytes: {100 * mib}',
                f'dingofs_disk_cache_1_used_bytes: {200 * mib}',
            ]),
        )

        result = executor._step_verify_cache_disk_dir_size_ratio({
            'target': 'client',
            'client': 'fs1',
            'tolerance': 0.02,
            'min_total_used_mb': 1,
        })

        self.assertTrue(result['success'], result)
        self.assertIn('client fs1 client-host:11000', result['message'])
        commands = [cmd for _, cmd, _ in executor.commands]
        self.assertTrue(any('http://client-host:11000/vars/' in cmd for cmd in commands))

    def test_verify_cache_disk_dir_size_ratio_falls_back_to_local_cache_dir_usage(self):
        env = EnvironmentConfig()
        env.clients = [
            ClientConfig(
                host='client-host',
                fs_name='fs',
                mount_path='/mnt/fs',
                client_conf={
                    '--vfs_dummy_server_port': '11000',
                    '--cache_dir': '/mnt/cache1/data:10240,/mnt/cache2/data:20480',
                },
            )
        ]
        mib = 1024 * 1024
        executor = CacheDiskRatioExecutor(
            env,
            f'dingofs_disk_cache_0_used_bytes: {300 * mib}',
            du_outputs={
                '/mnt/cache1/data': 100 * mib,
                '/mnt/cache2/data': 200 * mib,
            },
        )

        result = executor._step_verify_cache_disk_dir_size_ratio({
            'target': 'client',
            'client': 'fs1',
            'tolerance': 0.02,
            'min_total_used_mb': 1,
        })

        self.assertTrue(result['success'], result)
        self.assertIn('verified by cache dir usage', result['message'])
        commands = [cmd for _, cmd, _ in executor.commands]
        self.assertIn('du -sb /mnt/cache1/data', commands)
        self.assertIn('du -sb /mnt/cache2/data', commands)

    def test_verify_cache_disk_dir_size_ratio_fails_when_distribution_is_flat(self):
        env = EnvironmentConfig(
            remote_caches=[
                RemoteCacheConfig(
                    host='cache-host',
                    remote_cache_conf={
                        '--listen_ip': '10.0.0.1',
                        '--listen_port': 50020,
                        '--cache_dir': '/mnt/cache1/data:10240,/mnt/cache2/data:20480',
                    },
                ),
            ],
        )
        mib = 1024 * 1024
        executor = CacheDiskRatioExecutor(
            env,
            '\n'.join([
                f'dingofs_disk_cache_0_used_bytes: {100 * mib}',
                f'dingofs_disk_cache_1_used_bytes: {100 * mib}',
            ]),
        )

        with patch('src.client_test.mixins.cache_usage_ops.time.sleep', return_value=None):
            result = executor._step_verify_cache_disk_dir_size_ratio({
                'cache': 'cache1',
                'tolerance': 0.05,
                'min_total_used_mb': 1,
                'timeout': 0,
            })

        self.assertFalse(result['success'])
        self.assertIn('FAIL', result['message'])

    def test_case_cache_group_mismatch_fails_before_steps(self):
        env = EnvironmentConfig(
            remote_caches=[
                RemoteCacheConfig(remote_cache_conf={'--group_name': 'test-gn-auto'}),
            ],
        )
        executor = RecordingClientExecutor(env)
        steps = [
            {
                'step_name': 'mount_client',
                'parameter': {
                    'override_args': {'--cache_group': 'client-gn-auto'},
                },
            },
        ]

        result = executor._prepare_managed_remote_cache_for_case(steps)

        self.assertFalse(result['success'])
        self.assertIn("expected 'test-gn-auto'", result['message'])
        self.assertIn('--cache_group=client-gn-auto', result['message'])

    def test_managed_remote_cache_cleanup_includes_orphan_member_filters(self):
        env = EnvironmentConfig(
            remote_caches=[
                RemoteCacheConfig(
                    host='cache-host',
                    remote_cache_conf={
                        '--group_name': 'client-gn-auto',
                        '--id': 'member-1',
                        '--listen_ip': '10.0.0.1',
                        '--listen_port': 50020,
                    },
                ),
            ],
        )
        executor = ManagedRemoteCacheExecutor(env)

        result = executor._ensure_managed_remote_cache_ready('client-gn-auto')

        self.assertTrue(result['success'])
        self.assertEqual(executor.cleanup_params[0]['group_name'], 'client-gn-auto')
        self.assertEqual(executor.cleanup_params[1]['member_id'], 'member-1')
        self.assertEqual(executor.cleanup_params[2]['ip'], '10.0.0.1')
        self.assertEqual(str(executor.cleanup_params[2]['port']), '50020')

    def test_managed_remote_cache_reuses_existing_online_group(self):
        env = EnvironmentConfig(
            mds_addr='mds:6700',
            remote_caches=[
                RemoteCacheConfig(
                    host='cache-host',
                    remote_cache_conf={
                        '--group_name': 'client-gn-auto',
                        '--id': 'member-1',
                        '--listen_ip': '10.0.0.1',
                        '--listen_port': 50020,
                    },
                ),
            ],
        )
        members = [
            {
                'group_name': 'client-gn-auto',
                'member_id': 'member-1',
                'ip': '10.0.0.1',
                'port': 50020,
                'state': 1,
            },
        ]
        executor = ReusableManagedRemoteCacheExecutor(env, members)

        result = executor._ensure_managed_remote_cache_ready('client-gn-auto')

        self.assertTrue(result['success'])
        self.assertIn('reused', result['message'])
        self.assertTrue(executor.remote_cache_ready)
        self.assertEqual(executor.stop_count, 0)
        self.assertEqual(executor.start_count, 0)
        self.assertEqual(executor.verify_count, 0)
        self.assertEqual(executor.cleanup_params, [])

    def test_managed_remote_cache_recreates_when_existing_group_not_online(self):
        env = EnvironmentConfig(
            mds_addr='mds:6700',
            remote_caches=[
                RemoteCacheConfig(
                    host='cache-host',
                    remote_cache_conf={
                        '--group_name': 'client-gn-auto',
                        '--id': 'member-1',
                        '--listen_ip': '10.0.0.1',
                        '--listen_port': 50020,
                    },
                ),
            ],
        )
        members = [
            {
                'group_name': 'client-gn-auto',
                'member_id': 'member-1',
                'ip': '10.0.0.1',
                'port': 50020,
                'state': 3,
            },
        ]
        executor = ReusableManagedRemoteCacheExecutor(env, members)

        result = executor._ensure_managed_remote_cache_ready('client-gn-auto')

        self.assertTrue(result['success'])
        self.assertTrue(executor.remote_cache_ready)
        self.assertEqual(executor.stop_count, 1)
        self.assertEqual(executor.start_count, 1)
        self.assertEqual(executor.verify_count, 1)
        self.assertEqual(executor.cleanup_params[0]['group_name'], 'client-gn-auto')

    def test_managed_remote_cache_force_recreate_skips_existing_group_reuse(self):
        env = EnvironmentConfig(
            mds_addr='mds:6700',
            remote_caches=[
                RemoteCacheConfig(
                    host='cache-host',
                    remote_cache_conf={
                        '--group_name': 'client-gn-auto',
                        '--id': 'member-1',
                        '--listen_ip': '10.0.0.1',
                        '--listen_port': 50020,
                    },
                ),
            ],
        )
        members = [
            {
                'group_name': 'client-gn-auto',
                'member_id': 'member-1',
                'ip': '10.0.0.1',
                'port': 50020,
                'state': 1,
            },
        ]
        executor = ReusableManagedRemoteCacheExecutor(env, members)

        with patch.dict(os.environ, {'CLIENT_SHARED_CACHE_RECREATE': '1'}):
            result = executor._ensure_managed_remote_cache_ready('client-gn-auto')

        self.assertTrue(result['success'])
        self.assertTrue(executor.remote_cache_ready)
        self.assertEqual(executor.stop_count, 1)
        self.assertEqual(executor.start_count, 1)
        self.assertEqual(executor.verify_count, 1)
        self.assertFalse(any('cache member list' in cmd for _, cmd, _ in executor.commands))

    def test_before_suite_prepares_managed_remote_cache_once_for_shared_cases(self):
        env = EnvironmentConfig(
            remote_caches=[
                RemoteCacheConfig(
                    host='cache-host',
                    remote_cache_conf={
                        '--group_name': 'client-gn-auto',
                        '--id': 'member-1',
                        '--listen_ip': '10.0.0.1',
                        '--listen_port': 50020,
                    },
                ),
            ],
        )
        remote_steps = [
            {
                'step_name': 'mount_client',
                'parameter': {
                    'override_args': {'--cache_group': 'client-gn-auto'},
                },
            },
        ]
        cases = {
            '/tmp/remote_1.yaml': TestCase(case_name='remote 1', steps=remote_steps),
            '/tmp/remote_2.yaml': TestCase(case_name='remote 2', steps=remote_steps),
        }
        executor = SuiteManagedRemoteCacheExecutor(env, cases)

        result = executor.before_suite(list(cases.keys()))

        self.assertTrue(result['success'])
        self.assertTrue(executor.remote_cache_ready)
        self.assertEqual(executor.stop_count, 1)
        self.assertEqual(executor.start_count, 1)
        self.assertEqual(executor.verify_count, 1)

    def test_before_suite_skips_managed_remote_cache_for_opted_out_cases(self):
        env = EnvironmentConfig(
            remote_caches=[
                RemoteCacheConfig(
                    host='cache-host',
                    remote_cache_conf={
                        '--group_name': 'client-gn-auto',
                        '--id': 'member-1',
                        '--listen_ip': '10.0.0.1',
                        '--listen_port': 50020,
                    },
                ),
            ],
        )
        cases = {
            '/tmp/special.yaml': TestCase(
                case_name='special',
                steps=[
                    {
                        'step_name': 'mount_client',
                        'parameter': {
                            'override_args': {'--cache_group': 'isolated-group'},
                        },
                    },
                ],
                metadata={'shared_cache_group': False},
            ),
        }
        executor = SuiteManagedRemoteCacheExecutor(env, cases)

        result = executor.before_suite(list(cases.keys()))

        self.assertTrue(result['success'])
        self.assertFalse(executor.remote_cache_ready)
        self.assertEqual(executor.stop_count, 0)
        self.assertEqual(executor.start_count, 0)
        self.assertEqual(executor.verify_count, 0)

    def test_self_managed_cache_lifecycle_case_skips_shared_remote_prepare(self):
        env = EnvironmentConfig(
            remote_caches=[
                RemoteCacheConfig(
                    host='cache-host',
                    remote_cache_conf={'--group_name': 'client-gn-auto'},
                ),
            ],
        )
        executor = ManagedRemoteCacheExecutor(env)
        steps = [
            {'step_name': 'stop_cache', 'parameter': {'cache': 'cache1'}},
            {
                'step_name': 'mount_client',
                'parameter': {
                    'override_args': {'--cache_group': 'test-empty-member-auto'},
                },
            },
        ]

        result = executor._prepare_managed_remote_cache_for_case(steps)

        self.assertTrue(result['success'])
        self.assertIn('manages remote cache lifecycle', result['message'])
        self.assertFalse(executor.remote_cache_ready)
        self.assertEqual(executor.stop_count, 0)
        self.assertEqual(executor.start_count, 0)

    def test_after_suite_does_not_stop_managed_remote_cache_by_default(self):
        env = EnvironmentConfig(
            remote_caches=[
                RemoteCacheConfig(
                    host='cache-host',
                    remote_cache_conf={'--group_name': 'client-gn-auto'},
                ),
            ],
        )
        executor = ManagedRemoteCacheExecutor(env)
        executor.remote_cache_ready = True

        result = executor.after_suite(None)

        self.assertTrue(result['success'])
        self.assertTrue(executor.remote_cache_ready)
        self.assertEqual(executor.stop_count, 0)


if __name__ == '__main__':
    unittest.main()

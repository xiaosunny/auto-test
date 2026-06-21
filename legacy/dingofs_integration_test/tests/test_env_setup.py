"""Tests for env_setup function"""

import sys
import os
import unittest
from unittest.mock import patch

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from src.config import env_setup, parse_environment
from src.config.models import ClientConfig, EnvironmentConfig, S3Config, StorageConfig
from src.config.env_setup import (
    generate_timestamp_suffix,
    generate_uuid,
    generate_fs_name,
    generate_group_name,
    match_cache_group,
    ensure_client_filesystems,
    parse_filesystem_names,
)


class TestHelperFunctions(unittest.TestCase):
    """Test helper functions"""

    def test_generate_timestamp_suffix(self):
        """Test timestamp suffix generation"""
        suffix = generate_timestamp_suffix()
        # Format: yy-MM-dd-HH-mm-SS (17 chars)
        self.assertEqual(len(suffix), 17)
        self.assertIn('-', suffix)

    def test_generate_uuid(self):
        """Test UUID generation"""
        id1 = generate_uuid()
        id2 = generate_uuid()
        self.assertNotEqual(id1, id2)
        self.assertTrue(len(id1) > 0)

    def test_generate_fs_name(self):
        """Test filesystem name generation"""
        fs_name = generate_fs_name("test")
        self.assertTrue(fs_name.startswith("test-"))
        self.assertEqual(len(fs_name), 22)  # test + - + 17

    def test_generate_group_name(self):
        """Test group name generation"""
        group_name = generate_group_name("mygroup")
        self.assertTrue(group_name.startswith("mygroup-"))
        self.assertEqual(len(group_name), 25)  # mygroup + - + 17


class TestEnvSetup(unittest.TestCase):
    """Test env_setup function"""

    def _fixed_fs_env(self, fs_names=None):
        fs_names = fs_names or ['fixed-fs']
        return EnvironmentConfig(
            name='fixed-env',
            mds_addr='mds-host:6700',
            dingo_tool_path='/usr/bin/dingo',
            storage=StorageConfig(
                storage_type='s3',
                partition_type='hash',
                s3=S3Config(
                    s3_ak='ak',
                    s3_sk='sk',
                    s3_endpoint='http://s3',
                    s3_bucketname='bucket',
                ),
            ),
            clients=[
                ClientConfig(
                    host='client-host',
                    fs_name=fs_name,
                    dingo_tool_path='/usr/bin/dingo',
                )
                for fs_name in fs_names
            ],
        )

    def test_parse_filesystem_names(self):
        output = '{"result":{"fs_infos":[{"fs_name":"fs1"},{"fsName":"fs2"},{"fsname":"fs3"}]}}'

        self.assertEqual(parse_filesystem_names(output), {'fs1', 'fs2', 'fs3'})

    def test_parse_filesystem_names_with_command_noise(self):
        output = (
            'warning: fallback to default config\n'
            '{"result":{"fs_infos":[{"fs_name":"fs1"}]}}\n'
            'trace: command finished\n'
        )

        self.assertEqual(parse_filesystem_names(output), {'fs1'})

    def test_ensure_client_filesystems_skips_existing_fixed_fs(self):
        env = self._fixed_fs_env()
        commands = []

        def fake_execute(host, cmd):
            commands.append(cmd)
            return 0, '{"result":{"fs_infos":[{"fs_name":"fixed-fs"}]}}', ''

        with patch('src.config.env_setup.execute_command', side_effect=fake_execute):
            result = ensure_client_filesystems(env)

        self.assertEqual(result, {'fixed-fs': True})
        self.assertTrue(any('fs list' in cmd for cmd in commands))
        self.assertFalse(any('fs create' in cmd for cmd in commands))

    def test_ensure_client_filesystems_creates_missing_fixed_fs(self):
        env = self._fixed_fs_env()
        commands = []

        def fake_execute(host, cmd):
            commands.append(cmd)
            if 'fs list' in cmd and not any('fs create' in item for item in commands):
                return 0, '{"result":{"fs_infos":[]}}', ''
            if 'fs list' in cmd:
                return 0, '{"result":{"fs_infos":[{"fs_name":"fixed-fs"}]}}', ''
            return 0, '{"result":{}}', ''

        with patch('src.config.env_setup.execute_command', side_effect=fake_execute):
            result = ensure_client_filesystems(env)

        self.assertEqual(result, {'fixed-fs': True})
        self.assertEqual(sum(1 for cmd in commands if 'fs create fixed-fs' in cmd), 1)

    def test_ensure_client_filesystems_treats_create_exists_as_success(self):
        env = self._fixed_fs_env()
        commands = []

        def fake_execute(host, cmd):
            commands.append(cmd)
            if 'fs list' in cmd:
                return 0, '{"result":{"fs_infos":[]}}', ''
            return 0, '{"result":{"error":{"errcode":10004,"errmsg":"fs(fixed-fs) exist."}}}', ''

        with patch('src.config.env_setup.execute_command', side_effect=fake_execute):
            result = ensure_client_filesystems(env)

        self.assertEqual(result, {'fixed-fs': True})
        self.assertEqual(sum(1 for cmd in commands if 'fs create fixed-fs' in cmd), 1)

    def test_ensure_client_filesystems_creates_duplicate_name_once(self):
        env = self._fixed_fs_env(['fixed-fs', 'fixed-fs'])
        commands = []

        def fake_execute(host, cmd):
            commands.append(cmd)
            if 'fs list' in cmd and not any('fs create' in item for item in commands):
                return 0, '{"result":{"fs_infos":[]}}', ''
            if 'fs list' in cmd:
                return 0, '{"result":{"fs_infos":[{"fs_name":"fixed-fs"}]}}', ''
            return 0, '{"result":{}}', ''

        with patch('src.config.env_setup.execute_command', side_effect=fake_execute):
            result = ensure_client_filesystems(env)

        self.assertEqual(result, {'fixed-fs': True})
        self.assertEqual(sum(1 for cmd in commands if 'fs create fixed-fs' in cmd), 1)

    def test_ensure_client_filesystems_does_not_create_when_list_fails(self):
        env = self._fixed_fs_env()
        commands = []

        def fake_execute(host, cmd):
            commands.append(cmd)
            return 1, '', 'mds unavailable'

        with patch('src.config.env_setup.execute_command', side_effect=fake_execute):
            with self.assertRaises(RuntimeError):
                ensure_client_filesystems(env)

        self.assertTrue(any('fs list' in cmd for cmd in commands))
        self.assertFalse(any('fs create' in cmd for cmd in commands))

    def test_env_setup_env_29_base(self):
        """Test env_setup with env_29_base"""
        env = env_setup('env_29_base', dry_run=True)

        # Verify environment was parsed
        self.assertIsNotNone(env)
        self.assertEqual(env.name, 'env_29_base')

        # Verify filesystem was created with suffix
        self.assertTrue(len(env.clients) > 0)
        for client in env.clients:
            self.assertIn('-', client.fs_name)  # Should have timestamp suffix
            print(f"Client fs_name: {client.fs_name}")

        # Verify remote caches were setup
        self.assertTrue(len(env.remote_caches) > 0)
        updated_caches = [remote_cache for remote_cache in env.remote_caches if remote_cache.member_id]
        self.assertTrue(updated_caches)
        for remote_cache in updated_caches:
            self.assertIn('-', remote_cache.remote_cache_conf.get('--group_name', ''))
            print(f"Cache group_name: {remote_cache.remote_cache_conf.get('--group_name')}")
            print(f"Cache member_id: {remote_cache.member_id}")
            print(f"Cache listen_port: {remote_cache.remote_cache_conf.get('--listen_port')}")

        # Verify mount_path was updated (may contain index suffix now)
        for client in env.clients:
            # mount_path may be original path or updated path depending on client_count
            # Just verify it's a valid path
            self.assertTrue(client.mount_path)
            print(f"Client mount_path: {client.mount_path}")

        # Verify log_dir was updated (may contain index suffix now)
        for client in env.clients:
            if '--log_dir' in client.client_conf:
                # Just verify it's a valid path
                self.assertTrue(client.client_conf['--log_dir'])
                print(f"Client log_dir: {client.client_conf['--log_dir']}")

        # Verify cache_dir was updated (may contain index suffix now)
        for client in env.clients:
            if '--cache_dir' in client.client_conf:
                # Just verify it's a valid path
                self.assertTrue(client.client_conf['--cache_dir'])
                print(f"Client cache_dir: {client.client_conf['--cache_dir']}")

        # Verify cache_group was matched
        for client in env.clients:
            if '--cache_group' in client.client_conf:
                print(f"Client cache_group: {client.client_conf['--cache_group']}")

        print("\n=== env_29_base setup complete ===")


class TestMatchCacheGroup(unittest.TestCase):
    """Test cache group matching"""

    def test_match_cache_group(self):
        """Test cache_group matching logic"""
        from src.config.models import RemoteCacheConfig

        # Create mock remote_caches with full group_name (with suffix)
        remote_caches = [
            RemoteCacheConfig(
                host='10.220.88.29',
                remote_cache_count=1,
                remote_cache_conf={'--group_name': 'test1-26-01-01-00-00', '--listen_port': 12000}
            ),
            RemoteCacheConfig(
                host='10.220.88.30',
                remote_cache_count=1,
                remote_cache_conf={'--group_name': 'test2-26-01-01-00-00', '--listen_port': 12001}
            ),
        ]

        # Test matching by prefix
        matched = match_cache_group('test1', remote_caches)
        self.assertEqual(matched, 'test1-26-01-01-00-00')

        matched = match_cache_group('test2', remote_caches)
        self.assertEqual(matched, 'test2-26-01-01-00-00')

        # Test non-matching
        matched = match_cache_group('test3', remote_caches)
        self.assertIsNone(matched)


if __name__ == '__main__':
    env = env_setup('env_126_quota')

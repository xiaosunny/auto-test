"""Tests for environment configuration parser"""

import sys
import os
import unittest

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from src.config import parse_environment, load_storage_config, merge_configs
from src.config.models import StorageConfig, ClientConfig, RemoteCacheConfig


class TestMergeConfigs(unittest.TestCase):
    """Test configuration merging"""

    def test_merge_base_none(self):
        """Test when base is None"""
        base = {'a': 1, 'b': 2}
        override = {'b': 3, 'c': 4}
        result = merge_configs(base, override)
        self.assertEqual(result, {'a': 1, 'b': 3, 'c': 4})

    def test_merge_nested_dict(self):
        """Test deep merge for nested dicts"""
        base = {
            'storage': {'storage_type': 's3', 'storage_env': 'sd_hunshan'},
            'client': {'fs_name': 'test'}
        }
        override = {
            'storage': {'storage_type': 'rados'},
            'client': {'mount_path': '/mnt/test'}
        }
        result = merge_configs(base, override)
        self.assertEqual(result['storage']['storage_type'], 'rados')
        self.assertEqual(result['storage']['storage_env'], 'sd_hunshan')
        self.assertEqual(result['client']['fs_name'], 'test')
        self.assertEqual(result['client']['mount_path'], '/mnt/test')

    def test_merge_list_override(self):
        """Test that lists are replaced not merged"""
        base = {'clients': [{'host': '1.1.1.1'}]}
        override = {'clients': [{'host': '2.2.2.2'}]}
        result = merge_configs(base, override)
        self.assertEqual(len(result['clients']), 1)
        self.assertEqual(result['clients'][0]['host'], '2.2.2.2')


class TestLoadStorageConfig(unittest.TestCase):
    """Test storage configuration loading"""

    def test_load_sd_hunshan(self):
        """Test loading sd_hunshan storage config"""
        storage = load_storage_config('sd_hunshan')
        self.assertIsNotNone(storage)
        self.assertIsNotNone(storage.s3)
        self.assertEqual(storage.s3.s3_bucketname, 'dingofs')
        self.assertIn('s3.dingofs.alayanew.com', storage.s3.s3_endpoint)

    def test_load_jgy_new(self):
        """Test loading jgy_new storage config"""
        storage = load_storage_config('jgy_new')
        self.assertIsNotNone(storage)
        self.assertIsNotNone(storage.s3)
        self.assertEqual(storage.s3.s3_bucketname, 'dingofs')

    def test_load_empty_env(self):
        """Test loading with empty storage_env"""
        storage = load_storage_config('')
        self.assertIsNone(storage)

    def test_load_invalid_env(self):
        """Test loading with invalid storage_env"""
        storage = load_storage_config('nonexistent_env')
        self.assertIsNone(storage)


class TestParseEnvironment(unittest.TestCase):
    """Test environment parsing"""

    def test_parse_env_29(self):
        """Test parsing env_29_base from the split env directory."""
        env = parse_environment('env_29_base')
        self.assertIsNotNone(env)
        self.assertEqual(env.name, 'env_29_base')
        self.assertIsNone(env.base)
        self.assertIn('10.220.88.29', env.mds_addr)

        # Check storage
        self.assertIsNotNone(env.storage)
        self.assertEqual(env.storage.storage_type, 's3')
        self.assertEqual(env.storage.storage_env, 'sd_hunshan')
        self.assertEqual(env.storage.partition_type, 'hash')
        self.assertIsNotNone(env.storage.s3)

        # Check clients
        self.assertEqual(len(env.clients), 1)
        client = env.clients[0]
        self.assertEqual(client.host, '10.220.88.29')
        self.assertEqual(client.fs_name, 'perf-test')
        self.assertEqual(client.client_count, 1)

        # Check remote caches
        self.assertEqual(len(env.remote_caches), 6)
        cache = env.remote_caches[0]
        self.assertEqual(cache.host, '10.220.88.29')
        self.assertEqual(cache.remote_cache_count, 2)

    def test_parse_env_126(self):
        """Test parsing env_126_base from the split env directory."""
        env = parse_environment('env_126_base')
        self.assertIsNotNone(env)
        self.assertEqual(env.name, 'env_126_base')
        self.assertIsNone(env.base)

        # Check storage
        self.assertIsNotNone(env.storage)
        self.assertEqual(env.storage.storage_type, 's3')
        self.assertEqual(env.storage.storage_env, 'minio')

    def test_parse_env_with_base(self):
        """Test parsing environment with base inheritance"""
        # env_128_s3 has base: env_128_base
        env = parse_environment('env_128_s3')
        self.assertIsNotNone(env)
        self.assertEqual(env.name, 'env_128_s3')
        self.assertEqual(env.base, 'env_128_base')

        # Should inherit dingo_tool_path from env_128_base
        self.assertEqual(env.dingo_tool_path, '/home/dingofs/pkg/dingofs/dingo')

        # Should override storage type to s3
        self.assertEqual(env.storage.storage_type, 's3')
        self.assertEqual(env.storage.storage_env, 'jgy_new')

    def test_parse_env_rados(self):
        """Test parsing environment with rados storage"""
        env = parse_environment('env_126_rados')
        self.assertIsNotNone(env)
        self.assertEqual(env.storage.storage_type, 'rados')
        self.assertEqual(env.base, 'env_126_base')
        self.assertEqual(len(env.clients), 2)

    def test_parse_multi_host(self):
        """Test parsing multi-host configuration"""
        env = parse_environment('env_126_mds_129_local_cache_multi_client')
        self.assertIsNotNone(env)
        self.assertEqual(env.name, 'env_126_mds_129_local_cache_multi_client')
        self.assertEqual(env.base, 'env_126_base')

        # Should have 3 clients
        self.assertEqual(len(env.clients), 3)
        hosts = [c.host for c in env.clients]
        self.assertIn('172.30.14.126', hosts)
        self.assertIn('172.30.14.128', hosts)
        self.assertIn('172.30.14.129', hosts)

        # Should expand 3 remote cache instances per host
        self.assertEqual(len(env.remote_caches), 9)

    def test_parse_nonexistent_env(self):
        """Test parsing non-existent environment"""
        env = parse_environment('nonexistent_env')
        self.assertIsNone(env)

    def test_parse_env_40_dingofs_tikv(self):
        """Test parsing env_40_dingofs-tikv"""
        env = parse_environment('env_40_dingofs-tikv')
        self.assertIsNotNone(env)
        self.assertEqual(env.name, 'env_40_dingofs-tikv')
        self.assertIsNone(env.base)
        self.assertEqual(
            env.mds_addr,
            '10.220.32.40:26100,10.220.32.41:26100,10.220.32.42:26100',
        )
        self.assertEqual(env.ssh_user, 'dingofs')
        self.assertEqual(len(env.clients), 3)
        self.assertEqual(len(env.remote_caches), 3)

        self.assertEqual(env.clients[0].host, '10.220.32.40')
        self.assertEqual(env.clients[0].fs_name, 'dingofs-main-auto')
        self.assertEqual(env.clients[0].client_conf_path, '/home/dingofs/pkg/v52/client-tikv/client.conf')
        self.assertEqual(env.clients[0].client_conf['--vfs_data_writeback_suffix'], '.txt:.yaml')
        self.assertEqual(
            env.smooth_upgrade_target_client_binary,
            '/home/dingofs/.dingo/components/dingo-client/v1/dingo-client',
        )
        self.assertEqual(
            env.clients[0].smooth_upgrade_target_client_binary,
            '/home/dingofs/.dingo/components/dingo-client/v1/dingo-client',
        )

        self.assertEqual(env.remote_caches[0].host, '10.220.32.40')
        self.assertEqual(env.remote_caches[0].remote_cache_conf['--listen_port'], 50021)
        self.assertEqual(env.remote_caches[0].remote_cache_conf['--group_name'], 'client-gn-auto-tikv')
        self.assertEqual(
            env.remote_caches[0].remote_cache_conf_path,
            '/home/dingofs/pkg/v52/cache-tikv/dingo-cache.conf',
        )
        self.assertEqual(
            env.remote_caches[0].remote_cache_conf['--mds_addrs'],
            '10.220.32.40:26100,10.220.32.41:26100,10.220.32.42:26100',
        )

    def test_env_40_dingofs_remote_cache_conf_is_consistent(self):
        """env_40_dingofs must not depend on stale per-node remote cache conf files."""
        env = parse_environment('env_40_dingofs')
        self.assertIsNotNone(env)
        self.assertEqual(len(env.remote_caches), 3)

        expected_mds = '10.220.32.40:26900,10.220.32.41:26900,10.220.32.42:26900'
        groups = {
            cache.remote_cache_conf.get('--group_name')
            for cache in env.remote_caches
        }
        mds_addrs = {
            cache.remote_cache_conf.get('--mds_addrs')
            for cache in env.remote_caches
        }
        self.assertEqual(groups, {'client-gn-auto'})
        self.assertEqual(mds_addrs, {expected_mds})
        for cache in env.remote_caches:
            self.assertEqual(cache.remote_cache_conf.get('--listen_ip'), cache.host)
            self.assertIn('--id', cache.remote_cache_conf)
            self.assertIn('--cache_dir', cache.remote_cache_conf)
            self.assertIn('--log_dir', cache.remote_cache_conf)


class TestClientConfig(unittest.TestCase):
    """Test ClientConfig model"""

    def test_get_client_by_host(self):
        """Test getting client by host"""
        env = parse_environment('env_29_base')
        self.assertIsNotNone(env)

        client = env.get_client_by_host('10.220.88.29')
        self.assertIsNotNone(client)
        self.assertEqual(client.fs_name, 'perf-test')

        # Non-existent host
        client = env.get_client_by_host('192.168.1.1')
        self.assertIsNone(client)


class TestRemoteCacheConfig(unittest.TestCase):
    """Test RemoteCacheConfig model"""

    def test_get_remote_cache_by_host(self):
        """Test getting remote cache by host"""
        env = parse_environment('env_29_base')
        self.assertIsNotNone(env)

        cache = env.get_remote_cache_by_host('10.220.88.29')
        self.assertIsNotNone(cache)
        self.assertEqual(cache.remote_cache_count, 2)

        # Non-existent host
        cache = env.get_remote_cache_by_host('192.168.1.1')
        self.assertIsNone(cache)


if __name__ == '__main__':
    # unittest.main()
    print(123)

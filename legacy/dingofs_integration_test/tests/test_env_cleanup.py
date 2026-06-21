"""Tests for env_cleanup function"""

import sys
import os
import unittest

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from src.config.env_cleanup import (
    env_cleanup,
    build_umount_fs_command,
    build_delete_fs_command,
    build_get_cachemember_command,
    build_stop_cachemember_command,
    build_delete_cachemember_command,
    get_mount_points,
    unmount_clients,
    cleanup_cache_members,
    delete_filesystems,
)


class TestBuildCommands(unittest.TestCase):
    """Test command building functions"""

    def test_build_umount_fs_command(self):
        """Test umount command building"""
        cmd = build_umount_fs_command("/mnt/test", "/usr/bin/dingo")
        self.assertIn("fs umount", cmd)
        self.assertIn("/mnt/test", cmd)
        self.assertIn("/usr/bin/dingo", cmd)

    def test_build_delete_fs_command(self):
        """Test delete filesystem command building"""
        cmd = build_delete_fs_command("test-fs", "10.0.0.1:6700", "/usr/bin/dingo")
        self.assertIn("fs delete", cmd)
        self.assertIn("test-fs", cmd)
        self.assertIn("10.0.0.1:6700", cmd)

    def test_build_get_cachemember_command(self):
        """Test get cache member command building"""
        cmd = build_get_cachemember_command("10.0.0.1:6700", "/usr/bin/dingo")
        self.assertIn("cache member list", cmd)
        self.assertIn("10.0.0.1:6700", cmd)

    def test_build_stop_cachemember_command(self):
        """Test stop cache member command building"""
        cmd = build_stop_cachemember_command("member-123", force=True)
        self.assertIn("member-123", cmd)
        self.assertIn("-9", cmd)

    def test_build_delete_cachemember_command(self):
        """Test delete cache member command building"""
        cmd = build_delete_cachemember_command("member-123", "10.0.0.1:6700", "/usr/bin/dingo")
        self.assertIn("cache member delete", cmd)
        self.assertIn("member-123", cmd)


class TestEnvCleanup(unittest.TestCase):
    """Test env_cleanup function"""

    def test_env_cleanup_dry_run(self):
        """Test env_cleanup with dry_run=True"""
        # This will only parse the environment and log commands
        env = env_cleanup('env_29_base', dry_run=True)

        # Verify environment was parsed
        self.assertIsNotNone(env)
        self.assertEqual(env.name, 'env_29_base')

        # Verify clients were parsed
        self.assertTrue(len(env.clients) > 0)

        # Verify remote_caches were parsed
        self.assertTrue(len(env.remote_caches) > 0)


class TestGetMountPoints(unittest.TestCase):
    """Test get_mount_points function"""

    def test_get_mount_points_empty(self):
        """Test get_mount_points with non-existent path"""
        # This will return empty list since we can't actually SSH
        mount_points = get_mount_points('localhost', '/nonexistent/path')
        self.assertEqual(mount_points, [])


if __name__ == '__main__':
    # unittest.main()
    env = env_cleanup('env_126_quota')

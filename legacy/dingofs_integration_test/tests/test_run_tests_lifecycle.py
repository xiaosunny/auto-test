"""Tests for run_tests module lifecycle wiring."""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from run_tests import configure_suite_lifecycle
from src.config.models import EnvironmentConfig


class TestRunTestsLifecycle(unittest.TestCase):
    def _env(self):
        return EnvironmentConfig(
            name='env-test',
            mds_addr='mds-host:6700,mds-host:6701',
            dingo_tool_path='/usr/bin/dingo',
        )

    def test_client_and_fault_setup_ensure_fixed_filesystems(self):
        for module in ('client', 'fault'):
            with self.subTest(module=module):
                env = self._env()
                suite = SimpleNamespace()
                executor = SimpleNamespace()
                configure_suite_lifecycle(suite, executor, env, module)

                with patch('run_tests.ensure_client_filesystems') as ensure:
                    result = suite.setup()

                ensure.assert_called_once_with(env)
                self.assertIs(result, env)
                self.assertIs(suite.env, env)
                self.assertIs(executor.env, env)
                self.assertEqual(executor.mds_addr, env.mds_addr)
                self.assertEqual(executor.mds_host, 'mds-host')
                self.assertEqual(executor.dingo_tool_path, '/usr/bin/dingo')

    def test_cache_node_setup_does_not_ensure_filesystems(self):
        env = self._env()
        suite = SimpleNamespace()
        executor = SimpleNamespace()
        configure_suite_lifecycle(suite, executor, env, 'cache_node')

        with patch('run_tests.ensure_client_filesystems') as ensure:
            result = suite.setup()

        ensure.assert_not_called()
        self.assertIs(result, env)
        self.assertIsNone(suite.cleanup())

    def test_skip_setup_does_not_ensure_filesystems_for_client(self):
        env = self._env()
        suite = SimpleNamespace()
        executor = SimpleNamespace()
        configure_suite_lifecycle(suite, executor, env, 'client', skip_setup=True)

        with patch('run_tests.ensure_client_filesystems') as ensure:
            result = suite.setup()

        ensure.assert_not_called()
        self.assertIs(result, env)


if __name__ == '__main__':
    unittest.main()

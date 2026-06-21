import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from src.config.models import EnvironmentConfig
from src.test_runner.models import TestResult
from src.test_runner.test_suite import TestSuite


class HookExecutor:
    def __init__(self, before_result=None, after_result=None):
        self.env = EnvironmentConfig()
        self.before_result = before_result or {'success': True, 'message': 'ready'}
        self.after_result = after_result or {'success': True, 'message': 'done'}
        self.cleanup_on_failure = False
        self.before_paths = None
        self.after_called = False
        self.ran_cases = []

    def get_testcase_dir(self):
        return 'testcases/client_test_cases'

    def before_suite(self, case_paths):
        self.before_paths = list(case_paths)
        return self.before_result

    def after_suite(self, result):
        self.after_called = True
        return self.after_result

    def run_test_case(self, case_path):
        self.ran_cases.append(case_path)
        return TestResult(case_name=os.path.basename(case_path), case_path=case_path, success=True)


class TestSuiteHooks(unittest.TestCase):
    def test_run_all_calls_before_and_after_suite_hooks(self):
        executor = HookExecutor()
        suite = TestSuite('env-test', executor)
        suite.setup = lambda: executor.env
        cleanup_called = []
        suite.cleanup = lambda: cleanup_called.append(True)

        case_paths = ['/tmp/a.yaml', '/tmp/b.yaml']
        with patch('src.test_runner.test_suite.CaseDiscovery.discover_cases', return_value=case_paths):
            result = suite.run_all()

        self.assertEqual(executor.before_paths, case_paths)
        self.assertEqual(executor.ran_cases, case_paths)
        self.assertTrue(executor.after_called)
        self.assertEqual(result.failed, 0)
        self.assertEqual(cleanup_called, [True])

    def test_run_all_passes_run_level_to_case_discovery(self):
        executor = HookExecutor()
        suite = TestSuite('env-test', executor)
        suite.setup = lambda: executor.env
        suite.cleanup = lambda: None

        with patch('src.test_runner.test_suite.CaseDiscovery.discover_cases', return_value=[]) as discover:
            result = suite.run_all(run_level='regression')

        discover.assert_called_once_with(
            'testcases/client_test_cases',
            None,
            run_level='regression',
        )
        self.assertEqual(result.total_cases, 0)

    def test_run_all_passes_comma_separated_run_levels_to_case_discovery(self):
        executor = HookExecutor()
        suite = TestSuite('env-test', executor)
        suite.setup = lambda: executor.env
        suite.cleanup = lambda: None

        with patch('src.test_runner.test_suite.CaseDiscovery.discover_cases', return_value=[]) as discover:
            result = suite.run_all(run_level='regression,nightly')

        discover.assert_called_once_with(
            'testcases/client_test_cases',
            None,
            run_level='regression,nightly',
        )
        self.assertEqual(result.total_cases, 0)

    def test_before_suite_failure_stops_case_execution(self):
        executor = HookExecutor({'success': False, 'message': 'remote cache mismatch'})
        suite = TestSuite('env-test', executor)
        suite.setup = lambda: executor.env
        cleanup_called = []
        suite.cleanup = lambda: cleanup_called.append(True)

        with patch('src.test_runner.test_suite.CaseDiscovery.discover_cases', return_value=['/tmp/a.yaml']):
            result = suite.run_all()

        self.assertEqual(executor.ran_cases, [])
        self.assertTrue(executor.after_called)
        self.assertEqual(result.failed, 1)
        self.assertIn('remote cache mismatch', result.results[0].error_message)
        self.assertEqual(cleanup_called, [])

    def test_cleanup_on_failure_runs_suite_cleanup(self):
        executor = HookExecutor({'success': False, 'message': 'remote cache mismatch'})
        executor.cleanup_on_failure = True
        suite = TestSuite('env-test', executor)
        suite.setup = lambda: executor.env
        cleanup_called = []
        suite.cleanup = lambda: cleanup_called.append(True)

        with patch('src.test_runner.test_suite.CaseDiscovery.discover_cases', return_value=['/tmp/a.yaml']):
            result = suite.run_all()

        self.assertEqual(result.failed, 1)
        self.assertEqual(cleanup_called, [True])

    def test_after_suite_failure_marks_suite_failed(self):
        executor = HookExecutor(after_result={
            'success': False,
            'message': 'remote cache unhealthy',
            'command': 'dingo cache member list',
            'output': '{"result": {"members": []}}',
        })
        suite = TestSuite('env-test', executor)
        suite.setup = lambda: executor.env
        cleanup_called = []
        suite.cleanup = lambda: cleanup_called.append(True)

        with patch('src.test_runner.test_suite.CaseDiscovery.discover_cases', return_value=[]):
            result = suite.run_all()

        self.assertTrue(executor.after_called)
        self.assertEqual(result.failed, 1)
        self.assertEqual(result.results[-1].case_name, 'after_suite')
        self.assertIn('remote cache unhealthy', result.results[-1].error_message)
        self.assertEqual(result.results[-1].step_results[0].command, 'dingo cache member list')
        self.assertIn('members', result.results[-1].step_results[0].output)
        self.assertEqual(cleanup_called, [])

    def test_setup_exception_marks_suite_failed(self):
        executor = HookExecutor()
        suite = TestSuite('env-test', executor)
        suite.setup = lambda: (_ for _ in ()).throw(RuntimeError('setup failed'))
        cleanup_called = []
        suite.cleanup = lambda: cleanup_called.append(True)

        result = suite.run_all()

        self.assertEqual(result.failed, 1)
        self.assertEqual(result.results[0].case_name, 'test_suite')
        self.assertIn('setup failed', result.results[0].error_message)
        self.assertEqual(cleanup_called, [])


if __name__ == '__main__':
    unittest.main()

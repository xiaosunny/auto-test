import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from src.cache_node_test.executor import CacheNodeTestExecutor
from src.cache_node_test.validation import CacheNodeCaseValidator
from src.config.models import EnvironmentConfig
from src.test_runner.case_discovery import CaseDiscovery
from src.test_runner.models import TestCase as RunnerTestCase


class TestCacheNodeValidation(unittest.TestCase):
    def test_validate_actual_cache_node_cases(self):
        executor = CacheNodeTestExecutor(EnvironmentConfig())
        case_paths = CaseDiscovery.discover_cases(executor.get_testcase_dir())

        summary = executor.validate_cases(case_paths, strict_verify=True)

        messages = [issue.format() for issue in summary.issues]
        self.assertEqual(summary.total_cases, 22)
        self.assertEqual(messages, [])
        self.assertTrue(summary.success)

    def test_run_level_filter_is_exact_by_default(self):
        testcase_dir = "testcases/cache_node_test_cases"

        smoke = CaseDiscovery.discover_cases(testcase_dir, run_level="smoke")
        regression = CaseDiscovery.discover_cases(testcase_dir, run_level="regression")
        nightly = CaseDiscovery.discover_cases(testcase_dir, run_level="nightly")

        self.assertEqual(len(smoke), 2)
        self.assertEqual(len(regression), 18)
        self.assertEqual(len(nightly), 2)
        self.assertTrue(set(smoke).isdisjoint(set(regression)))
        self.assertTrue(set(regression).isdisjoint(set(nightly)))

    def test_run_level_filter_accepts_comma_separated_levels(self):
        testcase_dir = "testcases/cache_node_test_cases"

        regression_nightly = CaseDiscovery.discover_cases(
            testcase_dir,
            run_level="regression,nightly",
        )

        self.assertEqual(len(regression_nightly), 20)
        self.assertEqual(
            {
                CaseDiscovery._load_case_run_level(path)
                for path in regression_nightly
            },
            {"regression", "nightly"},
        )

    def test_run_level_filter_accepts_iterable_levels(self):
        testcase_dir = "testcases/cache_node_test_cases"

        smoke_regression = CaseDiscovery.discover_cases(
            testcase_dir,
            run_level=["smoke", "regression"],
        )

        self.assertEqual(len(smoke_regression), 20)
        self.assertEqual(
            {
                CaseDiscovery._load_case_run_level(path)
                for path in smoke_regression
            },
            {"smoke", "regression"},
        )

    def test_missing_required_metadata_is_an_error(self):
        executor = CacheNodeTestExecutor(EnvironmentConfig())
        test_case = RunnerTestCase(
            case_name="cache_start_with_conf",
            steps=[{"step_name": "start_cache", "parameter": {"mode": "conf"}}],
        )

        validator = CacheNodeCaseValidator(
            handlers=executor.get_step_handlers(),
            strict_verify=True,
        )
        summary = validator.validate_cases([
            ("missing-metadata.yaml", test_case, None),
        ])

        self.assertFalse(summary.success)
        self.assertIn("case_id is required", [issue.message for issue in summary.errors])
        self.assertIn("run_level is required", [issue.message for issue in summary.errors])


if __name__ == "__main__":
    unittest.main()

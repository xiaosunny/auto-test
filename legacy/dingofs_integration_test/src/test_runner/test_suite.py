"""测试套件管理"""

import os
from datetime import datetime
from typing import Optional

from src.config import env_setup, env_cleanup, parse_environment
from src.config.models import EnvironmentConfig
from src.config.logger import get_logger
from src.test_runner.base_executor import BaseExecutor
from src.test_runner.models import StepResult, TestResult, SuiteResult
from src.test_runner.case_discovery import CaseDiscovery
from src.test_runner import command_executor

logger = get_logger("test_suite")


class TestSuite:
    """测试套件管理"""

    def __init__(self, env_name: str, executor: BaseExecutor, report_dir: str = 'allure-results'):
        self.env_name = env_name
        self.executor = executor
        self.env: Optional[EnvironmentConfig] = None
        self.report_dir = report_dir
    
    def setup(self) -> EnvironmentConfig:
        """部署环境（整个套件只执行一次）"""
        logger.info("=" * 60)
        logger.info("Setting up test environment...")
        logger.info(f"Environment: {self.env_name}")
        logger.info("=" * 60)
        
        self.env = env_setup(self.env_name)
        
        logger.info(f"Environment setup complete")
        logger.info(f"  - MDS: {self.env.mds_addr}")
        logger.info(f"  - Clients: {len(self.env.clients)}")
        for i, client in enumerate(self.env.clients):
            logger.info(f"    [{i}] {client.host} - fs_name: {client.fs_name}")
        
        self.executor.env = self.env
        self.executor.mds_addr = self.env.mds_addr
        self.executor.mds_host = self.env.mds_addr.split(',')[0].split(':')[0] if self.env.mds_addr else ""
        self.executor.dingo_tool_path = self.env.dingo_tool_path or "/usr/local/bin/dingo"
        if hasattr(self.executor, 'run_as_user'):
            self.executor.run_as_user = self.env.run_as_user or ""
        
        return self.env
    
    def cleanup(self):
        """清理环境（整个套件只执行一次）"""
        logger.info("=" * 60)
        logger.info("Cleaning up test environment...")
        logger.info("=" * 60)
        
        try:
            env_cleanup(self.env_name)
            logger.info("Environment cleanup complete")
        except Exception as e:
            logger.error(f"Environment cleanup failed: {e}")
    
    def run_all(
        self,
        case_filter: str = None,
        dry_run: bool = False,
        run_level: str = None,
    ) -> SuiteResult:
        """运行所有测试用例"""
        command_executor.set_dry_run(dry_run)
        
        suite_result = SuiteResult(
            env_name=self.env_name,
            start_time=datetime.now()
        )
        
        try:
            if not dry_run:
                self.setup()
            else:
                self.env = parse_environment(self.env_name)
                self.executor.env = self.env
            
            testcase_dir = self.executor.get_testcase_dir()
            case_paths = CaseDiscovery.discover_cases(
                testcase_dir,
                case_filter,
                run_level=run_level,
            )
            
            suite_result.total_cases = len(case_paths)
            logger.info(f"Found {len(case_paths)} test cases to run")

            if not dry_run:
                before_suite = getattr(self.executor, 'before_suite', None)
                if callable(before_suite):
                    try:
                        hook_result = before_suite(case_paths)
                    except Exception as e:
                        hook_result = {'success': False, 'message': str(e)}
                    if isinstance(hook_result, dict) and not hook_result.get('success', True):
                        message = hook_result.get('message', 'before_suite hook failed')
                        logger.error(f"before_suite failed: {message}")
                        suite_result.failed += 1
                        suite_result.results.append(TestResult(
                            case_name='before_suite',
                            success=False,
                            error_message=message,
                            start_time=datetime.now(),
                            end_time=datetime.now(),
                            duration=0.0,
                        ))
                        case_paths = []
            
            for idx, case_path in enumerate(case_paths, 1):
                logger.info("\n" + "=" * 80)
                logger.info(f">>> START TEST CASE [{idx}/{len(case_paths)}]: {os.path.basename(case_path)}")
                logger.info("=" * 80)

                result = self.run_single(case_path)
                suite_result.results.append(result)

                if result.success:
                    suite_result.passed += 1
                else:
                    suite_result.failed += 1

        except Exception as e:
            logger.error(f"Test suite failed: {e}")
            import traceback
            traceback.print_exc()
            suite_result.failed += 1
            suite_result.results.append(TestResult(
                case_name='test_suite',
                success=False,
                error_message=str(e),
                start_time=datetime.now(),
                end_time=datetime.now(),
                duration=0.0,
            ))
        
        finally:
            if not dry_run:
                after_suite = getattr(self.executor, 'after_suite', None)
                if callable(after_suite):
                    try:
                        hook_result = after_suite(suite_result)
                    except Exception as e:
                        logger.error(f"after_suite failed: {e}")
                        hook_result = {'success': False, 'message': str(e)}
                    if isinstance(hook_result, dict) and not hook_result.get('success', True):
                        message = hook_result.get('message', 'after_suite hook failed')
                        logger.error(f"after_suite failed: {message}")
                        suite_result.failed += 1
                        hook_test_result = TestResult(
                            case_name='after_suite',
                            success=False,
                            error_message=message,
                            start_time=datetime.now(),
                            end_time=datetime.now(),
                            duration=0.0,
                        )
                        hook_test_result.step_results.append(StepResult(
                            step_index=1,
                            step_name='after_suite',
                            desc='suite cleanup and health check',
                            success=False,
                            message=message,
                            command=hook_result.get('command', ''),
                            output=hook_result.get('output', ''),
                            duration=0.0,
                        ))
                        suite_result.results.append(hook_test_result)

            # 默认保留失败现场；显式 cleanup_on_failure 时仍执行 suite cleanup。
            cleanup_on_failure = getattr(self.executor, 'cleanup_on_failure', False)
            if not dry_run and (suite_result.failed == 0 or cleanup_on_failure):
                self.cleanup()
            elif suite_result.failed > 0:
                logger.warning(f"Skipping cleanup due to {suite_result.failed} failed test case(s)")
        
        suite_result.end_time = datetime.now()
        suite_result.duration = (suite_result.end_time - suite_result.start_time).total_seconds()
        
        self._print_summary(suite_result)
        
        return suite_result
    
    def run_single(self, case_path: str, skip_clear_fs: bool = False) -> TestResult:
        """运行单个测试用例"""
        result = self.executor.run_test_case(case_path)
        return result
    
    def _print_summary(self, result: SuiteResult):
        """打印测试汇总"""
        logger.info("\n" + "=" * 60)
        logger.info("TEST SUITE SUMMARY")
        logger.info("=" * 60)
        logger.info(f"Environment: {result.env_name}")
        logger.info(f"Total Cases: {result.total_cases}")
        logger.info(f"Passed: {result.passed}")
        logger.info(f"Failed: {result.failed}")
        logger.info(f"Skipped: {result.skipped}")
        logger.info(f"Duration: {result.duration:.2f}s")
        logger.info("=" * 60)
        
        if result.failed > 0:
            logger.error("FAILED TEST CASES:")
            for r in result.results:
                if not r.success:
                    logger.error(f"  - {r.case_name}: {r.error_message}")

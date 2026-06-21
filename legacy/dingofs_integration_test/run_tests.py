#!/usr/bin/env python3
"""
DingoFS Automation Framework - 统一测试入口

Usage:
    python run_tests.py quota                          # 运行所有quota用例
    python run_tests.py quota --case verify_sub_folder # 运行指定目录
    python run_tests.py quota --case xxx.yaml          # 运行单个文件
    python run_tests.py client                         # 运行client用例
    python run_tests.py fault --case cache_cluster     # 运行原生异常场景用例
    python run_tests.py --env env_126_quota            # 指定环境
    python run_tests.py client --check                 # 本地强校验用例结构，不执行远程命令
    python run_tests.py quota --simulate-commands      # 模拟命令执行，不操作远端环境
    python run_tests.py --report-dir ./allure-results  # 指定报告目录
"""

import sys
import os
import argparse
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.config import parse_environment
from src.config.env_setup import ensure_client_filesystems
from src.test_runner import TestSuite
from src.test_runner.case_discovery import CaseDiscovery
from src.test_runner.json_reporter import (
    write_suite_json_report,
    write_validation_json_report,
)
from src.quota_test.executor import QuotaTestExecutor
from src.client_test.executor import ClientTestExecutor
from src.cache_node_test.executor import CacheNodeTestExecutor
from src.fault_test.executor import FaultTestExecutor


MODULE_EXECUTORS = {
    'quota': QuotaTestExecutor,
    'client': ClientTestExecutor,
    'cache_node': CacheNodeTestExecutor,
    'fault': FaultTestExecutor,
}

# 这些模块在测试步骤内部管理 mount/umount，不需要标准环境 setup/cleanup
MODULES_WITHOUT_ENV_SETUP = {'client', 'cache_node', 'fault'}
MODULES_WITH_FIXED_FILESYSTEM_SETUP = {'client', 'fault'}
ALLOWED_RUN_LEVELS = ('smoke', 'regression', 'nightly')


def _parse_run_level_arg(value):
    if not value:
        return None

    levels = []
    invalid = []
    seen = set()
    for raw_level in value.split(','):
        level = raw_level.strip()
        if not level:
            continue
        if level not in ALLOWED_RUN_LEVELS:
            invalid.append(level)
            continue
        if level not in seen:
            seen.add(level)
            levels.append(level)

    if invalid:
        allowed = ', '.join(ALLOWED_RUN_LEVELS)
        raise ValueError(f"invalid --run-level value: {', '.join(invalid)}; allowed: {allowed}")
    if not levels:
        raise ValueError("invalid --run-level value: empty run level")
    return ','.join(levels)


def _bind_runtime_env(suite, executor, env):
    """Keep TestSuite and executor in sync after a custom lightweight setup."""
    suite.env = env
    executor.env = env
    executor.mds_addr = env.mds_addr
    executor.mds_host = env.mds_addr.split(',')[0].split(':')[0] if env.mds_addr else ""
    executor.dingo_tool_path = env.dingo_tool_path or "/usr/local/bin/dingo"
    if hasattr(executor, 'run_as_user'):
        executor.run_as_user = env.run_as_user or ""


def _setup_fixed_client_filesystems(suite, executor, env):
    """Ensure fixed filesystems for client/fault without running full env_setup."""
    ensure_client_filesystems(env)
    _bind_runtime_env(suite, executor, env)
    return env


def configure_suite_lifecycle(suite, executor, env, module, skip_setup=False, skip_cleanup=False):
    """Configure per-module suite setup/cleanup behavior."""
    if skip_setup:
        suite.setup = lambda: env
    elif module in MODULES_WITH_FIXED_FILESYSTEM_SETUP:
        suite.setup = lambda: _setup_fixed_client_filesystems(suite, executor, env)
    elif module in MODULES_WITHOUT_ENV_SETUP:
        suite.setup = lambda: env

    if skip_cleanup or module in MODULES_WITHOUT_ENV_SETUP:
        suite.cleanup = lambda: None


def main():
    parser = argparse.ArgumentParser(
        description='DingoFS Test Runner',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python run_tests.py quota                          # Run all quota tests
  python run_tests.py quota --case verify_sub_folder # Run specific category
  python run_tests.py quota --case test.yaml         # Run single test
  python run_tests.py client --check                 # Strictly validate cases locally
  python run_tests.py quota --simulate-commands      # Simulate command execution
        """
    )
    
    parser.add_argument(
        'module',
        nargs='?',
        choices=['quota', 'client', 'cache_node', 'fault', 'performance', 'stability'],
        default='quota',
        help='Test module to run (default: quota)'
    )
    parser.add_argument(
        '--case',
        type=str,
        help='Case filter (directory or file name)'
    )
    parser.add_argument(
        '--run-level',
        type=str,
        help='Comma-separated run-level filter for client/cache_node/fault, e.g. smoke or regression,nightly'
    )
    parser.add_argument(
        '--env',
        type=str,
        default='env_126_quota',
        help='Environment name (default: env_126_quota)'
    )
    parser.add_argument(
        '--dry-run',
        action='store_true',
        help='Deprecated. Use --check for local validation or --simulate-commands for command simulation'
    )
    parser.add_argument(
        '--check',
        action='store_true',
        help='Strict local validation; equivalent to --validate-only --strict-validate'
    )
    parser.add_argument(
        '--validate-only',
        action='store_true',
        help='Validate test case structure locally without executing remote commands'
    )
    parser.add_argument(
        '--simulate-commands',
        action='store_true',
        help='Simulate command execution without running remote commands; mainly for quota/debug workflows'
    )
    parser.add_argument(
        '--strict-validate',
        action='store_true',
        help='Treat validation warnings as errors where supported'
    )
    parser.add_argument(
        '--skip-setup',
        action='store_true',
        help='Skip environment setup'
    )
    parser.add_argument(
        '--skip-cleanup',
        action='store_true',
        help='Skip environment cleanup'
    )
    parser.add_argument(
        '--cleanup-on-failure',
        action='store_true',
        help='Cleanup module runtime resources even when a test case fails'
    )
    parser.add_argument(
        '--report-dir',
        type=str,
        default='allure-results',
        help='Allure report directory (default: allure-results)'
    )
    parser.add_argument(
        '--run-id',
        type=str,
        default='legacy-manual',
        help='Run identifier used in structured JSON output'
    )
    parser.add_argument(
        '--json-output-dir',
        type=str,
        help='Directory where legacy_summary.json, failures.json, and command_history.json are written'
    )
    
    args = parser.parse_args()
    
    if args.module not in MODULE_EXECUTORS:
        print(f"Error: Module '{args.module}' is not implemented yet")
        sys.exit(1)

    if args.run_level and args.module not in {'client', 'cache_node', 'fault'}:
        print("Error: --run-level is currently supported for client, cache_node, and fault modules only")
        sys.exit(1)

    try:
        run_level_filter = _parse_run_level_arg(args.run_level)
    except ValueError as exc:
        print(f"Error: {exc}")
        sys.exit(1)

    check_only = args.check or args.validate_only
    strict_validate = args.strict_validate or args.check
    simulate_commands = args.simulate_commands

    if args.dry_run:
        print("Warning: --dry-run is deprecated. Use --check or --simulate-commands.")
        if args.module == 'client' and not simulate_commands:
            check_only = True
            strict_validate = True
            print("Deprecated mapping: client --dry-run is treated as --check.")
        elif not check_only:
            simulate_commands = True
            print("Deprecated mapping: --dry-run is treated as --simulate-commands.")
        else:
            print("Deprecated --dry-run ignored because check/validate mode is already active.")

    if check_only and simulate_commands:
        print("Error: --check/--validate-only and --simulate-commands are mutually exclusive")
        sys.exit(1)

    print("=" * 60)
    print("DingoFS Test Runner")
    print("=" * 60)
    print(f"Module: {args.module}")
    print(f"Environment: {args.env}")
    print(f"Case Filter: {args.case or 'None (run all)'}")
    print(f"Run Level: {run_level_filter or 'None (run all)'}")
    print(f"Check Only: {check_only}")
    print(f"Validate Only: {args.validate_only}")
    print(f"Strict Validate: {strict_validate}")
    print(f"Simulate Commands: {simulate_commands}")
    print(f"Deprecated Dry Run: {args.dry_run}")
    print(f"Report Dir: {args.report_dir}")
    print("=" * 60)
    
    env = parse_environment(args.env)
    if not env:
        print(f"Error: Environment '{args.env}' not found")
        sys.exit(1)
    
    executor_class = MODULE_EXECUTORS[args.module]
    executor = executor_class(env)
    if hasattr(executor, 'cleanup_on_failure'):
        executor.cleanup_on_failure = args.cleanup_on_failure

    if check_only:
        if not hasattr(executor, 'validate_cases'):
            print(f"Error: Module '{args.module}' does not support --check/--validate-only")
            sys.exit(1)

        case_paths = CaseDiscovery.discover_cases(
            executor.get_testcase_dir(),
            args.case,
            run_level=run_level_filter,
        )
        if not case_paths:
            print("Validation failed: no test cases found")
            sys.exit(1)

        summary = executor.validate_cases(
            case_paths,
            strict_verify=strict_validate,
        )

        print("\n" + "=" * 60)
        print("VALIDATION SUMMARY")
        print("=" * 60)
        print(f"Total Cases: {summary.total_cases}")
        print(f"Errors: {len(summary.errors)}")
        print(f"Warnings: {len(summary.warnings)}")
        for issue in summary.issues:
            print(issue.format())
        print("=" * 60)
        if args.json_output_dir:
            write_validation_json_report(
                output_dir=Path(args.json_output_dir),
                run_id=args.run_id,
                module=args.module,
                env_name=args.env,
                case_filter=args.case,
                run_level=run_level_filter,
                validation_summary=summary,
            )
        sys.exit(0 if summary.success else 1)
    
    suite = TestSuite(args.env, executor, report_dir=args.report_dir)

    # client/fault 只确保固定文件系统存在；cache_node 仍完全跳过标准环境 setup/cleanup。
    configure_suite_lifecycle(
        suite,
        executor,
        env,
        args.module,
        skip_setup=args.skip_setup,
        skip_cleanup=args.skip_cleanup,
    )
    
    result = suite.run_all(
        case_filter=args.case,
        dry_run=simulate_commands,
        run_level=run_level_filter,
    )

    if args.json_output_dir:
        write_suite_json_report(
            output_dir=Path(args.json_output_dir),
            run_id=args.run_id,
            module=args.module,
            env_name=args.env,
            case_filter=args.case,
            run_level=run_level_filter,
            suite_result=result,
        )
    
    print("\n" + "=" * 60)

    # 自动生成 Allure 报告
    if os.path.exists(args.report_dir) and os.listdir(args.report_dir):
        report_dir = args.report_dir.replace('allure-results', 'allure-report')
        os.system(f"allure generate {args.report_dir} -o {report_dir} --clean")
        print(f"Report generated: {report_dir}")
        print(f"To view the Allure report, run:")
        print(f"  allure serve {report_dir}")
    else:
        print(f"No test results found in {args.report_dir}")
        print("To view an existing report, run:")
        print(f"  allure serve allure-report")

    print("=" * 60)

    sys.exit(0 if result.failed == 0 else 1)


if __name__ == '__main__':
    main()

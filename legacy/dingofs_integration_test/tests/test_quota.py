"""Test script to run quota test cases"""

import sys
import os
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

if os.environ.get("RUN_LEGACY_QUOTA_PYTEST") != "1":
    pytest.skip(
        "legacy quota pytest scripts require a real DingoFS environment; "
        "set RUN_LEGACY_QUOTA_PYTEST=1 to opt in",
        allow_module_level=True,
    )

from src.config import env_setup, env_cleanup, parse_environment
from src.quota_test.executor import run_quota_test, QuotaTestExecutor, load_test_case


def test_verify_root_capacity_quota():
    """Test verify_root_capacity_quota case"""
    
    env_name = 'env_126_quota'
    test_case_path = '/home/jenkins/dgy/github/dingofs-automation-framwork/testcases/quota_test_cases/verify_both_root_sub_folder_quota/verify_root_capacity_quota.yaml'
    
    print("=" * 60)
    print(f"Running quota test: {test_case_path}")
    print(f"Environment: {env_name}")
    print("=" * 60)
    
    try:
        print("\n[Step 1] Setting up environment...")
        env = env_setup(env_name)
        print(f"Environment setup complete: {env.name}")
        print(f"  - MDS: {env.mds_addr}")
        print(f"  - Clients: {len(env.clients)}")
        for i, client in enumerate(env.clients):
            print(f"    [{i}] {client.host} - fs_name: {client.fs_name}")
        
        print("\n[Step 2] Running quota test...")
        result = run_quota_test(env_name, test_case_path)
        
        print("\n" + "=" * 60)
        print("TEST RESULT")
        print("=" * 60)
        print(f"Case Name: {result.case_name}")
        print(f"Status: {'PASSED' if result.success else 'FAILED'}")
        
        if not result.success:
            print(f"Error: {result.error_message}")
        
        print("\nStep Results:")
        for step in result.step_results:
            status = "PASS" if step['success'] else "FAIL"
            print(f"  [{status}] Step {step['step_index']}: {step['step_name']}")
            print(f"         {step['desc']}")
            if not step['success']:
                print(f"         Error: {step.get('message', '')}")
        
        return result.success
        
    except Exception as e:
        print(f"\nERROR: {e}")
        import traceback
        traceback.print_exc()
        return False
    
    finally:
        print("\n[Step 3] Cleaning up environment...")
        try:
            env_cleanup(env_name)
            print("Environment cleanup complete")
        except Exception as e:
            print(f"Cleanup error: {e}")


def test_quota_dry_run():
    """Test quota test in dry-run mode"""
    
    env_name = 'env_126_quota'
    test_case_path = '/home/jenkins/dgy/github/dingofs-automation-framwork/testcases/quota_test_cases/verify_both_root_sub_folder_quota/verify_root_capacity_quota.yaml'
    
    print("=" * 60)
    print(f"Dry-run test: {test_case_path}")
    print("=" * 60)
    
    result = run_quota_test(env_name, test_case_path, dry_run=True)
    
    print("\nDRY RUN RESULT:")
    print(f"Status: {'PASSED' if result.success else 'FAILED'}")
    
    return result.success


if __name__ == '__main__':
    import argparse
    
    parser = argparse.ArgumentParser(description='Run DingoFS quota tests')
    parser.add_argument('--env', type=str, default='env_126_quota',
                        help='Environment name (default: env_126_quota)')
    parser.add_argument('--test-case', type=str,
                        default='/home/jenkins/dgy/github/dingofs-automation-framwork/testcases/quota_test_cases/verify_both_root_sub_folder_quota/verify_root_capacity_quota.yaml',
                        help='Path to test case YAML file')
    parser.add_argument('--dry-run', action='store_true',
                        help='Run in dry-run mode (no actual execution)')
    parser.add_argument('--skip-setup', action='store_true',
                        help='Skip environment setup')
    parser.add_argument('--skip-cleanup', action='store_true',
                        help='Skip environment cleanup')
    
    args = parser.parse_args()
    
    print("=" * 60)
    print(f"Quota Test Runner")
    print("=" * 60)
    print(f"Environment: {args.env}")
    print(f"Test Case: {args.test_case}")
    print(f"Dry Run: {args.dry_run}")
    print(f"Skip Setup: {args.skip_setup}")
    print(f"Skip Cleanup: {args.skip_cleanup}")
    print("=" * 60)
    
    try:
        if not args.skip_setup and not args.dry_run:
            print("\n[Step 1] Setting up environment...")
            env = env_setup(args.env)
            print(f"Environment setup complete: {env.name}")
        
        print("\n[Step 2] Running quota test...")
        result = run_quota_test(args.env, args.test_case, dry_run=args.dry_run)
        
        print("\n" + "=" * 60)
        print("TEST RESULT")
        print("=" * 60)
        print(f"Case Name: {result.case_name}")
        print(f"Status: {'PASSED' if result.success else 'FAILED'}")
        
        if not result.success:
            print(f"Error: {result.error_message}")
        
        print("\nStep Results:")
        for step in result.step_results:
            status = "PASS" if step['success'] else "FAIL"
            print(f"  [{status}] Step {step['step_index']}: {step['step_name']}")
            print(f"         {step['desc']}")
            if not step['success']:
                print(f"         Error: {step.get('message', '')}")
        
        sys.exit(0 if result.success else 1)
        
    except Exception as e:
        print(f"\nERROR: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
    
    finally:
        if not args.skip_cleanup and not args.dry_run:
            print("\n[Step 3] Cleaning up environment...")
            try:
                env_cleanup(args.env)
                print("Environment cleanup complete")
            except Exception as e:
                print(f"Cleanup error: {e}")

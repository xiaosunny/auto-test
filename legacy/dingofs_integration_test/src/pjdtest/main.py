#!/usr/bin/env python3
"""pjdtest 测试执行入口"""

import sys
import argparse


def main():
    parser = argparse.ArgumentParser(description='pjdtest 测试执行工具')
    parser.add_argument('env_or_mount', help='环境名或挂载点路径')
    parser.add_argument('test_case_path', help='pjdtest 测试用例目录路径')
    args = parser.parse_args()

    from src.pjdtest.executor import run_pjdtest_flow
    run_pjdtest_flow(args.env_or_mount, args.test_case_path)


if __name__ == '__main__':
    main()
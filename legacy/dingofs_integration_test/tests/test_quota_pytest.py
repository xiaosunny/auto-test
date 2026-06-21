"""Pytest 测试运行器 - 使用 pytest 执行 YAML 测试用例并生成 Allure 报告"""

import os
import sys
import time
import pytest
import allure
import requests
from datetime import datetime
from typing import Dict, Any

# 添加项目路径
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

if os.environ.get("RUN_LEGACY_QUOTA_PYTEST") != "1":
    pytest.skip(
        "legacy quota pytest scripts require a real DingoFS environment; "
        "set RUN_LEGACY_QUOTA_PYTEST=1 to opt in",
        allow_module_level=True,
    )

from src.config import parse_environment, env_setup, env_cleanup
from src.config.logger import get_logger
from src.quota_test.executor import QuotaTestExecutor
from src.test_runner.case_discovery import CaseDiscovery

# 获取日志器
logger = get_logger("quota_test_pytest")

# 全局配置
ENV_NAME = "env_126_quota"
QUOTA_TEST_DIR = "testcases/quota_test_cases"
ALLURE_RESULTS_DIR = "allure-results"

# 默认企业微信 webhook URL (在 conftest.py 中也定义了一份)
DEFAULT_WEBHOOK_URL = "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=9051ba90-dd37-4023-b49f-5db8ce78ac31"


@pytest.fixture(scope="session")
def env_config(request):
    """加载环境配置"""
    env_name = request.config.getoption("--env")
    mdsaddr = request.config.getoption("--mdsaddr")

    # 模式2: 使用已有的挂载点，不需要 parse_environment
    if mdsaddr:
        return None

    if not env_name:
        pytest.fail("Must specify either --env or --mdsaddr/--fs1_name/--fs2_name/--fs1_dir/--fs2_dir")
    env = parse_environment(env_name)
    if not env:
        pytest.skip(f"Environment {env_name} not found")
    return env


@pytest.fixture(scope="session")
def test_env(request):
    """部署测试环境（session 级别，所有测试共享）"""
    global _test_webhook_url

    env_name = request.config.getoption("--env")
    mdsaddr = request.config.getoption("--mdsaddr")
    fs1_name = request.config.getoption("--fs1_name")
    fs2_name = request.config.getoption("--fs2_name")
    fs1_dir = request.config.getoption("--fs1_dir")
    fs2_dir = request.config.getoption("--fs2_dir")

    # 模式2: 使用已有的挂载点
    if mdsaddr and fs1_name and fs2_name and fs1_dir and fs2_dir:
        from src.config.models import EnvironmentConfig, ClientConfig
        print(f"\n=== Using existing mount points (no setup/cleanup) ===")
        print(f"  MDS: {mdsaddr}")
        print(f"  FS1: {fs1_name} -> {fs1_dir}")
        print(f"  FS2: {fs2_name} -> {fs2_dir}")

        # 从 fs1_dir/fs2_dir 提取 host
        fs1_host = _extract_host_from_mount_path(fs1_dir)
        fs2_host = _extract_host_from_mount_path(fs2_dir)

        # 创建 EnvironmentConfig
        env = EnvironmentConfig(
            name="manual",
            mds_addr=mdsaddr,
            dingo_tool_path="/usr/local/bin/dingo",
            clients=[
                ClientConfig(
                    host=fs1_host,
                    fs_name=fs1_name,
                    mount_path=fs1_dir,
                    client_log_path=""
                ),
                ClientConfig(
                    host=fs2_host,
                    fs_name=fs2_name,
                    mount_path=fs2_dir,
                    client_log_path=""
                )
            ]
        )
        # 标记为本地执行模式，使用默认 webhook
        env.use_local_execution = True
        os.environ['TEST_WEBHOOK_URL'] = DEFAULT_WEBHOOK_URL
        print(f"=== Debug: Mode 2 set TEST_WEBHOOK_URL = {DEFAULT_WEBHOOK_URL} ===", flush=True)
        yield env
        print(f"\n=== Skipping cleanup (existing mount points mode) ===", flush=True)
        return

    # 模式1: 使用 env 名称，创建和挂载文件系统
    if not env_name:
        pytest.fail("Must specify either --env or --mdsaddr/--fs1_name/--fs2_name/--fs1_dir/--fs2_dir")

    print(f"\n=== Setting up test environment: {env_name} ===", flush=True)

    # 如果命令行提供了 mdsaddr，传入 env_setup
    if mdsaddr:
        print(f"=== Using mdsaddr from command line: {mdsaddr} ===", flush=True)
        env = env_setup(env_name, mds_addr=mdsaddr)
    else:
        env = env_setup(env_name)

    # docker 环境使用本地执行
    if 'docker' in env_name.lower():
        env.use_local_execution = True
        print(f"=== Docker environment detected, using local execution ===", flush=True)

    # 保存 webhook_url
    webhook_url = getattr(env, 'webhook_url', None)
    os.environ['TEST_WEBHOOK_URL'] = webhook_url if webhook_url else DEFAULT_WEBHOOK_URL
    print(f"=== Debug: Mode 1 set TEST_WEBHOOK_URL = {os.environ.get('TEST_WEBHOOK_URL')} ===", flush=True)
    yield env
    # 清理逻辑移至 pytest_sessionfinish


def _extract_host_from_mount_path(mount_path: str) -> str:
    """从挂载点路径提取 host"""
    parts = mount_path.rstrip('/').split('_')
    if len(parts) > 0:
        last_part = parts[-1]
        if last_part.replace('.', '').replace('-', '').isdigit():
            return last_part
    return "172.30.14.126"


@pytest.fixture(scope="function")
def executor(test_env, request):
    """创建测试执行器"""
    exec = QuotaTestExecutor(test_env)

    # 优先使用命令行参数的 mdsaddr，否则用配置文件中的
    cmd_mdsaddr = request.config.getoption("--mdsaddr")
    if cmd_mdsaddr:
        exec.mds_addr = cmd_mdsaddr
        print(f"=== Using mdsaddr from command line: {cmd_mdsaddr} ===", flush=True)
    else:
        exec.mds_addr = test_env.mds_addr

    exec.mds_host = exec.mds_addr.split(',')[0].split(':')[0]
    exec.dingo_tool_path = test_env.dingo_tool_path or "/usr/local/bin/dingo"
    return exec


@pytest.fixture(scope="function")
def clear_fs(executor):
    """每个测试前清理文件系统"""
    executor._step_clear_fs({})
    yield
    # 只有所有测试通过时才清理（由 test_env fixture 统一处理）


def get_case_paths():
    """获取测试用例路径列表"""
    return CaseDiscovery.discover_cases(QUOTA_TEST_DIR, None)


def load_case(case_path):
    """加载测试用例"""
    exec = QuotaTestExecutor(None)
    return exec.load_test_case(case_path)


def pytest_generate_tests(metafunc):
    """动态生成测试用例"""
    if "case_path" in metafunc.fixturenames:
        case_paths = get_case_paths()
        metafunc.parametrize("case_path", case_paths)


@allure.feature("Quota Tests")
@pytest.mark.usefixtures("test_env", "clear_fs")
def test_quota_case(case_path, executor):
    """执行 quota 测试用例"""
    test_case = load_case(case_path)

    # 添加到 Allure 报告
    allure.dynamic.title(test_case.case_name)
    allure.dynamic.description(test_case.desc)

    # 打印开始信息
    print(f"\n{'='*60}")
    print(f">>> 开始执行用例: {test_case.case_name}")
    print(f">>> 用例路径: {case_path}")
    print(f">>> 步骤数量: {len(test_case.steps)}")
    print(f"{'='*60}")
    logger.info(f"开始执行用例: {test_case.case_name}")

    # 执行所有步骤
    for step_index, step in enumerate(test_case.steps, 1):
        step_name = step.get('step_name', '')
        step_desc = step.get('desc', '')
        params = step.get('parameter', {})
        verify = step.get('verify', {})

        # 打印步骤开始信息
        print(f"\n{'='*60}")
        print(f">>> START STEP {step_index}/{len(test_case.steps)}: {step_name}")
        print(f">>> 步骤描述: {step_desc}")
        print(f">>> 参数: {params}")
        print(f"{'='*60}")
        logger.info(f"开始执行 Step {step_index}/{len(test_case.steps)}: {step_name}")

        with allure.step(f"Step {step_index}: {step_name} - {step_desc}"):
            result = executor.execute_step(step_name, params, verify)

            # 记录命令历史
            command_history = getattr(executor, 'command_history', [])
            if command_history:
                history_text = ""
                for i, cmd_info in enumerate(command_history[-5:], 1):  # 只显示最近5条
                    cmd = cmd_info.get('command', '')
                    stdout = cmd_info.get('stdout', '')
                    stderr = cmd_info.get('stderr', '')
                    ret = cmd_info.get('returncode', -1)
                    history_text += f"**Command {i}:**\n```\n{cmd}\n```\n"
                    history_text += f"**Return:** {ret}\n"
                    if stdout:
                        history_text += f"**Stdout:**\n```\n{stdout[:500]}\n```\n"
                    if stderr:
                        history_text += f"**Stderr:**\n```\n{stderr[:500]}\n```\n\n"
                if history_text:
                    allure.attach(history_text, name="Commands & Outputs", attachment_type=allure.attachment_type.TEXT)
                    logger.info(f"命令历史: {len(command_history)} 条命令")
            else:
                # 兼容旧格式：单个命令
                cmd = result.get('command') or (executor.last_command if hasattr(executor, 'last_command') and executor.last_command else '')
                if cmd:
                    allure.attach(cmd, name="Command", attachment_type=allure.attachment_type.TEXT)
                    print(f"命令: {cmd}")
                    executor.last_command = ""

            # 记录输出（兼容旧格式）
            if result.get('output'):
                allure.attach(result['output'], name="Output", attachment_type=allure.attachment_type.TEXT)
                print(f"输出: {result['output']}")

            if result.get('message'):
                print(f"结果: {result['message']}")

            if not result['success']:
                logger.error(f"Step {step_index} ({step_name}) 执行失败! 错误信息: {result.get('message', 'Unknown error')}")
                pytest.fail(f"Step {step_index} ({step_name}) failed: {result.get('message', 'Unknown error')}")

    # 打印完成信息
    print(f"\n{'='*60}")
    print(f">>> 用例执行完成: {test_case.case_name}")
    print(f"{'='*60}")
    logger.info(f"用例执行完成: {test_case.case_name}")

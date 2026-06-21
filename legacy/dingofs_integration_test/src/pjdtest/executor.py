"""pjdtest test executor"""

import os
import sys
import subprocess
from datetime import datetime

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.config.env_setup import env_setup
from src.config.env_cleanup import env_cleanup
from src.pjdtest.models import parse_input, PjdtestInput
from src.pjdtest.result_parser import parse_result
from src.pjdtest.notifier import send_notification
from src.config.logger import get_logger

logger = get_logger("pjdtest.executor")


def initialize_env(env_name: str) -> str:
    """初始化环境，返回挂载点路径

    Args:
        env_name: 环境名

    Returns:
        挂载点路径
    """
    logger.info(f"开始初始化环境: {env_name}")
    env_config = env_setup(env_name)
    # 从第一个 client 获取挂载点
    mount_path = env_config.clients[0].mount_path
    logger.info(f"环境初始化完成，挂载点: {mount_path}")
    return mount_path


def cleanup_env(env_name: str):
    """清理环境

    Args:
        env_name: 环境名
    """
    try:
        logger.info(f"开始清理环境: {env_name}")
        env_cleanup(env_name)
        logger.info(f"环境清理完成: {env_name}")
    except Exception as e:
        logger.warning(f"警告: 环境清理失败: {e}")


def run_pjdtest(mount_path: str, test_case_path: str) -> str:
    """执行 pjdtest 测试

    Args:
        mount_path: 挂载点路径
        test_case_path: pjdtest 测试用例目录路径

    Returns:
        日志文件路径
    """
    logger.info(f"开始执行 pjdtest 测试")
    logger.info(f"挂载点: {mount_path}, 测试用例: {test_case_path}")

    # 生成带时间戳的日志文件名
    timestamp = datetime.now().strftime("%Y_%m_%d_%H_%M_%S")
    log_file = f"pjdtest_result_{timestamp}.log"
    log_path = os.path.join(mount_path, log_file)

    # 构建 prove 命令
    cmd = [
        "prove", "-r", "-v", "--exec", "bash -x",
        test_case_path
    ]

    logger.info(f"执行命令: {' '.join(cmd)}")

    # 执行命令并输出到日志
    with open(log_path, 'w') as f:
        result = subprocess.run(
            cmd,
            cwd=mount_path,
            stdout=f,
            stderr=subprocess.STDOUT
        )

    logger.info(f"测试执行完成，日志: {log_path}")
    return log_path


def run_pjdtest_flow(env_or_mount: str, test_case_path: str):
    """执行 pjdtest 测试完整流程

    Args:
        env_or_mount: 环境名或挂载点路径
        test_case_path: pjdtest 测试用例目录路径
    """
    # 解析输入
    pjdtest_input = parse_input(env_or_mount, test_case_path)
    logger.info(f"输入解析: {'环境模式' if pjdtest_input.is_env_mode else '挂载点模式'}")

    mount_path = None

    try:
        # 环境模式：初始化环境
        if pjdtest_input.is_env_mode:
            mount_path = initialize_env(pjdtest_input.env_name)
        else:
            mount_path = pjdtest_input.mount_path

        # 执行测试
        log_path = run_pjdtest(mount_path, pjdtest_input.test_case_path)

        # 解析结果
        is_passed, detail = parse_result(log_path)
        logger.info(f"测试结果: {'通过' if is_passed else '失败'}")

        # 发送通知
        send_notification(is_passed, detail)
        logger.info("企业微信通知发送完成")

    except Exception as e:
        logger.error(f"执行失败: {e}")
        # 即使失败也尝试发送通知
        try:
            send_notification(False, str(e))
        except Exception as notify_error:
            logger.error(f"通知发送失败: {notify_error}")
        raise

    finally:
        # 环境模式：清理环境
        if pjdtest_input.is_env_mode and pjdtest_input.env_name:
            cleanup_env(pjdtest_input.env_name)
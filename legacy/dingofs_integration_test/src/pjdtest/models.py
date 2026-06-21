"""Data models for pjdtest module"""

from dataclasses import dataclass
from typing import Optional


@dataclass
class PjdtestInput:
    """pjdtest input parameters"""
    is_env_mode: bool  # True=环境名, False=挂载点
    env_name: Optional[str] = None
    mount_path: Optional[str] = None
    test_case_path: str = ""


def parse_input(env_or_mount: str, test_case_path: str) -> PjdtestInput:
    """解析用户输入，区分环境名和挂载点

    Args:
        env_or_mount: 环境名或挂载点路径
        test_case_path: pjdtest 测试用例目录路径

    Returns:
        PjdtestInput 对象
    """
    if env_or_mount.startswith('/'):
        return PjdtestInput(
            is_env_mode=False,
            mount_path=env_or_mount,
            test_case_path=test_case_path
        )
    else:
        return PjdtestInput(
            is_env_mode=True,
            env_name=env_or_mount,
            test_case_path=test_case_path
        )
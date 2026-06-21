"""命令执行器 - 提供统一的命令执行接口"""

import subprocess
from typing import Tuple

from src.config.command_utils import parse_run_as_user, wrap_command_as_user
from src.config.ssh_client import execute_on_host
from src.config.logger import get_logger

logger = get_logger("command_executor")

_dry_run = False


def set_dry_run(enabled: bool = True):
    """设置dry-run模式"""
    global _dry_run
    _dry_run = enabled
    logger.info(f"Dry-run mode: {'enabled' if enabled else 'disabled'}")


def is_dry_run() -> bool:
    """检查是否处于dry-run模式"""
    return _dry_run


def execute_command(
    host: str,
    command: str,
    timeout: int = 300,
    run_as_user: str = "",
) -> Tuple[int, str, str]:
    """
    在远程主机或本地执行命令

    Args:
        host: 远程主机IP，为空则本地执行
        command: 要执行的命令
        timeout: 超时时间（秒）
        run_as_user: 远端执行用户 (format: username/password)

    Returns:
        (returncode, stdout, stderr)
    """
    effective_command = wrap_command_as_user(command, run_as_user) if host else command

    if _dry_run:
        logger.info(f"[DRY RUN] Would execute on {host or 'local'}: {effective_command}")
        return (0, "dry_run", "")

    if host:
        ssh_user, ssh_pass = parse_run_as_user(run_as_user)
        return execute_on_host(host, effective_command, username=ssh_user or None, password=ssh_pass or None, timeout=timeout)
    else:
        result = subprocess.run(effective_command, shell=True, capture_output=True)
        return (result.returncode, result.stdout.decode('utf-8'), result.stderr.decode('utf-8'))

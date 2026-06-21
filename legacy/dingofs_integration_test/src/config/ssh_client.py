"""DingoFS Automation Framework - SSH Client Module"""

import os
import subprocess
import time
import paramiko
from typing import Tuple, Optional

from src.config.logger import get_logger

logger = get_logger("ssh_client")

_LOCAL_HOSTS = {'localhost', '127.0.0.1'}


def _is_local(host: str) -> bool:
    """判断 host 是否为本机（不需要 SSH）"""
    return host in _LOCAL_HOSTS


def _execute_local_command(command: str, timeout: int = 300) -> Tuple[int, str, str]:
    """在本机直接执行命令（无 SSH）"""
    logger.info(f"Executing locally: {command}")
    try:
        result = subprocess.run(
            command,
            shell=True,
            capture_output=True,
            text=True,
            timeout=timeout
        )
        logger.info(f"Local command result: returncode={result.returncode}")
        if result.stdout:
            logger.debug(f"stdout: {result.stdout[:500]}")
        if result.stderr:
            logger.warning(f"stderr: {result.stderr[:500]}")
        return result.returncode, result.stdout, result.stderr
    except subprocess.TimeoutExpired:
        logger.error(f"Local command timed out after {timeout}s: {command}")
        raise TimeoutError(f"Local command timed out after {timeout}s")
    except Exception as e:
        logger.error(f"Local command failed: {e}")
        raise


class SSHClient:
    """SSH client for remote command execution"""

    def __init__(self, host: str, username: Optional[str] = None, password: Optional[str] = None):
        """
        Initialize SSH client.

        Args:
            host: Remote host IP or hostname
            username: SSH username (if None, uses current user)
            password: SSH password (if provided, used for password authentication)
        """
        self.host = host
        self.username = username or os.environ.get('USER') or os.environ.get('USERNAME') or 'root'
        self.password = password
        self.client = None
        self._connect()

    def _connect(self):
        """Establish SSH connection"""
        try:
            self.client = paramiko.SSHClient()
            self.client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

            # If password is provided, use password authentication
            if self.password:
                self.client.connect(
                    hostname=self.host,
                    username=self.username,
                    password=self.password,
                    timeout=10
                )
                logger.info(f"SSH connected to {self.username}@{self.host} (password auth)")
                return

            # Connect with key-based authentication
            # Try default key locations
            key_file = None
            default_keys = [
                os.path.expanduser('~/.ssh/id_rsa'),
                os.path.expanduser('~/.ssh/id_ed25519'),
                os.path.expanduser('~/.ssh/id_dsa'),
            ]

            for key_path in default_keys:
                if os.path.exists(key_path):
                    key_file = paramiko.RSAKey.from_private_key_file(key_path)
                    break

            if key_file:
                self.client.connect(
                    hostname=self.host,
                    username=self.username,
                    pkey=key_file,
                    timeout=10
                )
            else:
                # Try without key (for passwordless setups that use SSH agent)
                self.client.connect(
                    hostname=self.host,
                    username=self.username,
                    timeout=10
                )

            logger.info(f"SSH connected to {self.username}@{self.host}")
        except Exception as e:
            logger.error(f"Failed to connect to {self.username}@{self.host}: {e}")
            raise

    def execute(self, command: str, timeout: int = 300) -> Tuple[int, str, str]:
        """
        Execute command on remote host.

        Args:
            command: Command to execute
            timeout: Command timeout in seconds (default: 300 = 5 minutes)

        Returns:
            Tuple of (return_code, stdout, stderr)
        """
        if not self.client:
            raise RuntimeError("SSH client not connected")

        try:
            stdin, stdout, stderr = self.client.exec_command(command, timeout=timeout)
            channel = stdout.channel
            deadline = time.time() + timeout if timeout else None
            stdout_chunks = []
            stderr_chunks = []

            while True:
                while channel.recv_ready():
                    stdout_chunks.append(channel.recv(65535))
                while channel.recv_stderr_ready():
                    stderr_chunks.append(channel.recv_stderr(65535))

                if channel.exit_status_ready():
                    break

                if deadline and time.time() > deadline:
                    channel.close()
                    raise TimeoutError(f"Command timed out after {timeout}s on {self.host}")

                time.sleep(0.1)

            return_code = channel.recv_exit_status()

            while channel.recv_ready():
                stdout_chunks.append(channel.recv(65535))
            while channel.recv_stderr_ready():
                stderr_chunks.append(channel.recv_stderr(65535))

            stdout_text = b''.join(stdout_chunks).decode('utf-8', errors='replace')
            stderr_text = b''.join(stderr_chunks).decode('utf-8', errors='replace')

            return return_code, stdout_text, stderr_text
        except Exception as e:
            error_msg = str(e)
            if "timeout" in error_msg.lower():
                logger.error(f"Command timed out after {timeout}s on {self.host}: {command}")
                raise TimeoutError(f"Command timed out after {timeout}s on {self.host}") from e
            logger.error(f"Failed to execute command on {self.host}: {e}")
            raise

    def close(self):
        """Close SSH connection"""
        if self.client:
            self.client.close()
            logger.info(f"SSH connection closed to {self.host}")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()


def execute_on_host(host: str, command: str, username: Optional[str] = None, password: Optional[str] = None, timeout: int = 300) -> Tuple[int, str, str]:
    """
    Execute command on remote host.

    Args:
        host: Remote host IP or hostname
        command: Command to execute
        username: SSH username (if None, uses current user)
        password: SSH password (if provided, used for password authentication)
        timeout: Command timeout in seconds (default: 300 = 5 minutes)

    Returns:
        Tuple of (return_code, stdout, stderr)
    """
    logger.info(f"Executing command on {host}: {command}")

    # 如果 host 为 localhost/127.0.0.1，直接本地执行，不通过 SSH
    if _is_local(host):
        return _execute_local_command(command, timeout)

    try:
        with SSHClient(host, username, password) as ssh:
            returncode, stdout, stderr = ssh.execute(command, timeout)
            logger.info(f"Command result on {host}: returncode={returncode}")
            if stdout:
                logger.debug(f"stdout: {stdout[:500]}")
            if stderr:
                logger.warning(f"stderr: {stderr[:500]}")
            return returncode, stdout, stderr
    except Exception as e:
        logger.error(f"Command failed on {host}: {e}")
        raise


def execute_commands_on_host(host: str, commands: list, username: Optional[str] = None, password: Optional[str] = None) -> list:
    """
    Execute multiple commands on remote host.

    Args:
        host: Remote host IP or hostname
        commands: List of commands to execute
        username: SSH username (if None, uses current user)
        password: SSH password (if provided, used for password authentication)

    Returns:
        List of tuples (return_code, stdout, stderr)
    """
    results = []
    # 如果 host 为 localhost/127.0.0.1，直接本地执行，不通过 SSH
    if _is_local(host):
        for cmd in commands:
            result = _execute_local_command(cmd)
            results.append(result)
        return results
    with SSHClient(host, username, password) as ssh:
        for cmd in commands:
            result = ssh.execute(cmd)
            results.append(result)
    return results

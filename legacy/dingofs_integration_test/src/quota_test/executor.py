"""DingoFS Quota Test Executor"""

import os
import random
import re
import subprocess
import allure
from typing import Dict, Callable, Any, Tuple

from src.test_runner.base_executor import BaseExecutor
from src.test_runner import command_executor
from src.test_runner.models import TestCase, TestResult
from src.config.logger import get_logger, log_command
from src.config.env_parser import parse_environment
from template.dingofs_command import DingoCommandTemplate

logger = get_logger("quota_test")


class QuotaTestExecutor(BaseExecutor):
    """Quota测试执行器"""

    def __init__(self, env):
        super().__init__(env)
        self.last_command = ""  # 记录最后执行的命令
        self.command_history = []  # 记录所有执行的命令和输出 [(cmd, stdout, stderr, returncode), ...]
        self.use_local = getattr(env, 'use_local_execution', False)
        self._local_ip = None  # 缓存本地IP

    def _get_local_ip(self) -> str:
        """获取本机IP地址"""
        if self._local_ip:
            return self._local_ip
        try:
            import socket
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            self._local_ip = ip
            return ip
        except Exception:
            return "127.0.0.1"

    def execute_command(self, host: str, cmd: str) -> Tuple[int, str, str]:
        """执行命令并记录到历史"""
        # 检查是否应该本地执行：explicit标志 or host与本机IP相同
        should_local = self.use_local or (host == self._get_local_ip())

        if should_local:
            # 本地执行
            logger.info(f"Executing locally (host={host}, local_ip={self._get_local_ip()})")
            returncode, stdout, stderr = self._execute_local(cmd)
        else:
            returncode, stdout, stderr = super().execute_command(host, cmd)
        # 记录命令和结果
        self.command_history.append({
            'command': cmd,
            'stdout': stdout,
            'stderr': stderr,
            'returncode': returncode
        })
        return returncode, stdout, stderr

    def _execute_local(self, cmd: str) -> Tuple[int, str, str]:
        """本地执行命令"""
        try:
            result = subprocess.run(
                cmd,
                shell=True,
                capture_output=True,
                text=True,
                timeout=300
            )
            return result.returncode, result.stdout, result.stderr
        except subprocess.TimeoutExpired:
            return 1, "", "Command timed out"
        except Exception as e:
            return 1, "", str(e)

    def get_step_handlers(self) -> Dict[str, Callable]:
        """返回步骤处理器映射"""
        return {
            'clear_fs': self._step_clear_fs,
            'set_fs_quota': self._step_set_fs_quota,
            'set_folder_quota': self._step_set_folder_quota,
            'create_file_success': self._step_create_file_success,
            'create_file_fail': self._step_create_file_fail,
            'create_folder_success': self._step_create_folder_success,
            'create_folder_fail': self._step_create_folder_fail,
            'get_folder_quota': self._step_get_folder_quota,
            'get_fs_quota': self._step_get_fs_quota,
            'delete_file': self._step_delete_file,
            'delete_folder': self._step_delete_folder,
            'rename_file': self._step_rename_file,
            'rename_folder': self._step_rename_folder,
            'move_file': self._step_move_file,
            'move_file_success': self._step_move_file_success,
            'move_file_fail': self._step_move_file_fail,
            'move_folder': self._step_move_folder,
            'copy_file': self._step_copy_file,
            'copy_file_success': self._step_copy_file_success,
            'copy_file_fail': self._step_copy_file_fail,
            'copy_folder': self._step_copy_folder,
            'edit_file': self._step_edit_file,
            'create_hard_link': self._step_create_hard_link,
            'create_hard_link_success': self._step_create_hard_link_success,
            'create_hard_link_fail': self._step_create_hard_link_fail,
            'create_symbolic_link': self._step_create_symbolic_link,
            'create_symbolic_link_success': self._step_create_symbolic_link_success,
            'create_symbolic_link_fail': self._step_create_symbolic_link_fail,
            'sleep': self._step_sleep,
        }
    
    def get_testcase_dir(self) -> str:
        """返回测试用例目录"""
        return "testcases/quota_test_cases"
    
    @allure.step("清理文件系统")
    def _step_clear_fs(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """清理文件系统 - 删除所有文件并重置quota"""
        try:
            for client in self.env.clients:
                host = self.get_client_host(client)
                mount_path = self.get_mount_path(client)

                logger.info(f"Clearing files in {mount_path} on host {host}")
                cmd = DingoCommandTemplate.Linux.remove_dir.format(path=f"{mount_path}/*")
                self.last_command = cmd
                returncode, stdout, stderr = self.execute_command(host, cmd)
                log_command(logger, cmd, f"returncode={returncode}")

                if returncode != 0:
                    logger.warning(f"Failed to clear files: {stderr}")

            for client in self.env.clients:
                fs_name = client.fs_name

                # 如果文件系统名称包含 DELETED，跳过清理
                if "DELETED" in fs_name.upper():
                    logger.warning(f"Filesystem {fs_name} contains 'DELETED', skipping cleanup")
                    continue

                cmd = DingoCommandTemplate.Quota.clear_fs_quota.format(
                    dingo_tool_path=self.dingo_tool_path,
                    fsname=fs_name,
                    mds_addr=self.mds_addr
                )
                self.last_command = cmd
                logger.info(f"Clearing fs quota for {fs_name}")
                returncode, stdout, stderr = self.execute_command(self.mds_host, cmd)
                log_command(logger, cmd, f"returncode={returncode}, stdout={stdout}")

                if returncode != 0:
                    logger.warning(f"Failed to clear fs quota: {stderr}")
                    return {'success': False, 'message': f"Failed to clear fs quota: {stderr}", 'output': stderr}

            # 清理文件系统根目录 quota (path="/")
            for client in self.env.clients:
                fs_name = client.fs_name

                # 如果文件系统名称包含 DELETED，跳过清理
                if "DELETED" in fs_name.upper():
                    logger.warning(f"Filesystem {fs_name} contains 'DELETED', skipping root quota cleanup")
                    continue

                cmd = DingoCommandTemplate.Quota.delete_quota.format(
                    dingo_tool_path=self.dingo_tool_path,
                    fsname=fs_name,
                    path="/",
                    mds_addr=self.mds_addr
                )
                self.last_command = cmd
                logger.info(f"Clearing root quota for {fs_name}")
                returncode, stdout, stderr = self.execute_command(self.mds_host, cmd)
                log_command(logger, cmd, f"returncode={returncode}, stdout={stdout}")

                if returncode != 0:
                    logger.warning(f"Failed to clear root quota: {stderr}")

            return {'success': True, 'message': 'Filesystem cleared successfully'}

        except Exception as e:
            return {'success': False, 'message': str(e)}

    @allure.step("设置文件系统配额")
    def _step_set_fs_quota(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """设置文件系统配额（整个文件系统级别）"""
        try:
            client_name = params.get('client', 'fs1')
            capacity = params.get('capacity', 0)
            inodes = params.get('inodes', 0)

            client = self.get_client_by_name(client_name)
            if not client:
                return {'success': False, 'message': f"Client '{client_name}' not found"}

            fs_name = client.fs_name

            cmd = DingoCommandTemplate.Quota.set_fs_quota.format(
                dingo_tool_path=self.dingo_tool_path,
                fsname=fs_name,
                capacity=capacity,
                inodes=inodes,
                mds_addr=self.mds_addr
            )
            self.last_command = cmd
            logger.info(f"Setting fs quota: fs={fs_name}, capacity={capacity}, inodes={inodes}")

            returncode, stdout, stderr = self.execute_command(self.mds_host, cmd)
            log_command(logger, cmd, f"returncode={returncode}, stdout={stdout}")

            if returncode != 0:
                return {'success': False, 'message': f"Failed to set fs quota: {stderr}", 'output': stderr}

            # 等待配额信息同步
            import time
            time.sleep(1)

            return {'success': True, 'message': 'FS quota set successfully', 'output': stdout}

        except Exception as e:
            return {'success': False, 'message': str(e)}

    @allure.step("设置目录配额")
    def _step_set_folder_quota(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """设置目录配额"""
        try:
            client_name = params.get('client', 'fs1')
            path = params.get('path', '/')
            capacity = params.get('capacity', 0)
            inodes = params.get('inodes', 0)
            
            client = self.get_client_by_name(client_name)
            if not client:
                return {'success': False, 'message': f"Client '{client_name}' not found"}
            
            fs_name = client.fs_name
            
            cmd = DingoCommandTemplate.Quota.set_folder_quota.format(
                dingo_tool_path=self.dingo_tool_path,
                fsname=fs_name,
                path=path,
                capacity=capacity,
                inodes=inodes,
                mds_addr=self.mds_addr
            )
            self.last_command = cmd
            logger.info(f"Setting folder quota: path={path}, capacity={capacity}, inodes={inodes}")

            returncode, stdout, stderr = self.execute_command(self.mds_host, cmd)
            log_command(logger, cmd, f"returncode={returncode}, stdout={stdout}")

            if returncode != 0:
                return {'success': False, 'message': f"Failed to set quota: {stderr}", 'output': stderr}

            # # 等待配额信息同步
            # import time
            # time.sleep(3)

            return {'success': True, 'message': 'Quota set successfully', 'output': stdout}
            
        except Exception as e:
            return {'success': False, 'message': str(e)}
    
    @allure.step("创建文件（期望成功）")
    def _step_create_file_success(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """创建文件 - 期望成功"""
        try:
            client_name = params.get('client', 'fs1')
            path = params.get('path', '/')
            size = params.get('size', '1G')
            count = params.get('count', 1)
            # 支持 name 或 filename 参数
            name = params.get('name') or params.get('filename', None)

            host, mount_path, base_path = self.get_full_path(client_name, path)

            for i in range(count):
                # 如果有 name 字段则使用，否则使用随机文件名
                if name:
                    filename = name if i == 0 else f"{name}_{i}"
                else:
                    filename = f"testfile_{random.randint(1000, 9999)}.dat"
                full_path = os.path.join(base_path, filename)
                
                logger.info(f"Creating file: {full_path}, size={size}")
                
                size_bytes = self.parse_size_to_bytes(size)
                bs = "1M"
                count_blocks = size_bytes // (1024 * 1024)
                if count_blocks == 0:
                    bs = "1K"
                    count_blocks = size_bytes // 1024
                if count_blocks == 0:
                    bs = "1"
                    count_blocks = size_bytes
                
                cmd = DingoCommandTemplate.Linux.create_file.format(
                    path=full_path,
                    bs=bs,
                    count=count_blocks
                )
                self.last_command = cmd
                returncode, stdout, stderr = self.execute_command(host, cmd)
                log_command(logger, cmd, f"returncode={returncode}")

                if returncode != 0:
                    return {'success': False, 'message': f"Failed to create file: {stderr}", 'output': stderr, 'command': cmd}

                cmd_check = DingoCommandTemplate.Linux.list_file_detail.format(path=full_path)
                self.last_command = cmd_check
                returncode, stdout, stderr = self.execute_command(host, cmd_check)
                if returncode != 0:
                    return {'success': False, 'message': f"File not found after creation: {full_path}"}

            return {'success': True, 'message': 'File created successfully', 'command': cmd}
            
        except Exception as e:
            return {'success': False, 'message': str(e)}
    
    @allure.step("创建文件（期望失败）")
    def _step_create_file_fail(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """创建文件 - 期望失败"""
        try:
            client_name = params.get('client', 'fs1')
            path = params.get('path', '/')
            size = params.get('size', '1G')
            # 支持 name 或 filename 参数
            name = params.get('name') or params.get('filename', None)

            host, mount_path, base_path = self.get_full_path(client_name, path)

            # 如果有 name 字段则使用，否则使用随机文件名
            if name:
                filename = name
            else:
                filename = f"testfile_fail_{random.randint(1000, 9999)}.dat"
            full_path = os.path.join(base_path, filename)
            
            logger.info(f"Creating file (expecting failure): {full_path}, size={size}")
            
            if command_executor.is_dry_run():
                logger.info("[DRY RUN] File creation would fail as expected")
                return {'success': True, 'message': 'File creation would fail as expected (dry-run)', 'output': 'dry_run'}
            
            size_bytes = self.parse_size_to_bytes(size)
            bs = "1M"
            count_blocks = size_bytes // (1024 * 1024)
            if count_blocks == 0:
                bs = "1K"
                count_blocks = size_bytes // 1024
            if count_blocks == 0:
                bs = "1"
                count_blocks = size_bytes
            
            cmd = DingoCommandTemplate.Linux.create_file.format(
                path=full_path,
                bs=bs,
                count=count_blocks
            )
            self.last_command = cmd
            returncode, stdout, stderr = self.execute_command(host, cmd)
            log_command(logger, cmd, f"returncode={returncode}")

            if returncode == 0:
                cmd_check = DingoCommandTemplate.Linux.list_file_detail.format(path=full_path)
                ret, out, err = self.execute_command(host, cmd_check)
                if ret == 0:
                    return {'success': False, 'message': f"File created unexpectedly (should have failed): {full_path}"}

            logger.info("File creation failed as expected")
            return {'success': True, 'message': 'File creation failed as expected', 'output': stdout, 'command': cmd}
            
        except Exception as e:
            return {'success': False, 'message': str(e)}
    
    @allure.step("创建目录（期望成功）")
    def _step_create_folder_success(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """创建目录 - 期望成功"""
        try:
            client_name = params.get('client', 'fs1')
            path = params.get('path', '/')
            # 支持 name 或 folder_name 参数
            name = params.get('name') or params.get('folder_name', 'testfolder')

            host, mount_path, base_path = self.get_full_path(client_name, path)
            full_path = os.path.join(base_path, name)

            logger.info(f"Creating folder: {full_path}")

            cmd = DingoCommandTemplate.Linux.create_dir.format(path=full_path)
            self.last_command = cmd
            returncode, stdout, stderr = self.execute_command(host, cmd)
            log_command(logger, cmd, f"returncode={returncode}")

            if returncode != 0:
                return {'success': False, 'message': f"Failed to create folder: {stderr}", 'output': stderr, 'command': cmd}

            cmd_check = DingoCommandTemplate.Linux.list_dir_detail.format(path=full_path)
            self.last_command = cmd_check
            returncode, stdout, stderr = self.execute_command(host, cmd_check)
            if returncode != 0:
                return {'success': False, 'message': f"Folder not found after creation: {full_path}"}

            return {'success': True, 'message': 'Folder created successfully', 'command': cmd}

        except Exception as e:
            return {'success': False, 'message': str(e)}
    
    @allure.step("创建目录（期望失败）")
    def _step_create_folder_fail(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """创建目录 - 期望失败"""
        try:
            client_name = params.get('client', 'fs1')
            path = params.get('path', '/')
            # 支持 name 或 folder_name 参数
            name = params.get('name') or params.get('folder_name', 'testfolder')

            host, mount_path, base_path = self.get_full_path(client_name, path)
            full_path = os.path.join(base_path, name)
            
            logger.info(f"Creating folder (expecting failure): {full_path}")
            
            cmd = DingoCommandTemplate.Linux.create_dir.format(path=full_path)
            self.last_command = cmd
            returncode, stdout, stderr = self.execute_command(host, cmd)
            log_command(logger, cmd, f"returncode={returncode}")

            if returncode == 0:
                cmd_check = DingoCommandTemplate.Linux.list_dir_detail.format(path=full_path)
                ret, out, err = self.execute_command(host, cmd_check)
                if ret == 0:
                    return {'success': False, 'message': f"Folder created unexpectedly (should have failed): {full_path}"}

            logger.info("Folder creation failed as expected")
            return {'success': True, 'message': 'Folder creation failed as expected', 'output': stderr, 'command': cmd}
            
        except Exception as e:
            return {'success': False, 'message': str(e)}
    
    @allure.step("获取目录配额")
    def _step_get_folder_quota(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """获取目录配额并验证"""
        import time

        client_name = params.get('client', 'fs1')
        path = params.get('path', '/')

        client = self.get_client_by_name(client_name)
        if not client:
            return {'success': False, 'message': f"Client '{client_name}' not found"}

        fs_name = client.fs_name

        cmd = DingoCommandTemplate.Quota.get_folder_quota.format(
            dingo_tool_path=self.dingo_tool_path,
            fsname=fs_name,
            path=path,
            mds_addr=self.mds_addr
        )
        self.last_command = cmd
        logger.info(f"Getting folder quota: path={path}")

        # 重试机制：最多重试3次
        max_retries = 3
        last_error = None

        for attempt in range(max_retries):
            try:
                # 等待2秒，确保 quota 数据同步
                time.sleep(2)

                returncode, stdout, stderr = self.execute_command(self.mds_host, cmd)
                log_command(logger, cmd, f"returncode={returncode}, stdout={stdout}")

                if returncode != 0:
                    # 命令返回非0，先检查是否有 verify 需要验证
                    if verify:
                        for key, expected_value in verify.items():
                            if key == 'result':
                                # 通用 result 验证：如果 verify.result=XXX，则检查返回是否包含 XXX
                                if expected_value in stdout or expected_value in stderr:
                                    logger.info(f"Quota result verification passed: output contains '{expected_value}'")
                                    return {'success': True, 'message': f'Quota result verification passed', 'output': stdout}
                                else:
                                    logger.error(f"Quota result verification failed: output does not contain '{expected_value}'")
                                    last_error = f"Expected '{expected_value}' but got: {stdout} {stderr}"
                                    continue  # 重试
                    # 如果没有 verify 或 verify 未通过，返回失败
                    last_error = f"Failed to get quota: {stderr}"
                    continue  # 重试

                if verify:
                    # 解析表格格式的输出
                    quota_data = self._parse_quota_output(stdout)

                    verification_failed = False
                    for key, expected_value in verify.items():
                        if key == 'USED':
                            actual = quota_data.get('USED', '')
                            logger.info(f"Quota USED: {actual}, expected: {expected_value}")
                            if actual != expected_value:
                                last_error = f"USED mismatch: {actual} != {expected_value}"
                                verification_failed = True
                                break
                        elif key == 'IUSED':
                            actual = quota_data.get('IUSED', '')
                            logger.info(f"Quota IUSED: {actual}, expected: {expected_value}")
                            if str(actual) != str(expected_value):
                                last_error = f"IUSED mismatch: {actual} != {expected_value}"
                                verification_failed = True
                                break
                        elif key == 'result':
                            # 通用 result 验证：如果 verify.result=XXX，则检查返回是否包含 XXX
                            if expected_value in stdout or expected_value in stderr:
                                logger.info(f"Quota result verification passed: output contains '{expected_value}'")
                            else:
                                logger.error(f"Quota result verification failed: output does not contain '{expected_value}'")
                                last_error = f"Expected '{expected_value}' but got: {stdout} {stderr}"
                                verification_failed = True
                                break

                    if verification_failed:
                        continue  # 重试

                return {'success': True, 'message': 'Quota retrieved successfully', 'output': stdout}

            except Exception as e:
                last_error = str(e)
                continue

        # 所有重试都失败
        return {'success': False, 'message': f"Failed after {max_retries} retries. Last error: {last_error}"}

    def _parse_quota_output(self, stdout: str) -> Dict[str, str]:
        """解析 quota 命令输出"""
        quota_data = {}
        lines = stdout.strip().split('\n')

        # 找到数据行（跳过表头行和分隔行）
        data_line = None
        for line in lines:
            # 数据行以 | 数字 开头，且不是分隔行（不包含 +-）
            stripped = line.strip()
            if stripped.startswith('|') and not stripped.startswith('|+') and '|' in stripped:
                parts = [p.strip() for p in stripped.split('|')]
                # 检查是否是有效数据行（有足够的列，INODEID是数字）
                if len(parts) >= 9 and parts[1].isdigit():
                    data_line = stripped
                    break

        if data_line:
            parts = [p.strip() for p in data_line.split('|')]
            quota_data = {
                'INODEID': parts[1] if len(parts) > 1 else '',
                'PATH': parts[2] if len(parts) > 2 else '',
                'CAPACITY': parts[3] if len(parts) > 3 else '',
                'USED': parts[4] if len(parts) > 4 else '',
                'USEP': parts[5] if len(parts) > 5 else '',
                'INODES': parts[6] if len(parts) > 6 else '',
                'IUSED': parts[7] if len(parts) > 7 else '',
                'IUSEP': parts[8] if len(parts) > 8 else '',
            }
            logger.info(f"Parsed quota data: {quota_data}")

        return quota_data

    @allure.step("获取文件系统配额")
    def _step_get_fs_quota(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """获取文件系统配额"""
        try:
            client_name = params.get('client', 'fs1')

            client = self.get_client_by_name(client_name)
            if not client:
                return {'success': False, 'message': f"Client '{client_name}' not found"}

            fs_name = client.fs_name

            cmd = DingoCommandTemplate.Quota.get_fs_quota.format(
                dingo_tool_path=self.dingo_tool_path,
                fsname=fs_name,
                mds_addr=self.mds_addr
            )
            self.last_command = cmd
            logger.info(f"Getting fs quota: fs={fs_name}")

            returncode, stdout, stderr = self.execute_command(self.mds_host, cmd)
            log_command(logger, cmd, f"returncode={returncode}, stdout={stdout}")

            if returncode != 0:
                return {'success': False, 'message': f"Failed to get fs quota: {stderr}", 'output': stderr}

            return {'success': True, 'message': 'FS quota retrieved successfully', 'output': stdout}

        except Exception as e:
            return {'success': False, 'message': str(e)}

    @allure.step("删除文件")
    def _step_delete_file(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """删除文件或目录"""
        try:
            client_name = params.get('client', 'fs1')
            path = params.get('path', '/')
            # 支持 name 或 filename 参数
            filename = params.get('filename') or params.get('name', '')

            host, mount_path, base_path = self.get_full_path(client_name, path)
            full_path = os.path.join(base_path, filename) if filename else base_path

            logger.info(f"Deleting: {full_path}")

            # 检查是文件还是目录
            check_dir_cmd = f"test -d {full_path}"
            returncode_check, _, _ = self.execute_command(host, check_dir_cmd)
            is_directory = (returncode_check == 0)

            if is_directory:
                cmd = DingoCommandTemplate.Linux.remove_dir.format(path=full_path)
            else:
                cmd = DingoCommandTemplate.Linux.remove_file.format(path=full_path)

            self.last_command = cmd
            returncode, stdout, stderr = self.execute_command(host, cmd)
            log_command(logger, cmd, f"returncode={returncode}")

            if returncode != 0:
                return {'success': False, 'message': f"Failed to delete: {stderr}", 'output': stderr, 'command': cmd}

            return {'success': True, 'message': 'Deleted successfully', 'command': cmd}
            
        except Exception as e:
            return {'success': False, 'message': str(e)}
    
    @allure.step("删除目录")
    def _step_delete_folder(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """删除目录"""
        try:
            client_name = params.get('client', 'fs1')
            path = params.get('path', '/')
            # 支持 name 或 folder_name 参数
            name = params.get('name') or params.get('folder_name', '')

            host, mount_path, base_path = self.get_full_path(client_name, path)
            full_path = os.path.join(base_path, name) if name else base_path

            logger.info(f"Deleting folder: {full_path}")

            cmd = DingoCommandTemplate.Linux.remove_dir.format(path=full_path)
            self.last_command = cmd
            returncode, stdout, stderr = self.execute_command(host, cmd)
            log_command(logger, cmd, f"returncode={returncode}")

            if returncode != 0:
                return {'success': False, 'message': f"Failed to delete folder: {stderr}", 'output': stderr, 'command': cmd}

            return {'success': True, 'message': 'Folder deleted successfully', 'command': cmd}

        except Exception as e:
            return {'success': False, 'message': str(e)}
    
    @allure.step("重命名文件")
    def _step_rename_file(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """重命名文件"""
        try:
            client_name = params.get('client', 'fs1')
            path = params.get('path', '/')
            old_name = params.get('old_name', '')
            new_name = params.get('new_name', '')
            
            host, mount_path, base_path = self.get_full_path(client_name, path)
            old_path = os.path.join(base_path, old_name)
            new_path = os.path.join(base_path, new_name)
            
            logger.info(f"Renaming file: {old_path} -> {new_path}")
            
            cmd = DingoCommandTemplate.Linux.move.format(src=old_path, dst=new_path)
            returncode, stdout, stderr = self.execute_command(host, cmd)
            log_command(logger, cmd, f"returncode={returncode}")
            
            if returncode != 0:
                return {'success': False, 'message': f"Failed to rename file: {stderr}", 'output': stderr}
            
            return {'success': True, 'message': 'File renamed successfully'}
            
        except Exception as e:
            return {'success': False, 'message': str(e)}
    
    @allure.step("重命名目录")
    def _step_rename_folder(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """重命名目录"""
        try:
            client_name = params.get('client', 'fs1')
            path = params.get('path', '/')
            old_name = params.get('old_name', '')
            new_name = params.get('new_name', '')
            
            host, mount_path, base_path = self.get_full_path(client_name, path)
            old_path = os.path.join(base_path, old_name)
            new_path = os.path.join(base_path, new_name)
            
            logger.info(f"Renaming folder: {old_path} -> {new_path}")
            
            cmd = DingoCommandTemplate.Linux.move.format(src=old_path, dst=new_path)
            returncode, stdout, stderr = self.execute_command(host, cmd)
            log_command(logger, cmd, f"returncode={returncode}")
            
            if returncode != 0:
                return {'success': False, 'message': f"Failed to rename folder: {stderr}", 'output': stderr}
            
            return {'success': True, 'message': 'Folder renamed successfully'}
            
        except Exception as e:
            return {'success': False, 'message': str(e)}
    
    @allure.step("移动文件")
    def _step_move_file(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """移动文件"""
        try:
            client_name = params.get('client', 'fs1')
            src_path = params.get('src_path', '/')
            dst_path = params.get('dst_path', '/')
            filename = params.get('filename', '')
            
            host, mount_path, _ = self.get_full_path(client_name, '/')
            src_full = os.path.join(mount_path, src_path.lstrip('/'), filename)
            dst_full = os.path.join(mount_path, dst_path.lstrip('/'), filename)
            
            logger.info(f"Moving file: {src_full} -> {dst_full}")
            
            cmd = DingoCommandTemplate.Linux.move.format(src=src_full, dst=dst_full)
            returncode, stdout, stderr = self.execute_command(host, cmd)
            log_command(logger, cmd, f"returncode={returncode}")
            
            if returncode != 0:
                return {'success': False, 'message': f"Failed to move file: {stderr}", 'output': stderr}
            
            return {'success': True, 'message': 'File moved successfully'}

        except Exception as e:
            return {'success': False, 'message': str(e)}

    @allure.step("移动文件（期望成功）")
    def _step_move_file_success(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """移动/重命名文件（期望成功）"""
        try:
            source_client = params.get('source_client', 'fs1')
            source_path = params.get('source_path', '/')
            target_client = params.get('target_client', 'fs1')
            target_path = params.get('target_path', '/')

            # 获取源客户端的挂载点
            source_host, source_mount_path, _ = self.get_full_path(source_client, '/')
            source_full = os.path.join(source_mount_path, source_path.lstrip('/'))

            # 获取目标客户端的挂载点
            target_host, target_mount_path, _ = self.get_full_path(target_client, '/')
            target_full = os.path.join(target_mount_path, target_path.lstrip('/'))

            logger.info(f"Moving file: {source_full} -> {target_full}")

            command_history = []

            # 跨客户端也支持直接使用 mv 命令
            cmd = DingoCommandTemplate.Linux.move.format(src=source_full, dst=target_full)
            self.last_command = cmd
            returncode, stdout, stderr = self.execute_command(source_host, cmd)
            log_command(logger, cmd, f"returncode={returncode}")
            command_history.append({
                'command': cmd,
                'returncode': returncode,
                'stdout': stdout,
                'stderr': stderr
            })

            if returncode != 0:
                return {'success': False, 'message': f"Failed to move file: {stderr}", 'output': stderr, 'command_history': command_history}

            return {'success': True, 'message': 'File moved successfully', 'command_history': command_history}

        except Exception as e:
            return {'success': False, 'message': str(e)}

    @allure.step("移动文件（期望失败）")
    def _step_move_file_fail(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """移动/重命名文件（期望失败）"""
        try:
            source_client = params.get('source_client', 'fs1')
            source_path = params.get('source_path', '/')
            target_client = params.get('target_client', 'fs1')
            target_path = params.get('target_path', '/')

            # 获取源客户端的挂载点
            source_host, source_mount_path, _ = self.get_full_path(source_client, '/')
            source_full = os.path.join(source_mount_path, source_path.lstrip('/'))

            # 获取目标客户端的挂载点
            target_host, target_mount_path, _ = self.get_full_path(target_client, '/')
            target_full = os.path.join(target_mount_path, target_path.lstrip('/'))

            logger.info(f"Moving file (expecting failure): {source_full} -> {target_full}")

            # 跨客户端也支持直接使用 mv 命令
            cmd = DingoCommandTemplate.Linux.move.format(src=source_full, dst=target_full)
            self.last_command = cmd
            returncode, stdout, stderr = self.execute_command(source_host, cmd)
            log_command(logger, cmd, f"returncode={returncode}")

            if returncode == 0:
                return {'success': False, 'message': f"File moved unexpectedly (should have failed): {target_full}"}

            # 验证 verify.result 字段
            if verify:
                for key, expected_value in verify.items():
                    if key == 'result':
                        # 通用 result 验证：检查返回是否包含 expected_value
                        if expected_value in stdout or expected_value in stderr:
                            logger.info(f"Move file fail verification passed: output contains '{expected_value}'")
                            return {'success': True, 'message': f'Move file failed as expected with result containing {expected_value}', 'output': stdout}
                        else:
                            logger.error(f"Move file fail verification failed: output does not contain '{expected_value}'")
                            return {'success': False, 'message': f"Expected '{expected_value}' but got: {stdout} {stderr}"}

            return {'success': True, 'message': 'File move failed as expected', 'command': cmd}

        except Exception as e:
            return {'success': False, 'message': str(e)}

    @allure.step("移动目录")
    def _step_move_folder(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """移动目录"""
        try:
            client_name = params.get('client', 'fs1')
            src_path = params.get('src_path', '/')
            dst_path = params.get('dst_path', '/')
            foldername = params.get('foldername', '')
            
            host, mount_path, _ = self.get_full_path(client_name, '/')
            src_full = os.path.join(mount_path, src_path.lstrip('/'), foldername)
            dst_full = os.path.join(mount_path, dst_path.lstrip('/'), foldername)
            
            logger.info(f"Moving folder: {src_full} -> {dst_full}")
            
            cmd = DingoCommandTemplate.Linux.move.format(src=src_full, dst=dst_full)
            returncode, stdout, stderr = self.execute_command(host, cmd)
            log_command(logger, cmd, f"returncode={returncode}")
            
            if returncode != 0:
                return {'success': False, 'message': f"Failed to move folder: {stderr}", 'output': stderr}
            
            return {'success': True, 'message': 'Folder moved successfully'}
            
        except Exception as e:
            return {'success': False, 'message': str(e)}
    
    @allure.step("复制文件")
    def _step_copy_file(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """复制文件"""
        try:
            client_name = params.get('client', 'fs1')
            src_path = params.get('src_path', '/')
            dst_path = params.get('dst_path', '/')
            filename = params.get('filename', '')
            
            host, mount_path, _ = self.get_full_path(client_name, '/')
            src_full = os.path.join(mount_path, src_path.lstrip('/'), filename)
            dst_full = os.path.join(mount_path, dst_path.lstrip('/'), filename)
            
            logger.info(f"Copying file: {src_full} -> {dst_full}")

            # 检查源路径是文件还是目录，使用 -r 标志复制目录
            check_dir_cmd = f"test -d {src_full}"
            returncode, stdout, stderr = self.execute_command(host, check_dir_cmd)
            is_directory = (returncode == 0)

            if is_directory:
                cmd = DingoCommandTemplate.Linux.copy_dir.format(src=src_full, dst=dst_full)
            else:
                cmd = DingoCommandTemplate.Linux.copy_file.format(src=src_full, dst=dst_full)
            returncode, stdout, stderr = self.execute_command(host, cmd)
            log_command(logger, cmd, f"returncode={returncode}")
            
            if returncode != 0:
                return {'success': False, 'message': f"Failed to copy file: {stderr}", 'output': stderr}
            
            return {'success': True, 'message': 'File copied successfully'}

        except Exception as e:
            return {'success': False, 'message': str(e)}

    @allure.step("复制文件（期望成功）")
    def _step_copy_file_success(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """复制文件 - 期望成功"""
        try:
            # 支持跨客户端复制
            source_client_name = params.get('source_client', params.get('client', 'fs1'))
            source_path = params.get('source_path', '/')
            source_file = params.get('source_file', '')

            target_client_name = params.get('target_client', params.get('client', 'fs1'))
            target_path = params.get('target_path', '/')
            target_file = params.get('target_file', source_file)

            # 获取源文件路径
            source_client = self.get_client_by_name(source_client_name)
            if not source_client:
                return {'success': False, 'message': f"Source client '{source_client_name}' not found"}
            _, source_mount_path, _ = self.get_full_path(source_client_name, '/')

            # 如果 source_path 以 / 开头且包含文件名（即包含 . 或不是目录格式），则直接使用
            # 否则分别拼接 source_path 和 source_file
            if source_path.startswith('/') and ('.' in os.path.basename(source_path) or not source_file):
                # source_path 是完整路径
                src_full = os.path.join(source_mount_path, source_path.lstrip('/'))
            else:
                # 分别拼接路径和文件名
                src_full = os.path.join(source_mount_path, source_path.lstrip('/'), source_file)

            # 获取目标文件路径
            target_client = self.get_client_by_name(target_client_name)
            if not target_client:
                return {'success': False, 'message': f"Target client '{target_client_name}' not found"}
            host, target_mount_path, _ = self.get_full_path(target_client_name, '/')

            # 同样的逻辑处理 target_path 和 target_file
            if target_path.startswith('/') and ('.' in os.path.basename(target_path) or not target_file):
                dst_full = os.path.join(target_mount_path, target_path.lstrip('/'))
            else:
                dst_full = os.path.join(target_mount_path, target_path.lstrip('/'), target_file)

            logger.info(f"Copying file: {src_full} -> {dst_full}")

            # 检查源路径是文件还是目录，使用 -r 标志复制目录
            check_dir_cmd = f"test -d {src_full}"
            returncode, stdout, stderr = self.execute_command(host, check_dir_cmd)
            is_directory = (returncode == 0)

            if is_directory:
                cmd = DingoCommandTemplate.Linux.copy_dir.format(src=src_full, dst=dst_full)
            else:
                cmd = DingoCommandTemplate.Linux.copy_file.format(src=src_full, dst=dst_full)
            self.last_command = cmd
            returncode, stdout, stderr = self.execute_command(host, cmd)
            log_command(logger, cmd, f"returncode={returncode}")

            if returncode != 0:
                return {'success': False, 'message': f"Failed to copy file: {stderr}", 'output': stderr, 'command': cmd}

            return {'success': True, 'message': 'File copied successfully', 'command': cmd}

        except Exception as e:
            return {'success': False, 'message': str(e)}

    @allure.step("复制文件（期望失败）")
    def _step_copy_file_fail(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """复制文件 - 期望失败"""
        try:
            # 支持跨客户端复制
            source_client_name = params.get('source_client', params.get('client', 'fs1'))
            source_path = params.get('source_path', '/')
            source_file = params.get('source_file', '')

            target_client_name = params.get('target_client', params.get('client', 'fs1'))
            target_path = params.get('target_path', '/')
            target_file = params.get('target_file', source_file)

            # 获取源文件路径
            source_client = self.get_client_by_name(source_client_name)
            if not source_client:
                return {'success': False, 'message': f"Source client '{source_client_name}' not found"}
            _, source_mount_path, _ = self.get_full_path(source_client_name, '/')

            # 如果 source_path 以 / 开头且包含文件名，则直接使用
            if source_path.startswith('/') and ('.' in os.path.basename(source_path) or not source_file):
                src_full = os.path.join(source_mount_path, source_path.lstrip('/'))
            else:
                src_full = os.path.join(source_mount_path, source_path.lstrip('/'), source_file)

            # 获取目标文件路径
            target_client = self.get_client_by_name(target_client_name)
            if not target_client:
                return {'success': False, 'message': f"Target client '{target_client_name}' not found"}
            host, target_mount_path, _ = self.get_full_path(target_client_name, '/')

            # 同样的逻辑处理 target_path 和 target_file
            if target_path.startswith('/') and ('.' in os.path.basename(target_path) or not target_file):
                dst_full = os.path.join(target_mount_path, target_path.lstrip('/'))
            else:
                dst_full = os.path.join(target_mount_path, target_path.lstrip('/'), target_file)

            logger.info(f"Copying file (expecting failure): {src_full} -> {dst_full}")

            # 检查源路径是文件还是目录，使用 -r 标志复制目录
            check_dir_cmd = f"test -d {src_full}"
            returncode_check, stdout_check, stderr_check = self.execute_command(host, check_dir_cmd)
            is_directory = (returncode_check == 0)

            if is_directory:
                cmd = DingoCommandTemplate.Linux.copy_dir.format(src=src_full, dst=dst_full)
            else:
                cmd = DingoCommandTemplate.Linux.copy_file.format(src=src_full, dst=dst_full)
            self.last_command = cmd
            returncode, stdout, stderr = self.execute_command(host, cmd)
            log_command(logger, cmd, f"returncode={returncode}")

            if returncode == 0:
                return {'success': False, 'message': f"File copied unexpectedly (should have failed): {dst_full}"}

            return {'success': True, 'message': 'File copy failed as expected', 'command': cmd}

        except Exception as e:
            return {'success': False, 'message': str(e)}

    @allure.step("复制目录")
    def _step_copy_folder(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """复制目录"""
        try:
            client_name = params.get('client', 'fs1')
            src_path = params.get('src_path', '/')
            dst_path = params.get('dst_path', '/')
            foldername = params.get('foldername', '')
            
            host, mount_path, _ = self.get_full_path(client_name, '/')
            src_full = os.path.join(mount_path, src_path.lstrip('/'), foldername)
            dst_full = os.path.join(mount_path, dst_path.lstrip('/'), foldername)
            
            logger.info(f"Copying folder: {src_full} -> {dst_full}")
            
            cmd = DingoCommandTemplate.Linux.copy_dir.format(src=src_full, dst=dst_full)
            returncode, stdout, stderr = self.execute_command(host, cmd)
            log_command(logger, cmd, f"returncode={returncode}")
            
            if returncode != 0:
                return {'success': False, 'message': f"Failed to copy folder: {stderr}", 'output': stderr}
            
            return {'success': True, 'message': 'Folder copied successfully'}
            
        except Exception as e:
            return {'success': False, 'message': str(e)}
    
    @allure.step("编辑文件")
    def _step_edit_file(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """编辑文件（追加数据）"""
        try:
            client_name = params.get('client', 'fs1')
            path = params.get('path', '/')
            filename = params.get('filename', '')
            append_size = params.get('append_size', '1M')
            
            host, mount_path, base_path = self.get_full_path(client_name, path)
            full_path = os.path.join(base_path, filename)
            
            logger.info(f"Editing file: {full_path}, appending {append_size}")
            
            size_bytes = self.parse_size_to_bytes(append_size)
            cmd = DingoCommandTemplate.Linux.append_file.format(
                path=full_path,
                bs="1M",
                count=size_bytes // (1024*1024)
            )
            returncode, stdout, stderr = self.execute_command(host, cmd)
            log_command(logger, cmd, f"returncode={returncode}")
            
            if returncode != 0:
                return {'success': False, 'message': f"Failed to edit file: {stderr}", 'output': stderr}
            
            return {'success': True, 'message': 'File edited successfully'}
            
        except Exception as e:
            return {'success': False, 'message': str(e)}

    @allure.step("创建硬链接（期望成功）")
    def _step_create_hard_link_success(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """创建硬链接 - 期望成功"""
        try:
            client_name = params.get('client', 'fs1')
            source_path = params.get('source_path', '/')
            source_file = params.get('source_file', '')
            target_path = params.get('target_path', '/')
            target_file = params.get('target_file', '')

            # 获取源文件的完整路径
            host, mount_path, base_path = self.get_full_path(client_name, source_path)
            src_path = os.path.join(base_path, source_file)

            # 获取目标文件的完整路径
            _, _, target_base_path = self.get_full_path(client_name, target_path)
            link_path = os.path.join(target_base_path, target_file)

            logger.info(f"Creating hard link: {src_path} -> {link_path}")

            cmd = DingoCommandTemplate.Linux.hard_link.format(src=src_path, link=link_path)
            self.last_command = cmd
            returncode, stdout, stderr = self.execute_command(host, cmd)
            log_command(logger, cmd, f"returncode={returncode}")

            if returncode != 0:
                return {'success': False, 'message': f"Failed to create hard link: {stderr}", 'output': stderr, 'command': cmd}

            return {'success': True, 'message': 'Hard link created successfully', 'command': cmd}

        except Exception as e:
            return {'success': False, 'message': str(e)}

    @allure.step("创建硬链接（期望失败）")
    def _step_create_hard_link_fail(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """创建硬链接 - 期望失败"""
        try:
            client_name = params.get('client', 'fs1')
            source_path = params.get('source_path', '/')
            source_file = params.get('source_file', '')
            target_path = params.get('target_path', '/')
            target_file = params.get('target_file', '')

            # 获取源文件的完整路径
            host, mount_path, base_path = self.get_full_path(client_name, source_path)
            src_path = os.path.join(base_path, source_file)

            # 获取目标文件的完整路径
            _, _, target_base_path = self.get_full_path(client_name, target_path)
            link_path = os.path.join(target_base_path, target_file)

            logger.info(f"Creating hard link (expecting failure): {src_path} -> {link_path}")

            cmd = DingoCommandTemplate.Linux.hard_link.format(src=src_path, link=link_path)
            self.last_command = cmd
            returncode, stdout, stderr = self.execute_command(host, cmd)
            log_command(logger, cmd, f"returncode={returncode}")

            if returncode == 0:
                return {'success': False, 'message': f"Hard link created unexpectedly (should have failed): {link_path}"}

            return {'success': True, 'message': 'Hard link creation failed as expected', 'command': cmd}

        except Exception as e:
            return {'success': False, 'message': str(e)}

    @allure.step("创建硬链接")
    def _step_create_hard_link(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """创建硬链接"""
        try:
            client_name = params.get('client', 'fs1')
            path = params.get('path', '/')
            src_file = params.get('src_file', '')
            link_name = params.get('link_name', '')

            host, mount_path, base_path = self.get_full_path(client_name, path)
            src_path = os.path.join(base_path, src_file)
            link_path = os.path.join(base_path, link_name)

            logger.info(f"Creating hard link: {src_path} -> {link_path}")

            cmd = DingoCommandTemplate.Linux.hard_link.format(src=src_path, link=link_path)
            self.last_command = cmd
            returncode, stdout, stderr = self.execute_command(host, cmd)
            log_command(logger, cmd, f"returncode={returncode}")

            if returncode != 0:
                return {'success': False, 'message': f"Failed to create hard link: {stderr}", 'output': stderr}

            return {'success': True, 'message': 'Hard link created successfully'}

        except Exception as e:
            return {'success': False, 'message': str(e)}

    @allure.step("创建符号链接")
    @allure.step("创建符号链接（期望成功）")
    def _step_create_symbolic_link_success(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """创建符号链接 - 期望成功"""
        try:
            client_name = params.get('client', 'fs1')
            # 支持 path/src_file/link_name 或 source_path/source_file/target_path/target_file
            path = params.get('path', '/')
            src_file = params.get('src_file') or params.get('source_file', '')
            link_name = params.get('link_name') or params.get('target_file', '')
            target_path = params.get('target_path')

            host, mount_path, base_path = self.get_full_path(client_name, path)

            # 如果提供了 target_path，使用它来确定目标基础路径
            if target_path:
                _, _, target_base_path = self.get_full_path(client_name, target_path)
                src_path = os.path.join(base_path, src_file)
                link_path = os.path.join(target_base_path, link_name)
            else:
                src_path = os.path.join(base_path, src_file)
                link_path = os.path.join(base_path, link_name)

            logger.info(f"Creating symbolic link: {src_path} -> {link_path}")

            cmd = DingoCommandTemplate.Linux.symbolic_link.format(src=src_path, link=link_path)
            self.last_command = cmd
            returncode, stdout, stderr = self.execute_command(host, cmd)
            log_command(logger, cmd, f"returncode={returncode}")

            if returncode != 0:
                return {'success': False, 'message': f"Failed to create symbolic link: {stderr}", 'output': stderr, 'command': cmd}

            return {'success': True, 'message': 'Symbolic link created successfully', 'command': cmd}

        except Exception as e:
            return {'success': False, 'message': str(e)}

    @allure.step("创建符号链接（期望失败）")
    def _step_create_symbolic_link_fail(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """创建符号链接 - 期望失败"""
        try:
            client_name = params.get('client', 'fs1')
            # 支持 path/src_file/link_name 或 source_path/source_file/target_path/target_file
            path = params.get('path', '/')
            src_file = params.get('src_file') or params.get('source_file', '')
            link_name = params.get('link_name') or params.get('target_file', '')
            target_path = params.get('target_path')

            host, mount_path, base_path = self.get_full_path(client_name, path)

            # 如果提供了 target_path，使用它来确定目标基础路径
            if target_path:
                _, _, target_base_path = self.get_full_path(client_name, target_path)
                src_path = os.path.join(base_path, src_file)
                link_path = os.path.join(target_base_path, link_name)
            else:
                src_path = os.path.join(base_path, src_file)
                link_path = os.path.join(base_path, link_name)

            logger.info(f"Creating symbolic link (expecting failure): {src_path} -> {link_path}")

            cmd = DingoCommandTemplate.Linux.symbolic_link.format(src=src_path, link=link_path)
            self.last_command = cmd
            returncode, stdout, stderr = self.execute_command(host, cmd)
            log_command(logger, cmd, f"returncode={returncode}")

            if returncode == 0:
                return {'success': False, 'message': f"Symbolic link created unexpectedly (should have failed): {link_path}"}

            return {'success': True, 'message': 'Symbolic link creation failed as expected', 'command': cmd}

        except Exception as e:
            return {'success': False, 'message': str(e)}

    @allure.step("等待")
    def _step_sleep(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """等待指定秒数"""
        try:
            sleep_seconds = params.get('sleep_second', 1)
            logger.info(f"Sleeping for {sleep_seconds} seconds...")
            import time
            time.sleep(sleep_seconds)
            return {'success': True, 'message': f'Slept for {sleep_seconds} seconds'}
        except Exception as e:
            return {'success': False, 'message': str(e)}

    def _step_create_symbolic_link(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        """创建符号链接"""
        try:
            client_name = params.get('client', 'fs1')
            path = params.get('path', '/')
            src_file = params.get('src_file', '')
            link_name = params.get('link_name', '')

            host, mount_path, base_path = self.get_full_path(client_name, path)
            src_path = os.path.join(base_path, src_file)
            link_path = os.path.join(base_path, link_name)

            logger.info(f"Creating symbolic link: {src_path} -> {link_path}")

            cmd = DingoCommandTemplate.Linux.symbolic_link.format(src=src_path, link=link_path)
            self.last_command = cmd
            returncode, stdout, stderr = self.execute_command(host, cmd)
            log_command(logger, cmd, f"returncode={returncode}")

            if returncode != 0:
                return {'success': False, 'message': f"Failed to create symbolic link: {stderr}", 'output': stderr}

            return {'success': True, 'message': 'Symbolic link created successfully'}

        except Exception as e:
            return {'success': False, 'message': str(e)}


def run_quota_test(env_name: str, test_case_path: str, dry_run: bool = False) -> TestResult:
    """
    运行单个quota测试用例（向后兼容接口）
    
    Args:
        env_name: 环境名称
        test_case_path: 测试用例YAML文件路径
        dry_run: 是否dry-run模式
    
    Returns:
        TestResult对象
    """
    command_executor.set_dry_run(dry_run)
    
    env = parse_environment(env_name)
    if not env:
        raise ValueError(f"Environment '{env_name}' not found")
    
    executor = QuotaTestExecutor(env)
    result = executor.run_test_case(test_case_path)
    
    return result


def load_test_case(test_case_path: str) -> TestCase:
    """Load one quota testcase using the historical module-level helper."""
    return QuotaTestExecutor(None).load_test_case(test_case_path)

"""基础测试执行器抽象类"""

import os
import re
import yaml
import time
from abc import ABC, abstractmethod
from typing import Dict, List, Optional, Any, Tuple, Callable
from datetime import datetime

from src.config.models import EnvironmentConfig, ClientConfig
from src.config.logger import get_logger, log_command
from src.test_runner.models import TestCase, TestResult, StepResult
from src.test_runner import command_executor

logger = get_logger("base_executor")


class BaseExecutor(ABC):
    """基础测试执行器抽象类"""
    
    def __init__(self, env: EnvironmentConfig):
        self.env = env
        self.mds_addr = env.mds_addr if env else ""
        self.mds_host = env.mds_addr.split(',')[0].split(':')[0] if env and env.mds_addr else ""
        self.dingo_tool_path = env.dingo_tool_path if env else "/usr/local/bin/dingo"
        self.run_as_user = env.run_as_user if env and env.run_as_user else ""
        self.cleanup_on_failure = False
    
    @abstractmethod
    def get_step_handlers(self) -> Dict[str, Callable]:
        pass
    
    @abstractmethod
    def get_testcase_dir(self) -> str:
        pass
    
    def load_test_case(self, yaml_path: str) -> TestCase:
        """从YAML文件加载测试用例，支持 include 步骤展开"""
        with open(yaml_path, 'r', encoding='utf-8') as f:
            data = yaml.safe_load(f)

        steps = self._expand_steps(data.get('steps', []))
        reserved_keys = {'case_name', 'desc', 'steps'}
        metadata = {
            key: value
            for key, value in data.items()
            if key not in reserved_keys
        }

        return TestCase(
            case_name=data.get('case_name', ''),
            desc=data.get('desc', ''),
            steps=steps,
            metadata=metadata,
        )

    def _expand_steps(self, steps: list) -> list:
        """展开步骤列表中的 include 指令为实际步骤

        include 路径相对于当前模块的 testcase 根目录，例如：
            - include: common/rw_verify_and_umount.yaml
        """
        project_root = self._get_project_root()
        testcase_root = os.path.join(project_root, self.get_testcase_dir())

        expanded = []
        for step in steps:
            if 'include' in step:
                include_path = os.path.join(testcase_root, step['include'])
                with open(include_path, 'r', encoding='utf-8') as f:
                    included = yaml.safe_load(f)
                # 支持两种格式：纯列表 或 带 steps 键的 dict
                if isinstance(included, list):
                    expanded.extend(included)
                else:
                    expanded.extend(included.get('steps', []))
            else:
                expanded.append(step)
        return expanded

    @staticmethod
    def _get_project_root() -> str:
        """获取项目根目录（含 testcases/ 的最近祖先目录）"""
        current = os.path.dirname(os.path.abspath(__file__))
        while current != '/':
            if os.path.exists(os.path.join(current, 'testcases')):
                return current
            current = os.path.dirname(current)
        return os.getcwd()
    
    def run_test_case(self, case_path: str) -> TestResult:
        """执行单个测试用例"""
        test_case = self.load_test_case(case_path)
        
        result = TestResult(
            case_name=test_case.case_name,
            case_path=case_path,
            start_time=datetime.now()
        )
        
        logger.info(f"Running test case: {test_case.case_name}")
        logger.info(f"Description: {test_case.desc}")
        logger.info("=" * 80)

        for step_index, step in enumerate(test_case.steps, 1):
            step_name = step.get('step_name', '')
            step_desc = step.get('desc', '')
            params = step.get('parameter', {})
            verify = step.get('verify', {})

            logger.info(f">>> START STEP [{step_index}/{len(test_case.steps)}]: {step_name}")
            logger.info(f"    Description: {step_desc}")
            logger.info("-" * 80)
            
            step_start = time.time()
            
            try:
                step_result_dict = self.execute_step(step_name, params, verify)
                step_duration = time.time() - step_start

                step_result = StepResult(
                    step_index=step_index,
                    step_name=step_name,
                    desc=step_desc,
                    success=step_result_dict['success'],
                    message=step_result_dict.get('message', ''),
                    output=step_result_dict.get('output', ''),
                    command=step_result_dict.get('command', ''),
                    duration=step_duration,
                    command_history=step_result_dict.get("command_history", [])
                )
                result.step_results.append(step_result)
                
                if not step_result.success:
                    result.success = False
                    result.error_message = f"Step {step_index} ({step_name}) failed: {step_result.message}"
                    logger.error(f"!!! STEP [{step_index}] FAILED: {step_result.message}")
                    logger.error(f">>> STOPPING test case execution")
                    logger.info("=" * 80)
                    break
                else:
                    logger.info(f"<<< END STEP [{step_index}]: SUCCESS ({step_result.duration:.2f}s)")
                    logger.info("-" * 80)
                    
            except Exception as e:
                step_duration = time.time() - step_start
                step_result = StepResult(
                    step_index=step_index,
                    step_name=step_name,
                    desc=step_desc,
                    success=False,
                    message=str(e),
                    output='',
                    command='',
                    duration=step_duration,
                    command_history=list(getattr(self, "command_history", []))
                )
                result.step_results.append(step_result)
                result.success = False
                result.error_message = f"Step {step_index} ({step_name}) exception: {str(e)}"
                logger.error(f"\n!!! STEP [{step_index}] EXCEPTION: {e}")
                logger.error(f">>> STOPPING test case execution")
                logger.info("=" * 80)
                break
        
        result.end_time = datetime.now()
        result.duration = (result.end_time - result.start_time).total_seconds()

        logger.info("=" * 80)
        if result.success:
            logger.info(f">>> TEST CASE PASSED: {test_case.case_name} (duration: {result.duration:.2f}s)")
        else:
            logger.error(f">>> TEST CASE FAILED: {test_case.case_name} (duration: {result.duration:.2f}s)")
        logger.info("=" * 80)

        return result
    
    def execute_step(self, step_name: str, params: Dict[str, Any], verify: Dict[str, Any]) -> Dict[str, Any]:
        """执行单个测试步骤"""
        handlers = self.get_step_handlers()
        handler = handlers.get(step_name)

        if not handler:
            return {'success': False, 'message': f"Unknown step type: {step_name}"}

        # 清空命令历史
        if hasattr(self, 'command_history'):
            self.command_history = []

        result = handler(params, verify)

        # 如果有命令历史，添加到 result 中
        if hasattr(self, 'command_history') and self.command_history:
            result['command_history'] = self.command_history

        # 如果执行器有 last_command 且 result 没有 command，添加到结果中
        if hasattr(self, 'last_command') and self.last_command and 'command' not in result:
            result['command'] = self.last_command

        # 重置 last_command
        if hasattr(self, 'last_command'):
            self.last_command = ""

        return result
    
    def get_client_by_name(self, client_name: str) -> Optional[ClientConfig]:
        """根据名称获取客户端配置（fs1, fs2, ...）"""
        if not self.env or not self.env.clients:
            return None
        
        index = 0
        if client_name.startswith('fs'):
            try:
                index = int(client_name[2:]) - 1
            except ValueError:
                index = 0
        
        if 0 <= index < len(self.env.clients):
            return self.env.clients[index]
        return None
    
    def get_client_host(self, client: ClientConfig) -> str:
        """获取客户端主机地址"""
        return client.host
    
    def get_mount_path(self, client: ClientConfig) -> str:
        """获取客户端完整挂载路径"""
        if not client.mount_path:
            return ""

        # 如果 mount_path 已经包含完整路径（以数字日期时间戳结尾，如 quota-test-1-26-04-13-16-30-05_126）
        # 则直接返回，不追加后缀
        mount_path_base = client.mount_path.rstrip('/')
        if mount_path_base.split('_')[-1].replace('.', '').replace('-', '').isdigit():
            # mount_path 已经是完整路径（如 quota-test-1-26-04-13-16-30-05_126）
            return mount_path_base

        # 否则按原有逻辑追加后缀
        host_suffix = client.host.split('.')[-1] if '.' in client.host else client.host
        client_count = getattr(client, 'client_count', 1)
        index_suffix = f"{host_suffix}_0" if client_count > 1 else host_suffix

        return os.path.join(mount_path_base, f"{client.fs_name}_{index_suffix}")
    
    def get_full_path(self, client_name: str, path: str) -> Tuple[str, str, str]:
        """获取完整路径"""
        client = self.get_client_by_name(client_name)
        if not client:
            raise ValueError(f"Client '{client_name}' not found")
        
        host = self.get_client_host(client)
        mount_path = self.get_mount_path(client)
        
        if path.startswith('/'):
            full_path = os.path.join(mount_path, path.lstrip('/'))
        else:
            full_path = os.path.join(mount_path, path)
        
        return host, mount_path, full_path
    
    @staticmethod
    def parse_size_to_bytes(size_str: str) -> int:
        """解析大小字符串到字节数"""
        size_str = size_str.strip().upper()
        
        units = {
            'K': 1024, 'KB': 1024,
            'M': 1024 ** 2, 'MB': 1024 ** 2,
            'G': 1024 ** 3, 'GB': 1024 ** 3,
            'T': 1024 ** 4, 'TB': 1024 ** 4,
            'P': 1024 ** 5, 'PB': 1024 ** 5,
        }
        
        match = re.match(r'^(\d+(?:\.\d+)?)\s*([A-Z]*)$', size_str)
        if not match:
            raise ValueError(f"Invalid size format: {size_str}")
        
        value = float(match.group(1))
        unit = match.group(2)
        
        if unit in units:
            return int(value * units[unit])
        return int(value)
    
    def execute_command(self, host: str, command: str, timeout: int = 300) -> Tuple[int, str, str]:
        """执行命令"""
        return command_executor.execute_command(
            host,
            command,
            timeout=timeout,
            run_as_user=self.run_as_user,
        )

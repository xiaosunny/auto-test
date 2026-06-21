"""Allure报告集成"""

import os
import allure
from allure import attachment_type
from typing import Optional

from src.test_runner.models import TestCase, TestResult, StepResult
from src.config.logger import get_logger

logger = get_logger("allure_reporter")


class AllureReporter:
    """Allure报告集成"""
    
    @staticmethod
    def start_test_case(case: TestCase):
        """开始测试用例 - 设置allure动态属性"""
        allure.dynamic.title(case.case_name)
        allure.dynamic.description(case.desc)
    
    @staticmethod
    def record_step(step_result: StepResult):
        """记录步骤结果到allure"""
        with allure.step(f"Step {step_result.step_index}: {step_result.step_name} - {step_result.desc}"):
            allure.attach(
                step_result.desc,
                name="Description",
                attachment_type=attachment_type.TEXT
            )
            
            status = "passed" if step_result.success else "failed"
            allure.attach(
                f"Status: {status}\nDuration: {step_result.duration:.2f}s",
                name="Execution Info",
                attachment_type=attachment_type.TEXT
            )
            
            if step_result.output:
                allure.attach(
                    step_result.output,
                    name="Output",
                    attachment_type=attachment_type.TEXT
                )
            
            if not step_result.success and step_result.message:
                allure.attach(
                    step_result.message,
                    name="Error Message",
                    attachment_type=attachment_type.TEXT
                )
    
    @staticmethod
    def attach_command(command: str, output: str = "", error: str = ""):
        """附加命令执行信息"""
        allure.attach(command, name="Command", attachment_type=attachment_type.TEXT)
        
        if output:
            allure.attach(output, name="Stdout", attachment_type=attachment_type.TEXT)
        
        if error:
            allure.attach(error, name="Stderr", attachment_type=attachment_type.TEXT)
    
    @staticmethod
    def attach_file(file_path: str, name: str = "File"):
        """附加文件内容"""
        if os.path.exists(file_path):
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()
            allure.attach(content, name=name, attachment_type=attachment_type.TEXT)
    
    @staticmethod
    def record_test_result(result: TestResult):
        """记录测试用例结果到allure"""
        allure.attach(
            f"Case Path: {result.case_path}\n"
            f"Duration: {result.duration:.2f}s\n"
            f"Start Time: {result.start_time}\n"
            f"End Time: {result.end_time}",
            name="Test Info",
            attachment_type=attachment_type.TEXT
        )
        
        for step_result in result.step_results:
            AllureReporter.record_step(step_result)
    
    @staticmethod
    def add_environment_info(env_name: str, mds_addr: str, dingo_tool_path: str):
        """添加环境信息到报告"""
        allure.attach(
            f"Environment: {env_name}\n"
            f"MDS Address: {mds_addr}\n"
            f"Dingo Tool Path: {dingo_tool_path}",
            name="Environment",
            attachment_type=attachment_type.TEXT
        )

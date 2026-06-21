"""公共数据模型"""

from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional
from datetime import datetime


@dataclass
class TestCase:
    """测试用例定义"""
    case_name: str = ""
    desc: str = ""
    steps: List[Dict[str, Any]] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class StepResult:
    """步骤执行结果"""
    step_index: int = 0
    step_name: str = ""
    desc: str = ""
    success: bool = True
    message: str = ""
    output: str = ""
    command: str = ""  # 执行的命令
    duration: float = 0.0
    command_history: List[Dict[str, Any]] = field(default_factory=list)


@dataclass
class TestResult:
    """测试用例执行结果"""
    case_name: str = ""
    case_path: str = ""
    success: bool = True
    step_results: List[StepResult] = field(default_factory=list)
    error_message: str = ""
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None
    duration: float = 0.0


@dataclass
class SuiteResult:
    """测试套件执行结果"""
    env_name: str = ""
    total_cases: int = 0
    passed: int = 0
    failed: int = 0
    skipped: int = 0
    results: List[TestResult] = field(default_factory=list)
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None
    duration: float = 0.0

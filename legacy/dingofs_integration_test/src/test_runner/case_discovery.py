"""测试用例自动发现"""

import os
from typing import Dict, Iterable, List, Optional, Tuple

import yaml

from src.config.logger import get_logger

logger = get_logger("case_discovery")


class CaseDiscovery:
    """测试用例自动发现"""

    RUN_LEVEL_ORDER = {
        'smoke': 0,
        'regression': 1,
        'nightly': 2,
    }
    
    TEST_MODULES = {
        'quota': 'testcases/quota_test_cases',
        'client': 'testcases/client_test_cases',
        'cache_node': 'testcases/cache_node_test_cases',
        'fault': 'testcases/fault_test_cases',
        'performance': 'testcases/performance_test_cases',
        'stability': 'testcases/stability_test_cases',
    }
    
    @classmethod
    def get_test_modules(cls) -> Dict[str, str]:
        """获取所有测试模块映射"""
        return cls.TEST_MODULES.copy()
    
    @classmethod
    def discover_cases(
        cls,
        testcase_dir: str,
        case_filter: str = None,
        run_level=None,
    ) -> List[str]:
        """
        发现所有测试用例
        
        Args:
            testcase_dir: 测试用例根目录
            case_filter: 用例过滤器（目录名或文件名）
        
        Returns:
            YAML文件路径列表（绝对路径）
        """
        project_root = cls._get_project_root()
        full_testcase_dir = os.path.join(project_root, testcase_dir)
        
        if not os.path.exists(full_testcase_dir):
            logger.warning(f"Test case directory not found: {full_testcase_dir}")
            return []
        
        if case_filter:
            filter_path = os.path.join(full_testcase_dir, case_filter)

            if filter_path.endswith('.yaml') and os.path.isfile(filter_path):
                if not cls._is_discoverable_case(filter_path):
                    logger.warning(f"Case filter is not a runnable testcase: {case_filter}")
                    return []
                return cls.filter_cases_by_run_level([filter_path], run_level)

            if os.path.isdir(filter_path):
                return cls.filter_cases_by_run_level(cls._find_yaml_files(filter_path), run_level)

            logger.warning(f"Case filter not found: {case_filter}")
            return []

        return cls.filter_cases_by_run_level(cls._find_yaml_files(full_testcase_dir), run_level)

    @classmethod
    def filter_cases_by_run_level(
        cls,
        case_paths: List[str],
        run_level=None,
    ) -> List[str]:
        """按回归执行层级过滤用例。

        精确匹配指定集合：
            smoke                  -> smoke
            regression             -> regression
            regression,nightly     -> regression + nightly
            smoke,regression       -> smoke + regression
        """
        run_levels, invalid_levels = cls._normalize_run_levels(run_level)
        if invalid_levels:
            logger.warning(
                f"Unknown run_level filter: {', '.join(invalid_levels)}; "
                f"allowed: {', '.join(cls.RUN_LEVEL_ORDER)}"
            )
            return []
        if not run_levels:
            return case_paths

        selected_levels = set(run_levels)
        filtered = []
        for case_path in case_paths:
            case_level = cls._load_case_run_level(case_path)
            if case_level is None:
                logger.warning(f"Skipping testcase without run_level: {case_path}")
                continue
            if case_level not in cls.RUN_LEVEL_ORDER:
                logger.warning(f"Skipping testcase with invalid run_level '{case_level}': {case_path}")
                continue
            if case_level in selected_levels:
                filtered.append(case_path)

        logger.info(
            f"Filtered {len(filtered)}/{len(case_paths)} test cases by run_level={','.join(run_levels)}"
        )
        return filtered

    @classmethod
    def _normalize_run_levels(cls, run_level) -> Tuple[List[str], List[str]]:
        if not run_level:
            return [], []

        if isinstance(run_level, str):
            raw_levels: Iterable[str] = run_level.split(',')
        else:
            raw_items = []
            for item in run_level:
                raw_items.extend(str(item).split(','))
            raw_levels = raw_items

        levels = []
        invalid_levels = []
        seen = set()
        for raw_level in raw_levels:
            level = str(raw_level).strip()
            if not level:
                continue
            if level not in cls.RUN_LEVEL_ORDER:
                invalid_levels.append(level)
                continue
            if level not in seen:
                seen.add(level)
                levels.append(level)
        return levels, invalid_levels

    @staticmethod
    def _load_case_run_level(case_path: str) -> Optional[str]:
        try:
            with open(case_path, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f) or {}
        except Exception as exc:
            logger.warning(f"Failed to load testcase metadata for run_level filter: {case_path}: {exc}")
            return None
        run_level = data.get('run_level')
        return str(run_level).strip() if run_level is not None else None
    
    @classmethod
    def _find_yaml_files(cls, directory: str) -> List[str]:
        """递归查找目录下所有YAML文件，跳过 common/ 等公共片段目录"""
        yaml_files = []

        # 跳过的目录名（存放 include 片段，非独立测试用例）
        skip_dirs = {'common'}

        for root, dirs, files in os.walk(directory):
            # 跳过公共片段目录
            dirs[:] = [d for d in dirs if d not in skip_dirs]
            for file in files:
                if file.endswith('.yaml') or file.endswith('.yml'):
                    case_path = os.path.join(root, file)
                    if cls._is_discoverable_case(case_path):
                        yaml_files.append(case_path)
                    else:
                        logger.info(f"Skipping non-case YAML file: {case_path}")
        
        yaml_files.sort()
        logger.info(f"Found {len(yaml_files)} test cases in {directory}")
        
        return yaml_files

    @staticmethod
    def _is_discoverable_case(case_path: str) -> bool:
        """Return False for comment-only placeholders and malformed non-case YAML."""
        try:
            with open(case_path, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f)
        except Exception as exc:
            logger.warning(f"Skipping unreadable testcase YAML: {case_path}: {exc}")
            return False

        return isinstance(data, dict) and isinstance(data.get('steps'), list)
    
    @classmethod
    def _get_project_root(cls) -> str:
        """获取项目根目录"""
        current = os.path.dirname(os.path.abspath(__file__))
        while current != '/':
            if os.path.exists(os.path.join(current, 'testcases')):
                return current
            current = os.path.dirname(current)
        
        return os.getcwd()

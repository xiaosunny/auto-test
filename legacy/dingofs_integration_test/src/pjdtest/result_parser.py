"""pjdtest result parser"""

import os


def parse_result(log_path: str) -> tuple[bool, str]:
    """解析 pjdtest 结果

    Args:
        log_path: 日志文件路径

    Returns:
        (is_passed, last_lines): 是否通过，最后几行内容（失败时）
    """
    if not os.path.exists(log_path):
        raise FileNotFoundError(f"日志文件不存在: {log_path}")

    with open(log_path, 'r') as f:
        content = f.read()

    # 检查成功标志
    if 'Result: PASS' in content or 'All tests successful' in content:
        return True, ""

    # 失败：提取最后几行
    lines = content.strip().split('\n')
    # 取最后4行（包括 Result: FAIL, Files=..., Result: FAIL）
    last_lines = '\n'.join(lines[-4:])

    return False, last_lines
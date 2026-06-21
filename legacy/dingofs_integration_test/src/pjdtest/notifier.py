"""pjdtest notifier for WeChat Work webhook"""

import os
import yaml
import requests

# Base directory - go up to project root from src/pjdtest
BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CONF_DIR = os.path.join(BASE_DIR, "conf")


def load_webhook_url() -> str:
    """从 env.yaml 读取 webhook_url

    Returns:
        Webhook URL

    Raises:
        ValueError: 未找到 webhook_url 配置
    """
    env_config_path = os.path.join(CONF_DIR, "env.yaml")
    with open(env_config_path, 'r') as f:
        configs = yaml.safe_load(f)
        # 遍历所有环境配置获取 webhook_url
        for env_name, config in configs.items():
            if 'webhook_url' in config:
                return config['webhook_url']
        raise ValueError("未找到 webhook_url 配置")


def send_notification(is_passed: bool, detail: str = ""):
    """发送企业微信通知

    Args:
        is_passed: 测试是否通过
        detail: 失败时的详情内容
    """
    webhook_url = load_webhook_url()

    if is_passed:
        content = "pjdtest全部通过"
    else:
        content = f"pjdtest fail\n{detail}"

    payload = {
        "msgtype": "text",
        "text": {
            "content": content
        }
    }

    response = requests.post(webhook_url, json=payload)
    response.raise_for_status()
"""Environment configuration parser for DingoFS"""

import os
import yaml
from typing import Dict, Any, Optional, List

from src.config.models import (
    StorageConfig,
    S3Config,
    RadosConfig,
    ClientConfig,
    RemoteCacheConfig,
    EnvironmentConfig,
)


# Base directory for configuration files
CONF_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "conf")


def load_yaml(file_path: str) -> Dict[str, Any]:
    """Load YAML configuration file"""
    with open(file_path, 'r') as f:
        # Use safe_load to avoid arbitrary code execution
        return yaml.safe_load(f)


def load_storage_configs() -> Dict[str, Any]:
    """Load all storage configurations from storage.yaml"""
    storage_file = os.path.join(CONF_DIR, "storage.yaml")
    return load_yaml(storage_file)


def load_env_configs() -> Dict[str, Any]:
    """Load all environment configurations.

    加载顺序（按优先级）：
    1. conf/env/ 子目录下的 *.yaml 文件
    2. conf/env_*.yaml 根目录文件
    3. 兜底：conf/env.yaml 单文件（遗留格式）

    同一来源内文件按字母序合并，重名 env 报错。
    """
    import glob as _glob

    def _load_files(files) -> Dict[str, Any]:
        merged: Dict[str, Any] = {}
        for file_path in sorted(files):
            data = load_yaml(file_path)
            if not data:
                continue
            for key in data:
                if key in merged:
                    raise ValueError(
                        f"Duplicate environment name '{key}' found in {file_path}. "
                        f"Already defined in a previously loaded file."
                    )
                merged[key] = data[key]
        return merged

    # 1. conf/env/ 子目录
    env_dir = os.path.join(CONF_DIR, "env")
    if os.path.isdir(env_dir):
        files = _glob.glob(os.path.join(env_dir, "*.yaml"))
        if files:
            return _load_files(files)

    # 2. conf/env_*.yaml 根目录
    root_files = _glob.glob(os.path.join(CONF_DIR, "env_*.yaml"))
    if root_files:
        return _load_files(root_files)

    # 3. 遗留单文件兜底
    return load_yaml(os.path.join(CONF_DIR, "env.yaml"))


# Fields that should NOT be inherited from base at root level (used for array expansion)
# These fields only come from override at root level, never from base
EXPAND_FIELDS = {'remote_cache_count', 'client_count'}


def merge_configs(base: Dict[str, Any], override: Dict[str, Any], is_root: bool = True) -> Dict[str, Any]:
    """
    Recursively merge base configuration with override configuration.
    Override values take precedence over base values.
    For dict types, perform deep merge.
    For lists, try to merge dict elements by index if both are list of dicts.
    Expand fields (remote_cache_count, client_count) at root level are ONLY taken from override,
    never inherited from base. Nested dict fields are merged normally.

    Args:
        base: Base configuration dict
        override: Override configuration dict
        is_root: Whether this is the root call (affects EXPAND_FIELDS handling)
    """
    if base is None:
        return override if override else {}
    if override is None:
        return base

    result = base.copy()

    # Only remove expand fields from base at root level
    if is_root:
        for field in EXPAND_FIELDS:
            result.pop(field, None)

    for key, value in override.items():
        if is_root and key in EXPAND_FIELDS:
            # Expand fields at root level: use override value only
            if value is not None:
                result[key] = value
            # else: remove from result (use default value later)
            result.pop(key, None)
        elif key in result and isinstance(result[key], dict) and isinstance(value, dict):
            # Deep merge for nested dicts (pass is_root=False to preserve nested fields)
            result[key] = merge_configs(result[key], value, is_root=False)
        elif key in result and isinstance(result[key], list) and isinstance(value, list):
            # Merge lists: if both are list of dicts, merge by index
            merged_list = []
            base_list = result[key]
            for i, item in enumerate(value):
                if i < len(base_list) and isinstance(base_list[i], dict) and isinstance(item, dict):
                    # Deep merge dict elements by index
                    # Note: EXPAND_FIELDS should only be handled at root level, not in nested dicts
                    merged_list.append(merge_configs(base_list[i], item, is_root=False))
                else:
                    # Override value takes precedence
                    merged_list.append(item)
            result[key] = merged_list
        else:
            # Override value takes precedence
            result[key] = value

    return result


def load_storage_config(storage_env: str) -> Optional[StorageConfig]:
    """
    Load storage configuration for a specific storage environment.

    Args:
        storage_env: The storage environment key (e.g., 'sd_hunshan', 'jgy_new')

    Returns:
        StorageConfig object or None if not found
    """
    if not storage_env:
        return None

    storage_configs = load_storage_configs()

    if storage_env not in storage_configs:
        return None

    env_config = storage_configs[storage_env]

    storage = StorageConfig()
    storage.storage_env = storage_env

    # Parse S3 config if present
    if 's3' in env_config:
        s3_data = env_config['s3']
        storage.s3 = S3Config(
            s3_ak=s3_data.get('s3_ak', ''),
            s3_sk=s3_data.get('s3_sk', ''),
            s3_endpoint=s3_data.get('s3_endpoint', ''),
            s3_bucketname=s3_data.get('s3_bucketname', '')
        )

    # Parse RADOS config if present
    if 'rados' in env_config:
        rados_data = env_config['rados']
        storage.rados = RadosConfig(
            rados_username=rados_data.get('rados_username', ''),
            rados_key=rados_data.get('rados_key', ''),
            rados_mon=rados_data.get('rados_mon', ''),
            rados_poolname=rados_data.get('rados_poolname', ''),
            rados_clustername=rados_data.get('rados_clustername', '')
        )

    return storage


def parse_storage(raw_storage: Dict[str, Any]) -> Optional[StorageConfig]:
    """
    Parse storage configuration from raw dict.

    Args:
        raw_storage: Raw storage configuration dict

    Returns:
        StorageConfig object
    """
    if not raw_storage:
        return None

    storage = StorageConfig()
    storage.storage_type = raw_storage.get('storage_type', '')
    storage.storage_env = raw_storage.get('storage_env', '')
    storage.partition_type = raw_storage.get('partition_type', '')

    # Load storage backend info from storage.yaml
    if storage.storage_env:
        backend = load_storage_config(storage.storage_env)
        if backend:
            storage.s3 = backend.s3
            storage.rados = backend.rados

    return storage


def parse_client(raw_client: Dict[str, Any]) -> ClientConfig:
    """
    Parse client configuration from raw dict.

    Args:
        raw_client: Raw client configuration dict

    Returns:
        ClientConfig object
    """
    client = ClientConfig()
    client.host = raw_client.get('host', '')
    client.fs_name = raw_client.get('fs_name', '')
    client.client_count = raw_client.get('client_count', 1)
    client.dingo_tool_path = raw_client.get('dingo_tool_path', '')
    client.smooth_upgrade_target_client_binary = raw_client.get('smooth_upgrade_target_client_binary', '')
    client.mount_path = raw_client.get('mount_path', '')
    client.client_log_path = raw_client.get('client_log_path', '')
    client.client_conf = raw_client.get('client_conf', {})
    client.client_conf_path = raw_client.get('client_conf_path', '')
    # Additional fields for multi-host format
    client.script_path = raw_client.get('script_path', '')
    client.client_bin_path = raw_client.get('client_bin_path', '')
    client.client_cache_dirs = raw_client.get('client_cache_dirs', [])

    return client


def parse_remote_cache(raw_cache: Dict[str, Any], index: int = 0) -> RemoteCacheConfig:
    """
    Parse remote cache configuration from raw dict.

    Args:
        raw_cache: Raw remote cache configuration dict
        index: Index for multi-instance remote cache (0, 1, 2, ...)

    Returns:
        RemoteCacheConfig object
    """
    cache = RemoteCacheConfig()
    cache.host = raw_cache.get('host', '')
    cache.remote_cache_count = raw_cache.get('remote_cache_count', 1)
    cache.dingo_tool_path = raw_cache.get('dingo_tool_path', '')
    # Make a copy of remote_cache_conf to avoid sharing the same dict object between instances
    cache.remote_cache_conf = dict(raw_cache.get('remote_cache_conf', {}))
    cache.remote_cache_conf_path = raw_cache.get('remote_cache_conf_path', '')
    # Additional fields for multi-host format
    cache.cache_bin_path = raw_cache.get('cache_bin_path', '')
    cache.cache_log_path = raw_cache.get('cache_log_path', '')
    cache.remote_cache_dirs = raw_cache.get('remote_cache_dirs', [])

    # Store index for multi-instance support
    cache._index = index

    return cache


def parse_environment(env_name: str) -> Optional[EnvironmentConfig]:
    """
    Parse environment configuration by name.

    This function handles the base configuration inheritance:
    1. If base is specified, first load base configuration
    2. Then merge current environment configuration on top of base
    3. Load storage backend info from storage.yaml based on storage.storage_env

    Args:
        env_name: The environment name (e.g., 'env_29', 'env_126')

    Returns:
        EnvironmentConfig object or None if not found
    """
    env_configs = load_env_configs()

    if env_name not in env_configs:
        return None

    raw_env = env_configs[env_name]

    # Handle base configuration inheritance
    base_name = raw_env.get('base')
    if base_name:
        # Load base configuration
        base_raw = env_configs.get(base_name)
        if base_raw:
            # Validate array length only when the child explicitly overrides
            # an inherited array. Missing arrays mean "inherit as-is".
            for array_key in ['clients', 'remote_caches']:
                if array_key not in raw_env:
                    continue
                base_array = base_raw.get(array_key, [])
                override_array = raw_env.get(array_key, [])
                if len(base_array) != len(override_array):
                    raise ValueError(
                        f"Configuration inheritance error: '{env_name}' inherits from '{base_name}'. "
                        f"Array '{array_key}' length mismatch: base has {len(base_array)} items, "
                        f"but override has {len(override_array)} items. They must have the same length."
                    )
            # Merge base with current config
            merged = merge_configs(base_raw, raw_env)
            if raw_env.get('hosts'):
                # Multi-host environments use hosts[] as the concrete client/cache
                # inventory and only inherit shared fields such as mds/storage.
                if 'clients' not in raw_env:
                    merged.pop('clients', None)
                if 'remote_caches' not in raw_env:
                    merged.pop('remote_caches', None)
        else:
            merged = raw_env
    else:
        merged = raw_env

    # Create EnvironmentConfig object
    env = EnvironmentConfig()
    env.name = env_name
    env.base = base_name
    env.mds_addr = merged.get('mds_addr', '')
    env.dingo_tool_path = merged.get('dingo_tool_path', '')
    env.smooth_upgrade_target_client_binary = merged.get('smooth_upgrade_target_client_binary', '')
    env.ssh_user = merged.get('ssh_user', '')
    env.run_as_user = merged.get('run_as_user', '')

    # Parse storage configuration
    raw_storage = merged.get('storage')
    if raw_storage:
        env.storage = parse_storage(raw_storage)

    # Parse clients (array)
    raw_clients = merged.get('clients', [])
    env.clients = [parse_client(c) for c in raw_clients]
    for client in env.clients:
        if not client.smooth_upgrade_target_client_binary:
            client.smooth_upgrade_target_client_binary = env.smooth_upgrade_target_client_binary

    # Parse remote caches (array) - support remote_cache_count for multiple instances
    raw_caches = merged.get('remote_caches', [])
    for raw_cache in raw_caches:
        remote_cache_count = raw_cache.get('remote_cache_count', 1)
        for i in range(remote_cache_count):
            cache = parse_remote_cache(raw_cache, index=i)
            env.remote_caches.append(cache)

    # Handle multi-host format (hosts array with both client and cache info)
    raw_hosts = merged.get('hosts', [])
    if raw_hosts:
        for host_entry in raw_hosts:
            # Parse as client
            client = parse_client(host_entry)
            # Get fs_name from client config if not set in host entry
            if not client.fs_name and merged.get('client', {}).get('fs_name'):
                client.fs_name = merged['client'].get('fs_name', '')
            # Get client_conf from client config if not set in host entry
            if not client.client_conf and merged.get('client', {}).get('client_conf'):
                client.client_conf = merged['client'].get('client_conf', {})
            if not client.smooth_upgrade_target_client_binary:
                client.smooth_upgrade_target_client_binary = env.smooth_upgrade_target_client_binary
            env.clients.append(client)

            # Parse as remote cache if remote_cache_count > 0
            remote_cache_count = host_entry.get('remote_cache_count', 0)
            if remote_cache_count > 0:
                # Create multiple remote cache instances based on remote_cache_count
                for i in range(remote_cache_count):
                    cache = parse_remote_cache(host_entry, index=i)
                    env.remote_caches.append(cache)

    return env


def get_available_environments() -> List[str]:
    """Get list of available environment names"""
    env_configs = load_env_configs()
    return list(env_configs.keys())

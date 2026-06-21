"""DingoFS environment setup - deploy clients, filesystems and cache groups"""

import os
import re
import json
import uuid
import random
import subprocess
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from src.config.env_parser import parse_environment
from src.config.models import EnvironmentConfig, ClientConfig, RemoteCacheConfig
from src.config.logger import get_logger, log_command
from src.config.command_utils import parse_run_as_user, wrap_command_as_user
from src.config.ssh_client import _is_local, _execute_local_command

# Get logger
logger = get_logger("env_setup")


def generate_timestamp_suffix() -> str:
    """Generate timestamp suffix in format yy-MM-dd-HH-mm-SS"""
    return datetime.now().strftime("%y-%m-%d-%H-%M-%S")


def generate_uuid() -> str:
    """Generate a random UUID"""
    return str(uuid.uuid4())


def create_directory(path: str, host: str = None, run_as_user: str = None) -> bool:
    """
    Create directory if it doesn't exist.
    If host is specified, create directory on remote host via SSH.
    """
    try:
        if host:
            # Create directory on remote host
            cmd = f"mkdir -p {path}"
            if run_as_user:
                returncode, _, stderr = execute_command(host, cmd, run_as_user=run_as_user)
            else:
                returncode, _, stderr = execute_command(host, cmd)
            if returncode != 0:
                logger.error(f"Failed to create directory {path} on host {host}: {stderr}")
                return False
            return True
        else:
            # Create directory locally
            if not os.path.exists(path):
                os.makedirs(path, exist_ok=True)
            return True
    except Exception as e:
        logger.error(f"Failed to create directory {path}: {e}")
        return False


def create_directories(paths: list, host: str = None, run_as_user: str = None) -> bool:
    """
    Create multiple directories at once with a single SSH connection.
    If host is specified, create directories on remote host via SSH.
    """
    if not paths:
        return True

    # Filter out empty paths
    paths = [p for p in paths if p]
    if not paths:
        return True

    try:
        if host:
            # Create all directories on remote host with single command
            cmd = "mkdir -p " + " ".join(paths)
            logger.info(f"Creating directories on host {host}: {cmd}")
            if run_as_user:
                returncode, _, stderr = execute_command(host, cmd, run_as_user=run_as_user)
            else:
                returncode, _, stderr = execute_command(host, cmd)
            log_command(logger, cmd, f"returncode={returncode}")
            if returncode != 0:
                logger.error(f"Failed to create directories on host {host}: {stderr}")
                return False
            return True
        else:
            # Create directories locally
            for path in paths:
                if not os.path.exists(path):
                    os.makedirs(path, exist_ok=True)
            return True
    except Exception as e:
        logger.error(f"Failed to create directories: {e}")
        return False


def generate_fs_name(original_name: str) -> str:
    """Generate filesystem name with timestamp suffix.

    If the original_name already contains a timestamp suffix (format: yy-MM-dd-HH-mm-SS),
    return it as-is without adding a new suffix.
    """
    # Check if original_name already has timestamp suffix (yy-MM-dd-HH-mm-SS)
    timestamp_pattern = r'-\d{2}-\d{2}-\d{2}-\d{2}-\d{2}-\d{2}$'
    if re.search(timestamp_pattern, original_name):
        logger.info(f"Filesystem name already has timestamp suffix: {original_name}")
        return original_name

    suffix = generate_timestamp_suffix()
    return f"{original_name}-{suffix}"


def generate_group_name(original_name: str) -> str:
    """Generate cache group name with timestamp suffix.

    If the original_name already contains a timestamp suffix (format: yy-MM-dd-HH-mm-SS),
    return it as-is without adding a new suffix.
    """
    # Check if original_name already has timestamp suffix
    timestamp_pattern = r'-\d{2}-\d{2}-\d{2}-\d{2}-\d{2}-\d{2}$'
    if re.search(timestamp_pattern, original_name):
        logger.info(f"Cache group name already has timestamp suffix: {original_name}")
        return original_name

    suffix = generate_timestamp_suffix()
    return f"{original_name}-{suffix}"


def match_cache_group(cache_group: str, remote_caches: List[RemoteCacheConfig]) -> Optional[str]:
    """
    Match cache_group from client_conf with remote_caches group_name.
    Returns the generated group_name with suffix.

    Example:
        client_conf['--cache_group'] = 'test1'
        remote_cache.remote_cache_conf['--group_name'] = 'test1-yy-MM-dd-HH-mm-SS'
        Returns: 'test1-yy-MM-dd-HH-mm-SS'
    """
    if not cache_group:
        return None

    # Find matching remote_cache by prefix match (group_name already has suffix after setup)
    for remote_cache in remote_caches:
        full_group_name = remote_cache.remote_cache_conf.get('--group_name', '')
        # Check if cache_group is a prefix of full_group_name
        if full_group_name.startswith(cache_group):
            return full_group_name

    return None


def build_create_fs_command(env: EnvironmentConfig, fs_name: str) -> str:
    """Build the filesystem creation command based on storage type"""
    from template.dingofs_command import DingoCommandTemplate

    storage = env.storage
    if not storage:
        raise ValueError("Storage configuration is missing")

    # Get dingo_tool_path from first client or environment
    dingo_tool_path = ""
    if env.clients and env.clients[0].dingo_tool_path:
        dingo_tool_path = env.clients[0].dingo_tool_path
    elif env.dingo_tool_path:
        dingo_tool_path = env.dingo_tool_path

    if storage.storage_type == 's3':
        if not storage.s3:
            raise ValueError("S3 configuration is missing")
        cmd = DingoCommandTemplate.FileSystem.create_fs_s3.format(
            dingo_tool_path=dingo_tool_path,
            fsname=fs_name,
            s3_ak=storage.s3.s3_ak,
            s3_sk=storage.s3.s3_sk,
            s3_endpoint=storage.s3.s3_endpoint,
            s3_bucketname=storage.s3.s3_bucketname,
            mds_addr=env.mds_addr,
            partition_type=storage.partition_type
        )
    elif storage.storage_type == 'rados':
        if not storage.rados:
            raise ValueError("RADOS configuration is missing")
        cmd = DingoCommandTemplate.FileSystem.create_fs_rados.format(
            dingo_tool_path=dingo_tool_path,
            fsname=fs_name,
            rados_username=storage.rados.rados_username,
            rados_key=storage.rados.rados_key,
            rados_mon=storage.rados.rados_mon,
            rados_poolname=storage.rados.rados_poolname,
            rados_clustername=storage.rados.rados_clustername,
            mds_addr=env.mds_addr,
            partition_type=storage.partition_type
        )
    else:
        raise ValueError(f"Unknown storage type: {storage.storage_type}")

    return cmd


def _get_filesystem_tool_path(env: EnvironmentConfig) -> str:
    """Return the dingo tool path used for filesystem admin commands."""
    if env.clients and env.clients[0].dingo_tool_path:
        return env.clients[0].dingo_tool_path
    return env.dingo_tool_path or "/usr/local/bin/dingo"


def build_list_fs_command(env: EnvironmentConfig, dingo_tool_path: str = "") -> str:
    """Build the filesystem list command."""
    from template.dingofs_command import DingoCommandTemplate

    tool_path = dingo_tool_path or _get_filesystem_tool_path(env)
    return DingoCommandTemplate.FileSystem.list_fs.format(
        dingo_tool_path=tool_path,
        mds_addr=env.mds_addr
    )


def _decode_json_payload(stdout: str):
    """Decode the first JSON object/array from command output."""
    text = str(stdout or "").strip()
    if not text:
        raise ValueError("Filesystem list output is empty")

    decoder = json.JSONDecoder()
    first_error = None
    for index, char in enumerate(text):
        if char not in "[{":
            continue
        try:
            data, end = decoder.raw_decode(text[index:])
        except json.JSONDecodeError as exc:
            if first_error is None:
                first_error = exc
            continue

        trailing = text[index + end:].strip()
        if trailing:
            logger.debug(
                "Ignoring trailing content after filesystem list JSON: %s",
                trailing[:500],
            )
        return data

    if first_error is not None:
        raise ValueError(
            "Failed to parse filesystem list JSON at "
            f"line {first_error.lineno} column {first_error.colno}: {first_error.msg}"
        ) from first_error
    raise ValueError("No JSON payload found in filesystem list output")


def parse_filesystem_names(stdout: str) -> set:
    """Parse filesystem names from dingo fs list JSON output."""
    data = _decode_json_payload(stdout)

    names = set()

    def visit(node):
        if isinstance(node, dict):
            for key in ("fs_name", "fsname", "fsName"):
                value = node.get(key)
                if isinstance(value, str) and value:
                    names.add(value)
            for value in node.values():
                visit(value)
        elif isinstance(node, list):
            for item in node:
                visit(item)

    visit(data)
    return names


def _is_filesystem_exists_error(output: str, fs_name: str) -> bool:
    """Return True when dingo reports that the requested filesystem exists."""
    text = str(output or "")
    target = str(fs_name or "").strip()
    if not text or not target:
        return False

    try:
        data = _decode_json_payload(text)
    except ValueError:
        data = None

    if isinstance(data, dict):
        stack = [data]
        while stack:
            node = stack.pop()
            if isinstance(node, dict):
                errcode = node.get("errcode")
                errmsg = str(node.get("errmsg") or node.get("message") or "")
                if errcode == 10004 and re.search(rf"\bfs\({re.escape(target)}\)\s+exist\b", errmsg):
                    return True
                stack.extend(node.values())
            elif isinstance(node, list):
                stack.extend(node)

    return bool(re.search(rf"\bfs\({re.escape(target)}\)\s+exist\b", text))


def _execute_env_command(env: EnvironmentConfig, host: str, command: str) -> Tuple[int, str, str]:
    """Execute a setup command with env-level run-as user when configured."""
    if env.run_as_user:
        return execute_command(host, command, run_as_user=env.run_as_user)
    return execute_command(host, command)


def list_filesystems(env: EnvironmentConfig) -> set:
    """List existing filesystems from MDS."""
    mds_host = get_mds_host(env)
    cmd = build_list_fs_command(env)
    returncode, stdout, stderr = _execute_env_command(env, mds_host, cmd)
    log_command(logger, cmd, f"returncode={returncode}, stdout={stdout[:500] if stdout else ''}")

    if returncode != 0:
        raise RuntimeError(f"Failed to list filesystems: {stderr or stdout}")

    try:
        return parse_filesystem_names(stdout)
    except ValueError as exc:
        raise RuntimeError(str(exc)) from exc


def ensure_filesystem_exists(env: EnvironmentConfig, fs_name: str, existing_fs_names: set = None) -> bool:
    """Ensure a fixed filesystem exists, creating it with env storage settings if missing."""
    fs_name = str(fs_name or "").strip()
    if not fs_name:
        raise ValueError("Filesystem name is empty")

    existing = existing_fs_names if existing_fs_names is not None else list_filesystems(env)
    if fs_name in existing:
        logger.info(f"Filesystem already exists: {fs_name}")
        return True

    mds_host = get_mds_host(env)
    cmd = build_create_fs_command(env, fs_name)
    logger.info(f"Creating fixed filesystem: {fs_name} on host {mds_host}")
    returncode, stdout, stderr = _execute_env_command(env, mds_host, cmd)
    log_command(logger, cmd, f"returncode={returncode}, stdout={stdout[:500] if stdout else ''}")

    try:
        created_names = parse_filesystem_names(stdout)
    except ValueError:
        created_names = set()

    exists_error = _is_filesystem_exists_error(stdout, fs_name) or _is_filesystem_exists_error(stderr, fs_name)

    try:
        refreshed = list_filesystems(env)
    except RuntimeError:
        refreshed = set()

    if fs_name in refreshed:
        if existing_fs_names is not None:
            existing_fs_names.add(fs_name)
        logger.info(f"Filesystem verified after create: {fs_name}")
        return True

    if fs_name in created_names:
        if existing_fs_names is not None:
            existing_fs_names.add(fs_name)
        logger.info(f"Filesystem create output verified: {fs_name}")
        return True

    if exists_error:
        if existing_fs_names is not None:
            existing_fs_names.add(fs_name)
        logger.info(f"Filesystem exists according to create response: {fs_name}")
        return True

    if returncode != 0:
        raise RuntimeError(f"Failed to create filesystem {fs_name}: {stderr or stdout}")

    raise RuntimeError(f"Filesystem {fs_name} was created but not found in fs list")


def ensure_client_filesystems(env: EnvironmentConfig) -> Dict[str, bool]:
    """Ensure all fixed filesystems referenced by env clients exist."""
    fs_names = []
    seen = set()
    for client in env.clients:
        fs_name = str(client.fs_name or "").strip()
        if fs_name and fs_name not in seen:
            seen.add(fs_name)
            fs_names.append(fs_name)

    if not fs_names:
        logger.info("No client filesystem names configured; skipping filesystem ensure")
        return {}

    existing_fs_names = list_filesystems(env)
    result = {}
    for fs_name in fs_names:
        result[fs_name] = ensure_filesystem_exists(
            env,
            fs_name,
            existing_fs_names=existing_fs_names,
        )
    return result


def build_mount_fs_command(client: ClientConfig, mds_addr: str, dingo_tool_path: str = "") -> str:
    """Build the filesystem mount command with client_conf parameters"""
    from template.dingofs_command import DingoCommandTemplate

    # Use client.dingo_tool_path if available, otherwise fall back to parameter
    tool_path = client.dingo_tool_path or dingo_tool_path or "/usr/local/bin/dingo"

    cmd = DingoCommandTemplate.FileSystem.mount_fs.format(
        dingo_tool_path=tool_path,
        mds_addr=mds_addr,
        fs_name=client.fs_name,
        mount_path=client.mount_path
    )

    # Handle client_conf_path and client_conf
    merged_conf = {}

    # Scenario 1: Both client_conf_path and client_conf exist
    # -> Add --conf parameter and merge configs (client_conf takes priority)
    if client.client_conf_path and client.client_conf:
        cmd += f" --conf {client.client_conf_path}"
        # Try to load config from file if it's a valid file path
        if os.path.isfile(client.client_conf_path):
            try:
                with open(client.client_conf_path, 'r') as f:
                    import yaml
                    file_conf = yaml.safe_load(f)
                    if file_conf:
                        merged_conf.update(file_conf)
            except Exception:
                pass
        # Merge with client_conf (takes priority)
        merged_conf.update(client.client_conf)
    # Scenario 2: Only client_conf_path exists
    # -> Add --conf parameter only (don't load file contents as key-value pairs)
    elif client.client_conf_path:
        cmd += f" --conf {client.client_conf_path}"
    # Scenario 3: Only client_conf exists
    # -> Add key-value pairs from client_conf
    elif client.client_conf:
        merged_conf.update(client.client_conf)

    # Add merged config parameters to command
    for key, value in merged_conf.items():
        cmd += f" {key} {value}"

    # Add daemonize flag
    cmd += " --daemonize"

    logger.info(f"Built mount command for client {client.host}: {cmd}")

    return cmd


def build_join_cache_command(remote_cache: RemoteCacheConfig, mds_addr: str) -> str:
    """Build the cache member join command"""
    from template.dingofs_command import DingoCommandTemplate

    dingo_tool_path = remote_cache.dingo_tool_path or "/usr/local/bin/dingo"

    # Build base command
    cmd = DingoCommandTemplate.CacheGroup.join_remote_cache_command.format(
        dingo_tool_path=dingo_tool_path,
        member_id=remote_cache.member_id
    )

    # Handle remote_cache_conf_path and remote_cache_conf
    merged_conf = {}

    # Scenario 1: Both remote_cache_conf_path and remote_cache_conf exist
    # -> Add --conf parameter and merge configs (remote_cache_conf takes priority)
    if remote_cache.remote_cache_conf_path and remote_cache.remote_cache_conf:
        cmd += f" --conf {remote_cache.remote_cache_conf_path}"
        if os.path.isfile(remote_cache.remote_cache_conf_path):
            try:
                with open(remote_cache.remote_cache_conf_path, 'r') as f:
                    import yaml
                    file_conf = yaml.safe_load(f)
                    if file_conf:
                        merged_conf.update(file_conf)
            except Exception:
                pass
        # Merge with remote_cache_conf (takes priority)
        merged_conf.update(remote_cache.remote_cache_conf)
    # Scenario 2: Only remote_cache_conf_path exists
    # -> Add --conf parameter only (don't load file contents as key-value pairs)
    elif remote_cache.remote_cache_conf_path:
        cmd += f" --conf {remote_cache.remote_cache_conf_path}"
    # Scenario 3: Only remote_cache_conf exists
    # -> Add key-value pairs from remote_cache_conf
    elif remote_cache.remote_cache_conf:
        merged_conf.update(remote_cache.remote_cache_conf)

    # Add merged config parameters to command
    for key, value in merged_conf.items():
        cmd += f" {key} {value}"

    # Add daemonize flag to run in background
    cmd += " --daemonize"

    return cmd


def get_mds_host(env: EnvironmentConfig) -> str:
    """Get MDS host from mds_addr"""
    if not env.mds_addr:
        return ""
    # Get first host from mds_addr (format: host:port,host:port,...)
    return env.mds_addr.split(',')[0].split(':')[0]


def create_filesystem(env: EnvironmentConfig) -> Dict[str, bool]:
    """
    Create filesystems for the environment.

    Returns:
        Dict mapping fs_name_with_suffix to creation success status
    """
    result = {}
    created_fs_names = {}  # original_name -> fs_name_with_suffix

    # Get unique fs_names from clients
    unique_fs_names = {}
    for client in env.clients:
        original_name = client.fs_name
        if original_name not in unique_fs_names:
            # Generate fs_name with suffix
            fs_name_with_suffix = generate_fs_name(original_name)
            unique_fs_names[original_name] = fs_name_with_suffix
            created_fs_names[original_name] = fs_name_with_suffix

    # Get MDS host
    mds_host = get_mds_host(env)

    # Create filesystems
    for original_name, fs_name_with_suffix in created_fs_names.items():
        try:
            cmd = build_create_fs_command(env, fs_name_with_suffix)
            logger.info(f"Creating filesystem: {fs_name_with_suffix} on host {mds_host}")

            # Execute command via SSH
            returncode, stdout, _ = _execute_env_command(env, mds_host, cmd)
            result[fs_name_with_suffix] = returncode == 0
            log_command(logger, cmd, f"returncode={returncode}, stdout={stdout[:500] if stdout else ''}")

            if result[fs_name_with_suffix]:
                logger.info(f"Filesystem created successfully: {fs_name_with_suffix}")
            else:
                logger.error(f"Failed to create filesystem: {fs_name_with_suffix}")
        except Exception as e:
            logger.error(f"Failed to create filesystem {fs_name_with_suffix}: {e}")
            result[fs_name_with_suffix] = False

    # Update client fs_names with suffix
    for client in env.clients:
        original_name = client.fs_name
        if original_name in created_fs_names:
            client.fs_name = created_fs_names[original_name]

    return result


def setup_remote_caches(env: EnvironmentConfig, mds_addr: str) -> Dict[str, str]:
    """
    Setup remote cache groups for the environment.

    Returns:
        Dict mapping original_group_name to group_name_with_suffix
    """
    group_name_map = {}  # original -> with_suffix
    group_member_ids = {}  # original -> member_id
    group_list = []  # List of (original, with_suffix, member_id, host, index, original_base_port)

    # First pass: generate names and UUIDs for each remote_cache
    # Each remote_cache gets its own member_id even if group_name is the same
    for remote_cache in env.remote_caches:
        original_group = remote_cache.remote_cache_conf.get('--group_name', '')
        cache_index = getattr(remote_cache, '_index', 0)
        original_base_port = remote_cache.remote_cache_conf.get('--listen_port', 0)
        logger.info(f"First pass: host={remote_cache.host}, _index={cache_index}, original_group={original_group}, base_port={original_base_port}")

        # Always generate a new group_name with suffix for each remote_cache
        group_name_with_suffix = generate_group_name(original_group)
        member_id = generate_uuid()

        # Use remote_cache.host and _index to ensure each remote_cache gets unique entry
        cache_key = f"{original_group}_{remote_cache.host}_{cache_index}"
        logger.info(f"  -> Generated: cache_key={cache_key}, member_id={member_id[:8]}")
        group_name_map[cache_key] = group_name_with_suffix
        group_member_ids[cache_key] = member_id
        logger.info(f"  -> Stored in map with key: {cache_key}")
        group_list.append((cache_key, original_group, group_name_with_suffix, member_id, remote_cache.host, cache_index, original_base_port))

    # Second pass: update remote_cache objects
    # Use index from group_list to directly match remote_cache objects
    for cache_key, original_group, group_name_with_suffix, member_id, host, cache_index, original_base_port in group_list:
        # Find the matching remote_cache by host and index (directly from group_list)
        for remote_cache in env.remote_caches:
            rc_index = getattr(remote_cache, '_index', 0)
            if remote_cache.host == host and rc_index == cache_index:
                # Update group_name and member_id
                remote_cache.remote_cache_conf['--group_name'] = group_name_with_suffix
                remote_cache.member_id = member_id

                # Update listen_port with index-based offset + random offset
                try:
                    base_port = int(original_base_port)
                except (ValueError, TypeError):
                    base_port = 0

                # Use index * 1000 + random(0-1000) to ensure unique port for each instance
                # This prevents port conflicts when deploying multiple times
                # index 0: base+0~1000, index 1: base+1000~2000, etc.
                port_offset = cache_index * 1000 + random.randint(0, 1000)
                final_port = base_port + port_offset
                remote_cache.remote_cache_conf['--listen_port'] = str(final_port)
                logger.debug(f"DEBUG: host={host}, cache_key={cache_key}, cache_index={cache_index}, base_port={base_port}, final_port={final_port}")

                # Collect directories to create for cache and log
                dirs_to_create = []
                cache_dir = remote_cache.remote_cache_conf.get('--cache_dir', '')
                log_dir = remote_cache.remote_cache_conf.get('--log_dir', '')

                if cache_dir:
                    dirs_to_create.append(cache_dir)
                    dirs_to_create.append(os.path.join(cache_dir, group_name_with_suffix))

                if log_dir:
                    dirs_to_create.append(log_dir)
                    dirs_to_create.append(os.path.join(log_dir, group_name_with_suffix))

                # Create all directories in one batch
                if dirs_to_create:
                    if not create_directories(dirs_to_create, remote_cache.host, run_as_user=env.run_as_user):
                        logger.error(f"Failed to create directories on host {remote_cache.host}, exiting")
                        raise RuntimeError(f"Failed to create directories on host {remote_cache.host}")

                logger.info(f"Updated remote_cache: host={host}, member_id={member_id}")
                break

    # Execute join cache commands for each remote_cache
    for cache_key, original_group, group_name_with_suffix, member_id, host, cache_index, original_base_port in group_list:
        # Find the matching remote_cache by comparing member_id
        for remote_cache in env.remote_caches:
            if remote_cache.member_id == member_id:
                try:
                    cmd = build_join_cache_command(remote_cache, mds_addr)
                    logger.info(f"Joining cache group: {group_name_with_suffix} on host {host}")

                    # Execute command via SSH
                    returncode, stdout, _ = _execute_env_command(env, host, cmd)
                    log_command(logger, cmd, f"returncode={returncode}, stdout={stdout[:500] if stdout else ''}")

                    logger.info(f"Cache group joined successfully: {group_name_with_suffix}")
                except Exception as e:
                    logger.error(f"Failed to join cache group: {e}")

    return group_name_map


def mount_clients(env: EnvironmentConfig):
    """
    Mount clients for the environment.
    Supports multiple clients per host based on client_count.
    """
    for client in env.clients:
        host = client.host

        # Get client count (default 1)
        client_count = getattr(client, 'client_count', 1)
        if client_count < 1:
            client_count = 1

        # Extract host suffix for unique mount paths (e.g., 29 from 10.220.88.29)
        host_suffix = host.split('.')[-1] if '.' in host else host

        # 0. Collect all directories to create (base + per-instance) and create in batch
        dirs_to_create = []

        # Add base directories
        if client.mount_path:
            dirs_to_create.append(client.mount_path)
        if '--log_dir' in client.client_conf:
            dirs_to_create.append(client.client_conf['--log_dir'])
        if '--cache_dir' in client.client_conf:
            dirs_to_create.append(client.client_conf['--cache_dir'])

        # Add per-instance directories
        for idx in range(client_count):
            index_suffix = f"{host_suffix}_{idx}" if client_count > 1 else host_suffix
            if client.mount_path:
                dirs_to_create.append(os.path.join(client.mount_path, f"{client.fs_name}_{index_suffix}"))
            if '--log_dir' in client.client_conf:
                dirs_to_create.append(os.path.join(client.client_conf['--log_dir'], f"{client.fs_name}_{index_suffix}"))
            if '--cache_dir' in client.client_conf:
                dirs_to_create.append(os.path.join(client.client_conf['--cache_dir'], f"{client.fs_name}_{index_suffix}"))

        # Create all directories in one batch
        if dirs_to_create:
            if not create_directories(dirs_to_create, host, run_as_user=env.run_as_user):
                logger.error(f"Failed to create directories on host {host}, exiting")
                raise RuntimeError(f"Failed to create directories on host {host}")

        # Loop to mount multiple clients (with index suffix)
        for idx in range(client_count):
            # Create a copy of client_conf for each client instance
            client_conf_copy = dict(client.client_conf) if client.client_conf else {}

            # Index suffix for this client instance
            index_suffix = f"{host_suffix}_{idx}" if client_count > 1 else host_suffix

            # 1. Set mount_path (directories already created in batch above)
            if client.mount_path:
                full_mount_path = os.path.join(client.mount_path, f"{client.fs_name}_{index_suffix}")
                mount_path = full_mount_path
            else:
                mount_path = None

            # 2. Set full log_dir (directories already created in batch above)
            if '--log_dir' in client_conf_copy:
                log_dir = client_conf_copy['--log_dir']
                full_log_dir = os.path.join(log_dir, f"{client.fs_name}_{index_suffix}")
                client_conf_copy['--log_dir'] = full_log_dir

            # 3. Set full cache_dir (directories already created in batch above)
            if '--cache_dir' in client_conf_copy:
                cache_dir = client_conf_copy['--cache_dir']
                full_cache_dir = os.path.join(cache_dir, f"{client.fs_name}_{index_suffix}")
                client_conf_copy['--cache_dir'] = full_cache_dir

            # 4. Match cache_group with remote cache group
            if '--cache_group' in client_conf_copy:
                original_cache_group = client_conf_copy['--cache_group']
                matched_group = match_cache_group(
                    original_cache_group,
                    env.remote_caches
                )
                if matched_group:
                    client_conf_copy['--cache_group'] = matched_group

            # 4.1 Generate vfs_dummy_server_port with random offset
            if '--vfs_dummy_server_port' in client_conf_copy:
                base_port = client_conf_copy['--vfs_dummy_server_port']
                try:
                    base_port = int(base_port)
                except (ValueError, TypeError):
                    base_port = 11000
                port_offset = random.randint(1, 1000)
                client_conf_copy['--vfs_dummy_server_port'] = str(base_port + port_offset)
            else:
                # Generate a random port in range 11000-12000
                client_conf_copy['--vfs_dummy_server_port'] = str(11000 + random.randint(1, 1000))

            # 5. Build and execute mount command
            try:
                dingo_tool_path = client.dingo_tool_path or env.dingo_tool_path or "/usr/local/bin/dingo"

                # Create a temporary client object for building the command
                temp_client = ClientConfig(
                    host=host,
                    fs_name=client.fs_name,
                    mount_path=mount_path,
                    client_conf=client_conf_copy,
                    dingo_tool_path=dingo_tool_path,
                    client_conf_path=client.client_conf_path
                )

                cmd = build_mount_fs_command(temp_client, env.mds_addr, dingo_tool_path)
                logger.info(f"Mounting filesystem for client {host} (instance {idx + 1}/{client_count})")

                # Execute command via SSH
                returncode, stdout, _ = _execute_env_command(env, host, cmd)
                log_command(logger, cmd, f"returncode={returncode}, stdout={stdout[:500] if stdout else ''}")

                # Verify mount using df -h
                if mount_path and not _dry_run:
                    mounted = verify_mount(host, mount_path, run_as_user=env.run_as_user)
                    if mounted:
                        logger.info(f"Verified: filesystem mounted at {mount_path}")
                    else:
                        logger.error(f"Failed to verify mount at {mount_path}")
                else:
                    logger.info(f"Filesystem mounted successfully for client {host}")
            except Exception as e:
                logger.error(f"Failed to mount filesystem: {e}")


# Global flag for dry-run mode
_dry_run = False
# Global flag for local execution mode (docker environment)
_local_exec_mode = False


def set_dry_run(enabled: bool = True):
    """Enable or disable dry-run mode (commands won't be executed)"""
    global _dry_run
    _dry_run = enabled
    logger.info(f"Dry-run mode: {'enabled' if enabled else 'disabled'}")


def execute_command(host: str, command: str, run_as_user: str = None) -> Tuple[int, str, str]:
    """
    Execute command on remote host or locally.

    Args:
        host: Remote host (empty for local execution)
        command: Command to execute
        run_as_user: Remote user to execute the command as (format: username/password)

    Returns:
        Tuple of (returncode, stdout, stderr)
    """
    effective_command = wrap_command_as_user(command, run_as_user) if host else command

    if _dry_run:
        logger.info(f"[DRY RUN] Would execute on {host or 'local'}: {effective_command}")
        return (0, "dry_run", "")

    # If _local_exec_mode is set (docker environment), execute locally
    if _local_exec_mode:
        logger.info(f"Executing locally (docker mode): {effective_command}")
        result = subprocess.run(effective_command, shell=True, capture_output=True)
        return (result.returncode, result.stdout.decode('utf-8'), result.stderr.decode('utf-8'))

    # Otherwise use SSH
    from src.config.ssh_client import execute_on_host
    if host:
        ssh_user, ssh_pass = parse_run_as_user(run_as_user or "")
        return execute_on_host(host, effective_command, username=ssh_user or None, password=ssh_pass or None)
    else:
        result = subprocess.run(effective_command, shell=True, capture_output=True)
        return (result.returncode, result.stdout.decode('utf-8'), result.stderr.decode('utf-8'))


def verify_mount(host: str, mount_path: str, max_retries: int = 5, run_as_user: str = None) -> bool:
    """
    Verify if the filesystem is mounted at the given path using df -h.

    Args:
        host: Remote host to check
        mount_path: Mount path to verify
        max_retries: Maximum number of retry attempts (default: 5)
        run_as_user: Remote user to execute verification as

    Returns:
        True if mounted, False otherwise
    """
    import time

    cmd = f"df -h | grep '{mount_path}'"

    for attempt in range(max_retries):
        logger.info(f"Verifying mount at {mount_path} (attempt {attempt + 1}/{max_retries})")

        if run_as_user:
            returncode, stdout, _ = execute_command(host, cmd, run_as_user=run_as_user)
        else:
            returncode, stdout, _ = execute_command(host, cmd)

        if returncode == 0 and mount_path in stdout:
            logger.info(f"Mount verified at {mount_path}")
            return True

        if attempt < max_retries - 1:
            logger.info(f"Mount not found, waiting 5 seconds before retry...")
            time.sleep(5)

    logger.error(f"Failed to verify mount at {mount_path} after {max_retries} attempts")
    return False


def env_setup(env_name: str, dry_run: bool = False, mds_addr: str = None) -> EnvironmentConfig:
    """
    Setup DingoFS environment - create filesystems, setup caches, and mount clients.

    Args:
        env_name: The environment name from env.yaml (e.g., 'env_29')
        dry_run: If True, commands are logged but not executed (default: False)
        mds_addr: Optional mds address override (e.g., from command line)

    Returns:
        Updated EnvironmentConfig object with modified paths and generated names
    """
    global _dry_run, _local_exec_mode
    original_dry_run = _dry_run

    # Set local execution mode for docker environments
    _local_exec_mode = 'docker' in env_name.lower()
    if _local_exec_mode:
        logger.info(f"Docker environment detected, using local execution mode")

    _dry_run = dry_run or _dry_run

    # Step 1: Parse environment
    env = parse_environment(env_name)
    if not env:
        _dry_run = original_dry_run
        _local_exec_mode = False
        raise ValueError(f"Environment '{env_name}' not found")

    # Override mds_addr if provided (e.g., from command line)
    if mds_addr:
        env.mds_addr = mds_addr
        logger.info(f"Using mds_addr override: {mds_addr}")

    logger.info(f"Starting environment setup: {env_name}")
    logger.info("=" * 60)

    # Step 2: Create filesystems
    logger.info("Step 1: Creating filesystems...")
    create_filesystem(env)

    # Step 3: Setup remote caches
    logger.info("Step 2: Setting up remote caches...")
    group_name_map = {}
    if env.remote_caches:
        group_name_map = setup_remote_caches(env, env.mds_addr)

    # Step 4: Mount clients
    logger.info("Step 3: Mounting clients...")
    mount_clients(env)

    logger.info("=" * 60)
    logger.info(f"Environment setup complete: {env_name}")

    _dry_run = original_dry_run
    _local_exec_mode = False
    return env

"""DingoFS environment cleanup - unmount clients, stop caches, delete filesystems"""

import os
import json
import time
import subprocess
from typing import Dict, List, Optional, Tuple

from src.config.env_parser import parse_environment
from src.config.models import EnvironmentConfig, ClientConfig, RemoteCacheConfig
from src.config.logger import get_logger, log_command
from src.config.command_utils import parse_run_as_user, wrap_command_as_user
from src.config.ssh_client import execute_on_host

# Get logger
logger = get_logger("env_cleanup")


# Global flag for dry-run mode
_dry_run = False


def set_dry_run(enabled: bool = True):
    """Enable or disable dry-run mode (commands won't be executed)"""
    global _dry_run
    _dry_run = enabled
    logger.info(f"Dry-run mode: {'enabled' if enabled else 'disabled'}")


def execute_command(host: str, command: str, run_as_user: str = None) -> Tuple[int, str, str]:
    """
    Execute command on remote host or locally.
    run_as_user format: username/password (e.g., jenkins/jenkins123)
    """
    if _dry_run:
        effective_command = wrap_command_as_user(command, run_as_user) if host else command
        logger.info(f"[DRY RUN] Would execute on {host or 'local'}: {effective_command}")
        return (0, "dry_run", "")

    effective_command = wrap_command_as_user(command, run_as_user) if host else command

    if host:
        ssh_user, ssh_pass = parse_run_as_user(run_as_user or "")
        return execute_on_host(host, effective_command, username=ssh_user or None, password=ssh_pass or None)
    else:
        result = subprocess.run(effective_command, shell=True, capture_output=True)
        return (result.returncode, result.stdout.decode('utf-8'), result.stderr.decode('utf-8'))


def _execute_env_command(env: EnvironmentConfig, host: str, command: str) -> Tuple[int, str, str]:
    """Execute a cleanup command with env-level run-as user when configured."""
    if env.run_as_user:
        return execute_command(host, command, run_as_user=env.run_as_user)
    return execute_command(host, command)


def build_umount_fs_command(mount_path: str, dingo_tool_path: str = "") -> str:
    """Build the filesystem unmount command"""
    from template.dingofs_command import DingoCommandTemplate

    tool_path = dingo_tool_path or "/usr/local/bin/dingo"

    return DingoCommandTemplate.FileSystem.umount_fs.format(
        dingo_tool_path=tool_path,
        mount_path=mount_path
    )


def build_delete_fs_command(fs_name: str, mds_addr: str, dingo_tool_path: str = "") -> str:
    """Build the filesystem delete command"""
    from template.dingofs_command import DingoCommandTemplate

    tool_path = dingo_tool_path or "/usr/local/bin/dingo"

    return DingoCommandTemplate.FileSystem.delete_fs.format(
        dingo_tool_path=tool_path,
        fsname=fs_name,
        mds_addr=mds_addr
    )


def build_get_cachemember_command(mds_addr: str, dingo_tool_path: str = "") -> str:
    """Build the get cache member command"""
    from template.dingofs_command import DingoCommandTemplate

    tool_path = dingo_tool_path or "/usr/local/bin/dingo"

    return DingoCommandTemplate.CacheGroup.get_cachemember.format(
        dingo_tool_path=tool_path,
        mds_addr=mds_addr
    )


def build_stop_cachemember_command(member_id: str, force: bool = True) -> str:
    """Build the stop cache member command"""
    from template.dingofs_command import DingoCommandTemplate

    force_flag = "-9" if force else ""

    return DingoCommandTemplate.CacheGroup.stop_cachemember.format(
        member_id=member_id,
        force_flag=force_flag
    )


def build_delete_cachemember_command(member_id: str, mds_addr: str, dingo_tool_path: str = "") -> str:
    """Build the delete cache member command"""
    from template.dingofs_command import DingoCommandTemplate

    tool_path = dingo_tool_path or "/usr/local/bin/dingo"

    return DingoCommandTemplate.CacheGroup.delete_cachemember.format(
        dingo_tool_path=tool_path,
        member_id=member_id,
        mds_addr=mds_addr
    )


def get_mds_host(env: EnvironmentConfig) -> str:
    """Get MDS host from mds_addr"""
    if not env.mds_addr:
        return ""
    return env.mds_addr.split(',')[0].split(':')[0]


def unmount_clients(env: EnvironmentConfig) -> Dict[str, bool]:
    """
    Unmount all client filesystems.

    Unmounts all mount points under mount_path directory.

    Returns:
        Dict mapping mount_path to unmount success status
    """
    result = {}

    for client in env.clients:
        host = client.host
        mount_path = client.mount_path

        if not mount_path:
            logger.warning(f"No mount_path for client {host}, skipping unmount")
            continue

        # Get all mount points under mount_path
        mount_points = get_mount_points(host, mount_path, run_as_user=env.run_as_user)

        if not mount_points:
            logger.info(f"No mount points found under {mount_path} on host {host}")
            continue

        logger.info(f"Found {len(mount_points)} mount point(s) under {mount_path} on host {host}")

        # Unmount each mount point
        for mp in mount_points:
            logger.info(f"Unmounting filesystem at {mp} on host {host}")

            # Build and execute unmount command
            dingo_tool_path = client.dingo_tool_path or env.dingo_tool_path or "/usr/local/bin/dingo"
            cmd = build_umount_fs_command(mp, dingo_tool_path)
            returncode, stdout, stderr = _execute_env_command(env, host, cmd)
            log_command(logger, cmd, f"returncode={returncode}, stdout={stdout[:500] if stdout else ''}")

            # Verify unmount using df -h
            if not _dry_run:
                mounted = verify_unmount(host, mp, run_as_user=env.run_as_user)
                result[mp] = mounted
                if mounted:
                    logger.info(f"Verified: filesystem unmounted at {mp}")

                    # Remove the mount point directory
                    logger.info(f"Removing mount point directory: {mp}")
                    rm_cmd = f"rm -rf {mp}"
                    returncode, stdout, stderr = _execute_env_command(env, host, rm_cmd)
                    log_command(logger, rm_cmd, f"returncode={returncode}")
                    if returncode == 0:
                        logger.info(f"Removed directory: {mp}")
                    else:
                        logger.warning(f"Failed to remove directory {mp}: {stderr}")
                else:
                    logger.error(f"Failed to verify unmount at {mp}")
            else:
                result[mp] = True

    return result


def get_mount_points(host: str, mount_path: str, run_as_user: str = None) -> List[str]:
    """
    Get all mount points under the given path.

    Args:
        host: Remote host
        mount_path: Parent mount path

    Returns:
        List of mount point paths
    """
    cmd = f"df -h | grep '{mount_path}' | awk '{{print $6}}' | sort -u"
    if run_as_user:
        returncode, stdout, stderr = execute_command(host, cmd, run_as_user=run_as_user)
    else:
        returncode, stdout, stderr = execute_command(host, cmd)

    if returncode != 0:
        return []

    mount_points = [line.strip() for line in stdout.strip().split('\n') if line.strip()]
    return mount_points


def verify_unmount(host: str, mount_path: str, max_retries: int = 5, run_as_user: str = None) -> bool:
    """
    Verify if the filesystem is unmounted at the given path using df -h.

    Args:
        host: Remote host to check
        mount_path: Mount path to verify
        max_retries: Maximum number of retry attempts

    Returns:
        True if unmounted, False otherwise
    """
    cmd = f"df -h | grep '{mount_path}'"

    for attempt in range(max_retries):
        logger.info(f"Verifying unmount at {mount_path} (attempt {attempt + 1}/{max_retries})")

        if run_as_user:
            returncode, stdout, _ = execute_command(host, cmd, run_as_user=run_as_user)
        else:
            returncode, stdout, _ = execute_command(host, cmd)

        if returncode != 0 or mount_path not in stdout:
            logger.info(f"Unmount verified at {mount_path}")
            return True

        if attempt < max_retries - 1:
            logger.info(f"Mount still present, waiting 5 seconds before retry...")
            time.sleep(5)

    logger.error(f"Failed to verify unmount at {mount_path} after {max_retries} attempts")
    return False


def cleanup_cache_members(env: EnvironmentConfig):
    """
    Cleanup cache group members.

    Steps:
    1. Get all cache members using get_cachemember
    2. Filter members matching the group_name prefix
    3. Stop each member using stop_cachemember
    4. Wait for status to become 3 (offline)
    5. Delete each member using delete_cachemember
    """
    mds_host = get_mds_host(env)
    mds_addr = env.mds_addr

    if not env.remote_caches:
        logger.info("No remote caches configured, skipping cache cleanup")
        return

    # Get group_name prefixes from remote_caches
    group_prefixes = set()
    for remote_cache in env.remote_caches:
        dingo_tool_path = remote_cache.dingo_tool_path
        group_name = remote_cache.remote_cache_conf.get('--group_name', '')
        if group_name:
            # Extract prefix (before the timestamp suffix)
            # Format: original_name-yy-MM-dd-HH-mm-SS
            parts = group_name.rsplit('-', 6)
            if len(parts) >= 7:
                prefix = '-'.join(parts[:-6])
                group_prefixes.add(prefix)
            else:
                group_prefixes.add(group_name)

    logger.info(f"Looking for cache members with group prefixes: {group_prefixes}")

    # Get all cache members
    cmd = build_get_cachemember_command(mds_addr, dingo_tool_path)
    returncode, stdout, stderr = _execute_env_command(env, mds_host, cmd)
    log_command(logger, cmd, f"returncode={returncode}")

    if returncode != 0:
        logger.error(f"Failed to get cache members: {stderr}")
        return

    # Parse JSON output to get member list
    try:
        members_data = json.loads(stdout)
        members = members_data.get('result').get('members', []) if isinstance(members_data, dict) else []
    except json.JSONDecodeError:
        logger.error(f"Failed to parse cache member list: {stdout}")
        members = []

    # Filter members matching our group prefixes
    target_members = []
    # Build mapping from listen_ip to host for SSH execution
    listen_ip_to_host = {}
    for remote_cache in env.remote_caches:
        listen_ip = remote_cache.remote_cache_conf.get('--listen_ip', '')
        if listen_ip:
            listen_ip_to_host[listen_ip] = remote_cache.host

    for member in members:
        member_id = member.get('member_id', '')
        group_name = member.get('group_name', '')
        member_ip = member.get('ip', '')

        for prefix in group_prefixes:
            if group_name.startswith(prefix):
                # Use remote_cache.host for SSH, not listen_ip
                ssh_host = listen_ip_to_host.get(member_ip, member_ip)
                target_members.append({
                    'member_id': member_id,
                    'group_name': group_name,
                    'status': member.get('state', 0),
                    'ip': member_ip,  # listen_ip for reference
                    'ssh_host': ssh_host  # actual host for SSH
                })
                logger.info(f"Found target member: {member_id} in group {group_name} on host {ssh_host} (listen_ip={member_ip})")
                break

    if not target_members:
        logger.info("No target cache members found")
        return

    # Stop each member
    for member_info in target_members:
        member_id = member_info['member_id']
        member_host = member_info.get('ssh_host', mds_host)

        logger.info(f"Stopping cache member: {member_id} on host {member_host}")

        # Build and execute stop command on the host where the member is running
        cmd = build_stop_cachemember_command(member_id, force=True)
        returncode, stdout, stderr = _execute_env_command(env, member_host, cmd)
        log_command(logger, cmd, f"returncode={returncode}")

    # Wait for members to go offline (status=3) and then delete
    max_wait_time = 180  # 3 minutes
    check_interval = 10  # 10 seconds
    start_time = time.time()

    while time.time() - start_time < max_wait_time:
        # Get all cache members again
        cmd = build_get_cachemember_command(mds_addr, dingo_tool_path)
        returncode, stdout, stderr = _execute_env_command(env, mds_host, cmd)

        if returncode != 0:
            logger.warning(f"Failed to get cache members during status check: {stderr}")
            time.sleep(check_interval)
            continue

        try:
            members_data = json.loads(stdout)
            members = members_data.get('result').get('members', []) if isinstance(members_data, dict) else []
        except json.JSONDecodeError:
            logger.error(f"Failed to parse cache member list: {stdout}")
            time.sleep(check_interval)
            continue

        # Check status of target members
        all_offline = True
        for member_info in target_members:
            member_id = member_info['member_id']
            found = False

            for member in members:
                if member.get('member_id') == member_id:
                    found = True
                    status = member.get('state', 0)
                    logger.info(f"Member {member_id} status: {status}")

                    if status != 3:  # Not offline
                        all_offline = False
                    break

            if not found:
                # Member not found means it's already gone
                logger.info(f"Member {member_id} not found (already removed)")

        if all_offline:
            logger.info("All target members are offline, deleting...")

            # Delete each member
            for member_info in target_members:
                member_id = member_info['member_id']

                logger.info(f"Deleting cache member: {member_id}")

                cmd = build_delete_cachemember_command(member_id, mds_addr, dingo_tool_path)
                returncode, stdout, stderr = _execute_env_command(env, mds_host, cmd)
                log_command(logger, cmd, f"returncode={returncode}")

            # Delete cache directories for each remote_cache
            for remote_cache in env.remote_caches:
                cache_dir = remote_cache.remote_cache_conf.get('--cache_dir', '')
                log_dir = remote_cache.remote_cache_conf.get('--log_dir', '')
                host = remote_cache.host

                # Delete cache_dir
                if cache_dir:
                    logger.info(f"Removing cache directory: {cache_dir} on host {host}")
                    rm_cmd = f"rm -rf {cache_dir}"
                    returncode, stdout, stderr = _execute_env_command(env, host, rm_cmd)
                    log_command(logger, rm_cmd, f"returncode={returncode}")
                    if returncode == 0:
                        logger.info(f"Removed cache directory: {cache_dir}")
                    else:
                        logger.warning(f"Failed to remove cache directory {cache_dir}: {stderr}")

                # Delete log_dir
                if log_dir:
                    logger.info(f"Removing log directory: {log_dir} on host {host}")
                    rm_cmd = f"rm -rf {log_dir}"
                    returncode, stdout, stderr = _execute_env_command(env, host, rm_cmd)
                    log_command(logger, rm_cmd, f"returncode={returncode}")
                    if returncode == 0:
                        logger.info(f"Removed log directory: {log_dir}")
                    else:
                        logger.warning(f"Failed to remove log directory {log_dir}: {stderr}")

            logger.info("Cache members cleanup completed")
            return

        logger.info("Some members still online, waiting...")
        time.sleep(check_interval)

    logger.warning("Timeout waiting for cache members to go offline")


def delete_filesystems(env: EnvironmentConfig):
    """
    Delete filesystems created by env_setup.

    Deletes all filesystems with names starting with the fs_name prefix from clients.
    """
    mds_host = get_mds_host(env)
    mds_addr = env.mds_addr
    dingo_tool_path = env.dingo_tool_path or "/usr/local/bin/dingo"

    # Get unique fs_name prefixes from clients
    fs_prefixes = set()
    for client in env.clients:
        fs_name = client.fs_name
        if fs_name:
            # Extract prefix (before timestamp suffix)
            # Format: original_name-yy-MM-dd-HH-mm-SS
            parts = fs_name.rsplit('-', 6)
            if len(parts) >= 7:
                prefix = '-'.join(parts[:-6])
                fs_prefixes.add(prefix)
            else:
                fs_prefixes.add(fs_name)

    if not fs_prefixes:
        logger.warning("No filesystem names found in clients")
        return

    logger.info(f"Looking for filesystems with prefixes: {fs_prefixes}")

    # List all filesystems
    from template.dingofs_command import DingoCommandTemplate
    cmd = DingoCommandTemplate.FileSystem.list_fs.format(
        dingo_tool_path=dingo_tool_path,
        mds_addr=mds_addr
    )

    returncode, stdout, stderr = _execute_env_command(env, mds_host, cmd)
    log_command(logger, cmd, f"returncode={returncode}")

    if returncode != 0:
        logger.error(f"Failed to list filesystems: {stderr}")
        return

    # Parse JSON output
    try:
        fs_data = json.loads(stdout)
        filesystems = fs_data.get('result', {}).get('fs_infos', []) if isinstance(fs_data, dict) else []
    except json.JSONDecodeError:
        logger.error(f"Failed to parse filesystem list: {stdout}")
        filesystems = []

    # Find filesystems matching our prefixes
    target_filesystems = []
    for fs in filesystems:
        fs_name = fs.get('fs_name', '')

        # Skip filesystems with DELETED in name
        if "DELETED" in fs_name.upper():
            logger.info(f"Skipping filesystem with DELETED in name: {fs_name}")
            continue

        for prefix in fs_prefixes:
            if fs_name.startswith(prefix):
                target_filesystems.append(fs_name)
                logger.info(f"Found target filesystem: {fs_name}")
                break

    if not target_filesystems:
        logger.info("No target filesystems found")
        return

    # Delete each filesystem
    for fs_name in target_filesystems:
        # Double check before deletion
        if "DELETED" in fs_name.upper():
            logger.warning(f"Skipping deletion for filesystem with DELETED: {fs_name}")
            continue

        logger.info(f"Deleting filesystem: {fs_name}")

        cmd = build_delete_fs_command(fs_name, mds_addr, dingo_tool_path)
        returncode, stdout, stderr = _execute_env_command(env, mds_host, cmd)
        log_command(logger, cmd, f"returncode={returncode}, stdout={stdout[:500] if stdout else ''}")

        if returncode == 0:
            logger.info(f"Filesystem deleted: {fs_name}")
        else:
            logger.error(f"Failed to delete filesystem {fs_name}: {stderr}")


def env_cleanup(env_name: str, dry_run: bool = False) -> EnvironmentConfig:
    """
    Cleanup DingoFS environment - unmount clients, stop caches, delete filesystems.

    Args:
        env_name: The environment name from env.yaml (e.g., 'env_29')
        dry_run: If True, commands are logged but not executed (default: False)

    Returns:
        EnvironmentConfig object that was used for cleanup
    """
    global _dry_run
    original_dry_run = _dry_run
    _dry_run = dry_run or _dry_run

    # Step 1: Parse environment
    env = parse_environment(env_name)
    if not env:
        _dry_run = original_dry_run
        raise ValueError(f"Environment '{env_name}' not found")

    logger.info(f"Starting environment cleanup: {env_name}")
    logger.info("=" * 60)

    # Step 2: Unmount clients
    logger.info("Step 1: Unmounting clients...")
    unmount_clients(env)

    # Step 3: Cleanup cache members
    logger.info("Step 2: Cleaning up cache members...")
    cleanup_cache_members(env)

    # Step 4: Delete filesystems
    logger.info("Step 3: Deleting filesystems...")
    delete_filesystems(env)

    logger.info("=" * 60)
    logger.info(f"Environment cleanup complete: {env_name}")

    _dry_run = original_dry_run
    return env

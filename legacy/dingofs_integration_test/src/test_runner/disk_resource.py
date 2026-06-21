"""Reusable helpers for loop-backed disk test resources."""

import posixpath
import shlex
import uuid
from typing import Any, Dict, List, Tuple


DEFAULT_DISK_RESOURCE_ROOT = "/tmp/dingofs-disk-resource-tests"


def disk_resource_key(name: str) -> str:
    return str(name or "disk1")


def build_disk_resource(
    runtime_tmp_dir: str,
    name: str,
    host: str,
    params: Dict[str, Any] = None,
) -> Dict[str, Any]:
    """Build a per-test loop disk resource with runtime-unique default paths."""
    params = params or {}
    key = disk_resource_key(name)
    runtime_root = runtime_tmp_dir or posixpath.join(
        DEFAULT_DISK_RESOURCE_ROOT,
        f"manual-{uuid.uuid4().hex[:8]}",
    )
    base_dir = posixpath.join(runtime_root, key, "disk")
    generated_img_path = posixpath.join(base_dir, "disk.img")
    generated_mount_dir = posixpath.join(base_dir, "mount")

    img_path = str(params.get("img_path") or generated_img_path)
    mount_dir = str(params.get("mount_dir") or generated_mount_dir)
    cache_dir = str(params.get("cache_dir") or posixpath.join(mount_dir, "cache_data"))

    return {
        "name": key,
        "host": host,
        "base_dir": base_dir,
        "img_path": img_path,
        "mount_dir": mount_dir,
        "cache_dir": cache_dir,
        "loop_dev": "",
        "generated_paths": not params.get("img_path") and not params.get("mount_dir"),
    }


def build_setup_commands(resource: Dict[str, Any], size_mb: int, ssh_user: str = "") -> Tuple[List[str], str]:
    img_path = str(resource["img_path"])
    mount_dir = str(resource["mount_dir"])
    base_dir = posixpath.dirname(img_path)

    quoted_img = shlex.quote(img_path)
    quoted_mount = shlex.quote(mount_dir)
    quoted_base = shlex.quote(base_dir)
    if ssh_user:
        owner_cmd = f"sudo chown {shlex.quote(ssh_user)}:{shlex.quote(ssh_user)} {quoted_mount}"
    else:
        owner_cmd = f"sudo chown $(id -un):$(id -gn) {quoted_mount}"

    loop_cmd = (
        f"LOOP=$(sudo losetup -f --show {quoted_img}) && "
        f"sudo mkfs.ext4 -q -m 1 \"$LOOP\" && "
        f"sudo mount \"$LOOP\" {quoted_mount} && "
        f"{owner_cmd} && "
        f"printf '%s\\n' \"$LOOP\""
    )
    return [
        "sudo -n true",
        "command -v losetup",
        "command -v mkfs.ext4",
        f"mkdir -p {quoted_base} {quoted_mount}",
        f"truncate -s {int(size_mb)}M {quoted_img}",
        loop_cmd,
    ], loop_cmd


def build_cleanup_commands(resource: Dict[str, Any], kill_cmd: str = "") -> List[str]:
    mount_dir = str(resource.get("mount_dir", "") or "")
    img_path = str(resource.get("img_path", "") or "")
    loop_dev = str(resource.get("loop_dev", "") or "")
    base_dir = str(resource.get("base_dir", "") or "")
    generated_paths = bool(resource.get("generated_paths", False))

    commands = []
    if kill_cmd:
        commands.append(kill_cmd)

    if mount_dir:
        quoted_mount = shlex.quote(mount_dir)
        commands.append(
            f"if mountpoint -q {quoted_mount}; then "
            f"sudo umount {quoted_mount} 2>/dev/null || sudo umount -l {quoted_mount} 2>/dev/null || true; "
            f"fi"
        )

    if loop_dev:
        commands.append(f"sudo losetup -d {shlex.quote(loop_dev)} 2>/dev/null || true")

    if img_path:
        quoted_img = shlex.quote(img_path)
        commands.append(
            f"sudo losetup -j {quoted_img} 2>/dev/null | cut -d: -f1 "
            f"| xargs -r -n1 sudo losetup -d 2>/dev/null || true"
        )
        commands.append(f"rm -f {quoted_img}")

    if generated_paths and base_dir:
        commands.append(f"rm -rf {shlex.quote(base_dir)}")
    elif mount_dir:
        commands.append(f"rmdir {shlex.quote(mount_dir)} 2>/dev/null || true")

    return commands


def build_statvfs_command(mount_dir: str) -> str:
    return (
        "python3 -c 'import os,sys; "
        "st=os.statvfs(sys.argv[1]); "
        "print(st.f_blocks, st.f_bfree, st.f_bavail, st.f_frsize)' "
        f"{shlex.quote(mount_dir)}"
    )


def parse_df_b1_line(output: str) -> Tuple[int, int, int]:
    parts = output.split()
    return int(parts[1]), int(parts[2]), int(parts[3])


def calculate_fill_bytes_from_statvfs(
    statvfs_output: str,
    free_space_ratio: float,
    min_free_mb: int,
    extra_fill_mb: int = 5,
) -> int:
    f_blocks, f_bfree_cur, f_bavail_cur, f_frsize = map(int, statvfs_output.strip().split())
    reserved_blocks = f_bfree_cur - f_bavail_cur
    target_f_bfree = max(int(float(free_space_ratio) * f_blocks) - 2, reserved_blocks + 1)
    target_f_bavail = max(0, target_f_bfree - reserved_blocks)
    extra_fill_blocks = int(extra_fill_mb) * 1024 * 1024 // f_frsize
    target_f_bavail = max(0, target_f_bavail - extra_fill_blocks)
    target_f_bavail = max(target_f_bavail, int(min_free_mb) * 1024 * 1024 // f_frsize)
    return (f_bavail_cur - target_f_bavail) * f_frsize


def calculate_fill_bytes_from_df(
    total_bytes: int,
    available_bytes: int,
    min_free_mb: int,
    free_space_ratio: float = 0.0,
    target_pct: int = 91,
) -> int:
    if free_space_ratio > 0:
        target_free_bytes = int(total_bytes * float(free_space_ratio))
    else:
        target_free_bytes = int(total_bytes * (100 - int(target_pct)) / 100)
    target_free_bytes = max(target_free_bytes, int(min_free_mb) * 1024 * 1024)
    return available_bytes - target_free_bytes


def build_fill_command(mount_dir: str, fill_file: str, fill_mb: int) -> str:
    fill_path = posixpath.join(mount_dir, fill_file)
    return f"dd if=/dev/zero of={shlex.quote(fill_path)} bs=1M count={int(fill_mb)} conv=fsync status=none 2>&1 || true"

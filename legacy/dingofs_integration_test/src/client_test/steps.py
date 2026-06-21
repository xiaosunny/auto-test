"""YAML step registry for client tests."""

STEP_METHODS = {
    # 单客户端挂载与基础 IO
    "mount_client": "_step_mount_client",
    "mount_client_with_conf": "_step_mount_client_with_conf",
    "mount_client_with_args": "_step_mount_client_with_args",
    "mount_client_basic": "_step_mount_client_basic",
    "verify_mount": "_step_verify_mount",
    "dd_write": "_step_dd_write",
    "dd_read": "_step_dd_read",
    "dd_write_with_verify": "_step_dd_write_with_verify",
    "dd_read_with_verify": "_step_dd_read_with_verify",
    "mutate_file": "_step_mutate_file",
    "verify_file_absent": "_step_verify_file_absent",
    "cleanup_client_data": "_step_cleanup_client_data",
    "stop_and_umount": "_step_stop_and_umount",
    "set_client_dingo_tool_path": "_step_set_client_dingo_tool_path",
    "restore_client_dingo_tool_path": "_step_restore_client_dingo_tool_path",

    # 磁盘容量测试
    "setup_test_disk": "_step_setup_test_disk",
    "setup_local_disk_resource": "_step_setup_test_disk",
    "fill_test_disk": "_step_fill_test_disk",
    "fill_local_disk_resource": "_step_fill_test_disk",
    "check_test_disk_usage": "_step_check_test_disk_usage",
    "check_local_disk_usage": "_step_check_test_disk_usage",
    "check_client_var": "_step_check_client_var",
    "check_client_log": "_step_check_client_log",
    "prepare_client_path": "_step_prepare_client_path",
    "cleanup_client_path": "_step_cleanup_client_path",
    "cleanup_test_disk": "_step_cleanup_test_disk",
    "cleanup_local_disk_resource": "_step_cleanup_test_disk",

    # 缓存管理
    "clear_local_cache": "_step_clear_local_cache",
    "cleanup_client_cache_dirs": "_step_cleanup_client_cache_dirs",
    "clear_remote_cache": "_step_clear_remote_cache",
    "drop_page_cache": "_step_drop_page_cache",
    "clear_local_cache_via_api": "_step_clear_local_cache_via_api",
    "clear_remote_cache_via_api": "_step_clear_remote_cache_via_api",
    "capture_cache_usage": "_step_capture_cache_usage",
    "verify_cache_usage_delta": "_step_verify_cache_usage_delta",
    "verify_cache_disk_dir_size_ratio": "_step_verify_cache_disk_dir_size_ratio",

    # 远程缓存节点生命周期
    "start_cache": "_step_start_cache",
    "stop_cache": "_step_stop_cache",
    "cleanup_cache_members": "_step_cleanup_cache_members",
    "verify_cache_member": "_step_verify_cache_member",
    "start_isolated_cache": "_step_start_isolated_cache",
    "stop_isolated_cache": "_step_stop_isolated_cache",
    "cleanup_isolated_cache_members": "_step_cleanup_isolated_cache_members",

    # fio 与多客户端并发
    "fio_write": "_step_fio_write",
    "fio_read": "_step_fio_read",
    "mount_clients": "_step_mount_clients",
    "verify_clients": "_step_verify_clients",
    "fio_write_clients": "_step_fio_write_clients",
    "fio_read_clients": "_step_fio_read_clients",
    "fio_mixed_clients": "_step_fio_mixed_clients",
    "cleanup_clients_data": "_step_cleanup_clients_data",
    "stop_and_umount_clients": "_step_stop_and_umount_clients",

    # 异常场景
    "kill_client": "_step_kill_client",
    "verify_client_exited": "_step_verify_client_exited",
    "smooth_upgrade_client": "_step_smooth_upgrade_client",
    "verify_client_process_exe": "_step_verify_client_process_exe",
    "mount_client_expect_fail": "_step_mount_client_expect_fail",
}

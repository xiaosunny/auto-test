# ---------------------- 定义静态嵌套类（无动态逻辑，编辑器自动补全） ----------------------
class DingoCommandTemplate:
    class FileSystem:
        # 创建rados文件系统
        create_fs_rados = "{dingo_tool_path} fs create {fsname} --storagetype rados --rados.username {rados_username} --rados.key {rados_key} --rados.mon {rados_mon} --rados.poolname {rados_poolname} --rados.clustername {rados_clustername} --mdsaddr {mds_addr} --partitiontype {partition_type} --format json"
        # 创建s3文件系统
        create_fs_s3 = "{dingo_tool_path} fs create {fsname} --storagetype s3  --s3.ak {s3_ak} --s3.sk {s3_sk} --s3.endpoint {s3_endpoint} --s3.bucketname {s3_bucketname}  --mdsaddr {mds_addr} --partitiontype {partition_type} --format json"
        # 删除文件系统
        delete_fs = "{dingo_tool_path} fs delete {fsname} --mdsaddr {mds_addr} --noconfirm --format json"
        # 查询文件系统
        list_fs = "{dingo_tool_path} fs list --mdsaddr {mds_addr} --format json"
        # 挂载文件系统
        mount_fs = "LD_PRELOAD=/lib64/libjemalloc.so.2 numactl --cpunodebind=0 --membind=0 {dingo_tool_path} fs mount mds://{mds_addr}/{fs_name} {mount_path}"
        # 卸载文件系统
        umount_fs = "{dingo_tool_path} fs umount -l {mount_path}"
        # 强制卸载文件系统（杀死相关进程）
        stop_fs = "ps -ef | grep {dingo_tool_path} | grep {mount_path} | grep -v grep | awk '{{print $2}}' | xargs sudo kill -9"
        
    class Quota:
        # 设置目录配额
        set_folder_quota = "{dingo_tool_path} fs quota set --fsname {fsname} --path {path} --capacity {capacity} --inodes {inodes} --mdsaddr {mds_addr} --rpcretrytimes 100"
        # 设置文件系统配额
        set_fs_quota = "{dingo_tool_path} fs config set --fsname {fsname} --capacity {capacity} --inodes {inodes} --mdsaddr {mds_addr}"
        # 查询文件系统配额
        get_fs_quota = "{dingo_tool_path} fs config get --fsname {fsname} --mdsaddr {mds_addr}"
        # 查询目录配额
        get_folder_quota = "{dingo_tool_path} fs quota get --fsname {fsname} --path {path} --mdsaddr {mds_addr} --rpcretrytimes 100"
        # 清除文件系统配额（将容量和inode数设置为0）
        clear_fs_quota = "{dingo_tool_path} fs config set --fsname {fsname} --capacity 0 --inodes 0 --mdsaddr {mds_addr}"
        # 清除目录配额
        delete_quota = "{dingo_tool_path} fs quota delete --fsname {fsname} --path {path}  --mdsaddr {mds_addr} --rpcretrytimes 100"

    class CacheGroup:
        # 使用配置文件加入远程cache成员
        join_remote_cache_conf = "{dingo_tool_path} cache start --flagfile  {cache_conf} --mdsaddr={mds_addr} --format json"
        # 使用命令行参数加入远程cache成员
        join_remote_cache_command = "LD_PRELOAD=/lib64/libjemalloc.so.2 numactl --cpunodebind=0 --membind=0 {dingo_tool_path} cache start --id {member_id}"
        # 结束远程cache成员进程
        stop_cachemember = "ps -ef | grep dingo-cache | grep {member_id} | grep -v grep | awk '{{print $2}}' | xargs sudo kill {force_flag}"
        # 获取远程cache成员进程信息
        get_cachemember_process = "ps -ef | grep dingo-cache | grep {member_id} | grep -v grep"
        # 获取所有缓存组列表
        get_cachegroup = "{dingo_tool_path} cache group list --mdsaddr {mds_addr} --format json"
        # 获取所有缓存成员列表
        get_cachemember = "{dingo_tool_path} cache member list --mdsaddr {mds_addr} --format json"
        # 删除远程cache成员
        delete_cachemember = "{dingo_tool_path} cache member delete {member_id} --mdsaddr {mds_addr} --noconfirm --format json"
        # 缓存组成员厉害缓存组
        leave_cachemember = "{dingo_tool_path} cache member leave --group {group_name} --memberid {member_id} --ip {listen_ip} --port {member_port} --mdsaddr={mds_addr} --format json"
        # 解锁远程cache成员（如果成员处于锁定状态，可以使用此命令解锁）
        unlock_cachemember = "{dingo_tool_path} cache member unlock  --memberid {member_id}  --ip {listen_ip} --port {member_port} --mdsaddr {mds_addr} --format json"
        # 设置远程cache成员权重
        set_cachemember_weight = "{dingo_tool_path} cache member set  --memberid {member_id} --ip {listen_ip} --port {member_port} --weight {weight_value} --mdsaddr={mds_addr} --format json"

    class Linux:
        list_files = "ls -l {directory}"
        check_disk_usage = "du -sh {path}"
        remove_file = "rm -f {path}"
        remove_dir = "rm -rf {path}"
        create_dir = "mkdir -p {path}"
        move = "mv {src} {dst}"
        copy_file = "cp {src} {dst}"
        copy_dir = "cp -r {src} {dst}"
        create_file = "dd if=/dev/zero of={path} bs={bs} count={count} 2>&1"
        append_file = "dd if=/dev/zero bs={bs} count={count} >> {path} 2>&1"
        hard_link = "ln {src} {link}"
        symbolic_link = "ln -s {src} {link}"
        list_file_detail = "ls -la {path}"
        list_dir_detail = "ls -ld {path}"

# 实例化（直接用，无需转换）
dingofs_cmd_template = DingoCommandTemplate()
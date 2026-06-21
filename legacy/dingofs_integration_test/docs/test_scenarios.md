# DingoFS 自动化测试场景文档

> 环境：40集群（10.220.32.40 / 10.220.32.41 / 10.220.32.42）
> 版本：v51
> 更新日期：2026-05-29
> 统计口径：按 `CaseDiscovery` 发现的独立 YAML 用例统计，`common/` 下共享片段不计入。
> 总用例数：188 个（非 quota 94 个 + quota 94 个）

---

## 测试模块总览

| 模块 | 命令 | 用例数 | 说明 |
|------|------|--------|------|
| cache_node | `python run_tests.py cache_node` | 22 | 缓存节点启动/启动失败校验/成员管理/进程异常/remote_cache_disk 磁盘容量与多 cache_dir |
| client | `python run_tests.py client` | 66 | 客户端功能测试（smoke/缓存/缓存过期/缓存一致性/挂载/QoS/写入模式/本地磁盘/单客户端/多客户端/挂载边界/进程异常/平滑升级） |
| fault | `python run_tests.py fault` | 6 | 框架原生驱动的缓存集群异常/恢复验证，不依赖外部故障注入工具 |
| quota | `python run_tests.py quota` | 94 | 配额管理（fs/root/sub/multi） |

---

## 一、缓存节点测试（cache_node_test_cases，22 个）

### 冒烟（2 个）

| 用例 | 验证点 |
|------|--------|
| cache_node_basic_smoke | 单节点启动 → 进程检查 → group/member 查询 → 优雅停止 |
| smoke_cache_start_with_args | args 启动单个缓存节点 → 验证进程和 member online → 优雅停止 |

### 启动方式（2 个）

| 用例 | 验证点 |
|------|--------|
| cache_start_with_conf | conf 启动 → 验证进程 → kill → 验证退出 |
| cache_start_with_args | args 启动 → 验证进程 → kill → 验证退出 |

### 启动失败与参数校验（5 个）

| 用例 | 验证点 |
|------|--------|
| missing_required_params | 缺少必要参数时启动失败并输出明确错误 |
| duplicate_member_id | member_id 冲突时启动失败或被拒绝加入 |
| listen_port_conflict | 监听端口冲突时启动失败 |
| group_name_empty | group_name 为空时启动失败 |
| cache_dir_permission_denied | cache_dir 无访问权限时启动失败且不注册异常 member |

### 缓存组管理（1 个）

| 用例 | 验证点 |
|------|--------|
| list_cache_groups | 启动 3 节点 → 验证组存在 → 验证成员数=3 |

### 缓存成员管理（6 个）

| 用例 | 验证点 |
|------|--------|
| list_cache_members | 启动 2 节点验证 count=2 → 启动第 3 节点验证 count=3 |
| set_cache_member_weight | 设置权重 50/200/100，每次通过 list_cache_members 验证 weight 值生效 |
| unlock_cache_member | 验证解锁前 locked=true → 解锁 → 验证 locked=false |
| leave_cache_member | leave + kill → 验证成员数减少 |
| delete_cache_member | stop_cache_graceful → 验证成员数减少 |
| stop_cache_graceful | 逐个优雅停止 → 每次验证成员数递减 |

### 进程异常（2 个）

| 用例 | 验证点 |
|------|--------|
| cache_node_kill9_restart | kill -9 强制终止 → MDS 标记 locked/offline → unlock → 重新启动恢复在线 |
| cache_node_kill15_restart | kill -15 优雅退出 → MDS 标记 locked/offline → unlock → 重新启动恢复在线 |

### remote_cache_disk 磁盘能力（4 个，独立分类）

| 用例 | 验证点 |
|------|--------|
| remote_cache_10pct_threshold | remote cache node 磁盘剩余低于 10% → `cache_full=1` → 日志出现容量阈值告警 |
| remote_cache_5pct_threshold | remote cache node 磁盘剩余低于 5% → `cache_full=1` → 日志显示 5% 阈值 |
| remote_cache_multi_cache_dirs | 通过逗号分隔的 `--cache_dir` 启动 → 验证 member online 和两个 disk cache 实例初始化 |
| remote_cache_single_node_multi_dir_size_ratio | 通过 `path:size` 格式配置两个 `cache_dir` 启动 → 验证 member online 和两个 disk cache 实例初始化 |

> remote_cache_disk 容量阈值类用例依赖 loop 设备和 mount 操作，属于主机级资源变更。当前由 `src/test_runner/disk_resource.py` 基于 runtime cache group 自动分配唯一 img/mount/cache_dir 路径，并在用例级 finally 清理 mount、loop 和镜像文件；清理只释放本用例创建或绑定到本用例 img 的 loop 设备，不使用全局 `losetup -D`。多 cache_dir 用例只验证 remote cache node 启动和 disk cache 实例初始化，不验证客户端真实 IO 分布策略。

---

## 二、客户端功能测试（client_test_cases，66 个）

### 冒烟（8 个）

| 用例 | 验证点 |
|------|--------|
| smoke_mount_basic | basic 无参数挂载 → 验证挂载点 → 卸载 |
| smoke_mount_with_args | args 挂载 → 验证挂载点 → 卸载 |
| smoke_mount_with_conf_file | conf 挂载 → 验证挂载点 → 卸载 |
| smoke_rw_basic_1m | conf 挂载 → 1MB dd 写读 → SHA256 校验 → 清理卸载 |
| smoke_cache_mount_basic | 本地 disk cache CTO 挂载 → 1MB dd 写读 → SHA256 校验 → 清理卸载 |
| smoke_writeback_mount_basic | writeback 挂载 → 写入 checksum → 卸载 flush → 重挂载读取校验 |
| smoke_fio_rw_pattern | 单客户端 fio 顺序/随机小 I/O |
| smoke_remote_cache_e2e | 共享远程缓存组挂载 → 远程缓存写入和读取路径校验 |

### 挂载方式（3 个）

| 用例 | 说明 |
|------|------|
| mount_with_conf_file | `mode: conf` 配置文件挂载 |
| mount_with_args | `mode: args` 命令行参数挂载 |
| mount_no_args | `mode: basic` 无参数挂载 |

### 缓存策略（11 个）

使用 `dd_write_with_verify` / `dd_read_with_verify` + `dingo fs stats` 验证缓存数据路径。

**本地磁盘缓存（2 个）：**

| 用例 | 写 verify | 读 verify |
|------|----------|----------|
| local_disk_cache_cto | fuse_write>0 | 首读: object_get>0, blockcache_cache>0 / 二读: blockcache_load>0 |
| local_disk_cache_writeback | fuse_write>0, blockcache_stage>0 | blockcache_load>0 |

**本地 stage + 远程缓存（4 个）：** fill_true/false × cto/writeback

**仅远程缓存（4 个）：** fill_true/false × cto/writeback

**无缓存（1 个）：** fuse_write>0, blockcache/remotecache 全=0

### 缓存过期失效（2 个）

通过 HTTP flags API 将 `cache_expire_s` 临时设为 `1`，配合较短的 `cache_cleanup_expire_interval_ms` 触发缓存清理，再用 `dd_read_with_verify` + stats 验证回源和重新缓存路径。

| 用例 | 场景 | 验证点 |
|------|------|--------|
| local_disk_cache_expire_fallback | 客户端本地磁盘缓存过期 | 过期前 blockcache_load>0；过期清理后 object_get>0 + blockcache_cache>0；再次读取 blockcache_load>0 |
| remote_cache_expire_fallback | 分布式远程缓存节点缓存过期 | 过期前 remotecache_load>0；远程缓存节点清理后读取仍通过 remotecache 服务回源；再次读取 remotecache_load>0 |

### 本地缓存一致性（5 个）

这组用例先读取并热缓存旧版本，再执行文件语义变更，最后 drop page cache 并用独立 expected source 的 SHA256 校验结果，避免把挂载路径旧缓存读回误当作期望值。

| 用例 | 场景 | 验证点 |
|------|------|--------|
| local_cache_consistency_overwrite | 同路径覆盖写 | 读取必须返回覆盖后的 v2，不能返回 v1 旧缓存 |
| local_cache_consistency_append | append 追加 | 读取必须返回 v1+v2，不能只返回 v1 |
| local_cache_consistency_truncate | truncate 截断 | 读取必须返回截断后的内容，不能返回旧完整文件 |
| local_cache_consistency_unlink_recreate | 删除后同名重建 | 读取必须返回重建后的新文件，不能返回已删除旧文件 |
| local_cache_consistency_rename_recreate_old | rename 后旧路径重建 | 新路径读到 rename 前内容；旧路径重建后读到新内容 |

### 本地磁盘容量（4 个）

这些用例复用 `src/test_runner/disk_resource.py`，在客户端主机上创建运行时唯一 loop 文件系统，并由 executor 自动把本次 `cache_dir` 注入 `mount_client`。用例级 finally 会兜底卸载客户端、释放 loop、删除镜像文件，不使用固定 `/tmp/cache_disk_test*` 路径，也不执行全局 `losetup -D`。

> 客户端本地磁盘用例不复用 remote cache node 的 `cache_full=1` / 日志断言语义；当前以 `statvfs` 证明磁盘压力条件成立，再用真实读写、checksum、重挂载验证本地 cache/stage 在该条件下的行为。

| 用例 | 场景 | 验证点 |
|------|------|--------|
| local_cache_10pct_threshold | 挂载前本地 cache 磁盘剩余低于 10% | statvfs 确认阈值条件 + 真实读写 IO 成功 |
| local_stage_5pct_threshold | 挂载前本地 stage 磁盘剩余低于 5% | statvfs 确认阈值条件 + writeback flush 后重挂载读校验 |
| local_cache_disk_full_read_fallback | 运行中填满本地 cache 磁盘 | 读取可从后端返回且 checksum 一致 |
| local_stage_disk_full_writeback | 运行中填满本地 stage 磁盘 | writeback 写入后卸载 flush，重挂载读取 checksum 一致 |
> `local_cache_dir_permission_denied.yaml.disabled` 目前只保留排障上下文，文件扩展名不进入 `CaseDiscovery` 执行集合。

### 写入模式（3 个）

| 用例 | 写 verify | 读 verify（重挂载后） |
|------|----------|---------------------|
| write_through | fuse_write>0 | fuse_read>0 |
| write_back_all | fuse_write>0, blockcache_stage>0 | fuse_read>0 |
| write_back_suffix | .dat: fuse_write>0 / .txt: blockcache_stage>0 | fuse_read>0 |

### 客户端平滑升级（1 个）

| 用例 | 验证点 |
|------|--------|
| client_smooth_upgrade_remount | 当前客户端 writeback 写入 fio md5 数据 → 不卸载，直接启动目标 dingo-client 二进制触发同挂载点平滑升级 → 验证运行中进程 exe 已切换且挂载点可访问 → 读取并校验升级前数据完整性 |

> 平滑升级用例依赖环境配置 `smooth_upgrade_target_client_binary` 指向目标 `dingo-client` 可执行文件。`env_40_dingofs` / `env_40_dingofs-tikv` 当前配置为 `/home/dingofs/.dingo/components/dingo-client/v1/dingo-client`；本地 `--check/--validate-only` 只校验 YAML 和步骤契约，不检查远端二进制是否存在。

### 数据完整性校验约定

`dd_*_with_verify` 使用框架级 `checksum: sha256`，写入后记录远端文件整体 SHA256，读取时重新计算并比对。该方式适合写模式、重挂载、持久化等小数据正确性验证；不建议在缓存路径统计用例中随意开启，避免 `sha256sum` 额外读文件影响后续缓存状态。

`fio_*` 使用 fio 原生 `verify_data: md5`，写入时嵌入校验头，读取时由 fio 校验数据完整性。该方式适合异常恢复、重挂载、多客户端一致性验证；性能、QoS 类用例默认不开启，避免校验开销影响指标。

### IO 限速（2 个，使用 fio）

参考 JuiceFS QoS 验证：fio JSON 输出精确校验，20% 容差。

| 用例 | 限速参数 | fio 模式 | verify |
|------|---------|---------|--------|
| bandwidth_read_limit | 50MB/s | read bs=1M size=500M | bw_mb_max≤60 |
| bandwidth_write_limit | 50MB/s | write bs=1M size=500M | bw_mb_max≤60 |

### 多客户端并发（13 个）

3 节点并发挂载/读写/卸载，使用 `fio_write_clients` / `fio_read_clients`。

| 分类 | 用例数 | 场景 |
|------|--------|------|
| 写入模式 | 2 | writeback / write-through |
| 块大小 | 6 | 4K / 128K / 256K / 4M / 16M / 64M |
| I/O 模式 | 4 | 顺序 / 随机 / 混合读写 / 跨客户端可见性 |
| 数据量 | 3 | 1G / 20G / 100G |

### 单客户端场景（11 个）

使用 `fio_write` / `fio_read` 验证单客户端读写能力。

| 分类 | 用例数 | 场景 |
|------|--------|------|
| 块大小 | 6 | 4K / 128K / 256K / 4M / 16M / 64M |
| I/O 模式 | 2 | 顺序 / 随机 |
| 数据量 | 3 | 1G / 20G / 100G |

### 挂载边界（2 个）

| 用例 | 验证点 |
|------|--------|
| TC-CLIENT-EXC-02 挂载时指定不存在的缓存组 | 指定 `--cache_group=non_existent_group_xyz` 挂载，期望启动失败并输出 `Fail to sync members from mds` |
| TC-CLIENT-EXC-03 缓存组无 online 成员时客户端挂载验证 | 预清理专用缓存组残留 member 后只启动 cache1，kill 后验证 member 存在但 online=0，客户端指定该缓存组仍可挂载，最后删除 offline member 并验证 group 下无残留成员 |

### 进程异常（1 个）

| 用例 | 验证点 |
|------|--------|
| TC-CLIENT-EXC-01 客户端 SIGTERM 优雅关闭验证 | 写入 fio md5 数据 → kill -15 → 验证进程退出和挂载点卸载 → 重挂载后校验数据完整性 |

---

## 三、原生异常场景测试（fault_test_cases，6 个）

`FaultTestExecutor` 继承客户端功能测试能力，并通过框架自身的 cache 生命周期、成员状态、权重和数据分布校验步骤驱动异常场景。这一模块不依赖外部故障注入工具，适合纳入功能自动化主工程。

### 冒烟（1 个）

| 用例 | 验证点 |
|------|--------|
| FAULT-CACHE-SMOKE-01 | 3 节点缓存集群写入小数据 → 停止 1 节点 → online=2 → 读取校验 → 恢复后再次校验 |

### 缓存集群变更（5 个，regression/nightly）

| 用例 | 操作 | verify |
|------|------|--------|
| FAULT-CACHE-01 缩容 | stop 1 节点 | verify_cache_member online=2 → 读取正常 → 恢复 online=3 |
| FAULT-CACHE-02 权重归零 | set weight=0 | verify weight=0 → cache1 used_bytes=0 + cache2/3 used_bytes>0 |
| FAULT-CACHE-03 缩扩容 | stop 2 节点 → start | verify online=1→读写正常→恢复 online=3 |
| FAULT-CACHE-04 缩为 0 | stop 全部 | verify online=0 → object_get>0, remotecache_load=0（走 S3）→ 恢复 online=3 → remotecache_load>0 |
| FAULT-CACHE-05 权重比例 | set weight 600:300:300 | verify_cache_weight_ratio 数据按 2:1:1 分布（容差 10%） |

---

## 四、配额测试（quota_test_cases，94 个）

配额用例覆盖文件系统、根目录、子目录、多层子目录、多文件系统之间的容量和 inode 限制，以及文件/目录操作对配额的影响。

| 分类 | 用例数 | 场景 |
|------|--------|------|
| verify_fs_quota | 13 | 文件系统级 capacity/inodes 配额，删除、编辑、重命名、硬链接、软链接等操作 |
| verify_root_folder_quota | 13 | 根目录 folder quota，覆盖容量、inode、删除、编辑、重命名、硬链接、软链接 |
| verify_sub_folder_quota | 17 | 子目录 folder quota，覆盖容量、inode、删除重建、重命名、跨 root/sub 移动 |
| verify_both_root_sub_folder_quota | 4 | 根目录和子目录同时设置 quota 时，分别验证 root/sub 的 capacity 与 inodes 生效 |
| verify_fs_quota_with_folder_quota | 4 | 文件系统 quota 与 folder quota 叠加时，验证 root/sub 目录限制优先级与生效范围 |
| verify_multi_fs_quota | 12 | 多文件系统之间复制/移动文件和目录，验证目标 root/sub folder quota 限制 |
| verify_multi_sub_folder | 31 | 多层子目录 quota，覆盖 leaf/root/each folder 配额、跨层级移动/复制、硬链接、软链接 |

---

## 验证工具说明

| 工具 | 使用场景 | 说明 |
|------|---------|------|
| `dd + dingo fs stats` | 缓存路径验证 | `dd_write_with_verify` / `dd_read_with_verify`，stats 采集 fuse/blockcache/object/remotecache 指标 |
| `fio --output-format=json` | QoS/多客户端性能 | `fio_write` / `fio_read`，精确 bw/iops/lat 校验 |
| `dingo cache member list` | 缓存成员状态 | `verify_cache_member`：total_count / online_count（支持轮询等待心跳超时） |
| `curl vars API` | 缓存节点数据量 | `verify_cache_node_usage`：检查 disk_cache_used_bytes |
| `verify_cache_weight_ratio` | 权重比例验证 | 对比各节点 used_bytes 与权重的比例偏差 |
| `iflag=direct` | 绕过页缓存 | 验证第二次读取的真实缓存路径 |
| `dingo quota` / 文件系统操作 | 配额验证 | 设置 fs/folder quota 后，通过创建、删除、移动、复制、链接等操作验证 capacity/inodes 限制 |

---

## 执行命令

```bash
# ── 缓存节点测试（22 个） ────────────────────────────────
python run_tests.py cache_node --env env_40_dingofs
python run_tests.py cache_node --env env_40_dingofs --case startup_negative  # 启动失败与参数校验
python run_tests.py cache_node --env env_40_dingofs --case process_exception  # 进程异常
python run_tests.py cache_node --env env_40_dingofs --case remote_cache_disk  # 远程缓存磁盘容量与多 cache_dir

# ── 客户端功能测试（66 个） ──────────────────────────────
python run_tests.py client --env env_40_dingofs                          # 全部
python run_tests.py client --env env_40_dingofs --case verify_client/cache/mode      # 缓存策略（11个）
python run_tests.py client --env env_40_dingofs --case verify_client/cache/expiry    # 缓存过期失效（2个）
python run_tests.py client --env env_40_dingofs --case verify_client/local_disk      # 客户端本地磁盘（4个）
python run_tests.py client --env env_40_dingofs --case verify_client/mount_method
python run_tests.py client --env env_40_dingofs --case verify_client/write_mode
python run_tests.py client --env env_40_dingofs --case verify_client/qos
python run_tests.py client --env env_40_dingofs --case client_io/single_client_io
python run_tests.py client --env env_40_dingofs --case client_io/multi_client_io
python run_tests.py client --env env_40_dingofs --case verify_client/mount_boundary
python run_tests.py client --env env_40_dingofs --case verify_client/process_exception
python run_tests.py client --env env_40_dingofs --case verify_client/upgrade         # 客户端平滑升级（1个）

# ── 原生异常场景测试（6 个） ─────────────────────────────
python run_tests.py fault --env env_40_dingofs                           # 全部
python run_tests.py fault --env env_40_dingofs --case cache_cluster      # 缓存集群异常（6个）

# ── 配额测试（94 个） ────────────────────────────────────
python run_tests.py quota --env env_40_dingofs

# ── 单个场景 ─────────────────────────────────────────────
python run_tests.py client --env env_40_dingofs --case verify_client/cache/mode/no_cache.yaml
python run_tests.py fault --env env_40_dingofs --case cache_cluster/update_cache_weight_to_zero.yaml
```

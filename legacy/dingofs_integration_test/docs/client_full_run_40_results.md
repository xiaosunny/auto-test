# client_test_cases 全量执行结果

执行日期：2026-05-27（Asia/Shanghai）

用例目录：`testcases/client_test_cases`

## 执行命令

```bash
python3 run_tests.py client --check
python3 run_tests.py client --env env_40_dingofs --cleanup-on-failure --report-dir allure-results/client-full-env_40_dingofs
python3 run_tests.py client --env env_40_dingofs-tikv --cleanup-on-failure --report-dir allure-results/client-full-env_40_dingofs-tikv
```

## 校验结果

`python3 run_tests.py client --check` 通过：

- Found 69 test cases
- Errors: 0
- Warnings: 0

## 汇总

| 环境 | Total | Passed | Failed | Skipped | Duration |
| --- | ---: | ---: | ---: | ---: | ---: |
| `env_40_dingofs` | 69 | 65 | 4 | 0 | 5094.51s |
| `env_40_dingofs-tikv` | 69 | 62 | 7 | 0 | 4532.66s |

## 失败用例

### env_40_dingofs

| 用例 | 失败步骤 | 失败信息 |
| --- | --- | --- |
| `local_cache_dir_permission_denied_fallback` | Step 4 `verify_mount` | `Mount verification failed:` |
| `TC-QOS-01 读IOPS限速（100 IOPS）` | Step 7 `dd_read_with_verify` | `iops_max: actual=3367.0, expect=120 -> FAIL` |
| `TC-QOS-02 写IOPS限速（50 IOPS）` | Step 3 `dd_write_with_verify` | `iops_max: actual=3223.5, expect=60 -> FAIL` |
| `TC-CLIENT-UPGRADE-001 客户端平滑升级重挂载数据一致性` | Step 1 `set_client_dingo_tool_path` | `dingo_tool_path is not executable on 10.220.32.40: /home/dingofs/pkg/v52/dingo` |

### env_40_dingofs-tikv

| 用例 | 失败步骤 | 失败信息 |
| --- | --- | --- |
| `TC-SC-11 Single-Client 100G Total Write Test` | Step 1 `fio_write` | `Command timed out after 600s on 10.220.32.40` |
| `本地磁盘缓存 | Writeback模式` | Step 3 `dd_write_with_verify` | `blockcache_stage: actual=0, expect=>0 -> FAIL` |
| `本地stage+远程缓存（不开启本地cache读取） | fill=False | writeback` | Step 3 `dd_write_with_verify` | `blockcache_stage: actual=0, expect=>0 -> FAIL` |
| `local_cache_dir_permission_denied_fallback` | Step 4 `verify_mount` | `Mount verification failed:` |
| `TC-QOS-01 读IOPS限速（100 IOPS）` | Step 7 `dd_read_with_verify` | `iops_max: actual=3345.3, expect=120 -> FAIL` |
| `TC-QOS-02 写IOPS限速（50 IOPS）` | Step 3 `dd_write_with_verify` | `iops_max: actual=3019.4, expect=60 -> FAIL` |
| `TC-CLIENT-UPGRADE-001 客户端平滑升级重挂载数据一致性` | Step 1 `set_client_dingo_tool_path` | `dingo_tool_path is not executable on 10.220.32.40: /home/dingofs/pkg/v52/dingo` |

## 备注

- `env_40_dingofs-tikv` 执行前检测到共享远程缓存组 `client-gn-auto` 的旧成员不在线，套件已清理并重建缓存组，待成员 online 后继续执行。
- 两个环境的 Allure 输出目录均提示未发现 test results：`allure-results/client-full-env_40_dingofs`、`allure-results/client-full-env_40_dingofs-tikv`。
- `local_cache_dir_permission_denied_fallback` 在两个环境均表现为挂载命令返回 0，但 `verify_mount` 阶段访问挂载点超时或失败。
- 两个 QoS IOPS 用例均是 IOPS 限速未生效，读写链路本身的基础统计项通过。

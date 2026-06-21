# Remote Cache Base Conf Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Switch the 16-cluster cache node from the repo-local cache template to the real remote `dingo-cache.conf`.

**Architecture:** Keep the existing runner behavior: `cache_nodes[].cache_conf` may point to either a local file or a remote file. For the 16 cluster, configure `cache_conf` as the remote real base conf so the runner downloads it, overlays scenario cache settings, archives the base/effective confs, uploads the effective conf, and starts `dingo-cache` with that uploaded file.

**Tech Stack:** YAML cluster config, Python runner validation, real DingoFS matrix CLI.

---

## File Structure And Responsibilities

- Modify `config/clusters/sunjj_32_16_single_client.yaml`: set `cache_nodes[0].cache_conf` to the real remote `dingo-cache.conf` path on `10.220.32.16`.
- Keep `config/templates/cache.conf.example`: leave it as an example/fallback template; do not use it for the real 16-cluster cache node when the remote base conf is available.
- Use existing validation tools: `tools/validate_config.py` and `tools/run_matrix.py`.

## Task 1: Switch 16 Cluster Cache Base Conf

- [x] **Step 1: Update the 16-cluster cache node config**

Change:

```yaml
cache_conf: config/templates/cache.conf.example
```

to:

```yaml
cache_conf: /mnt/disk7/jenkins/jenkins_workdir/dingofs-discache/script_cache_30020/dingo-cache.conf
```

in `config/clusters/sunjj_32_16_single_client.yaml`.

- [x] **Step 2: Validate static config**

Run:

```bash
python3 tools/validate_config.py --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --scenarios config/scenarios.yaml
```

Expected: exit 0 and output includes:

```text
cluster=sunjj-32-16-single-client
scenarios=10
```

- [x] **Step 3: Run focused real smoke**

Run:

```bash
python3 tools/run_matrix.py --real --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --scenario remote-read-cache --case testcases/remote_cache/read_cache_hit.yaml --run-id real-remote-cache-base-conf-smoke-20260526
```

Expected: exit 0 and output includes:

```text
remote-read-cache: passed testcases/remote_cache/read_cache_hit.yaml
```

- [x] **Step 4: Verify remote base conf artifact exists**

Run:

```bash
test -s output/runs/real-remote-cache-base-conf-smoke-20260526/scenarios/remote-read-cache/configs/cache-1.cache.base.conf
```

Expected: exit 0.

- [x] **Step 5: Verify lifecycle uses uploaded effective cache conf**

Run:

```bash
python3 - <<'PY'
import json
from pathlib import Path
path = Path("output/runs/real-remote-cache-base-conf-smoke-20260526/scenarios/remote-read-cache/lifecycle.json")
data = json.loads(path.read_text())
node = data["cache"]["nodes"][0]
print(node["remote_effective_conf"])
print(node["start"]["command"])
assert node["remote_effective_conf"] == "/tmp/dingofs-it/real-remote-cache-base-conf-smoke-20260526/remote-read-cache/cache-1.cache.conf"
assert "--conf /tmp/dingofs-it/real-remote-cache-base-conf-smoke-20260526/remote-read-cache/cache-1.cache.conf" in node["start"]["command"]
PY
```

Expected: exit 0.

- [x] **Step 6: Run post-smoke health-only check**

Run:

```bash
python3 tools/run_matrix.py --real --controller config/controller_sunjj_32_16.yaml --cluster config/clusters/sunjj_32_16_single_client.yaml --suite full --health-only --run-id real-health-only-after-remote-cache-base-conf-20260526
```

Expected: exit 0 and all seven scenarios report `health-only passed`.

- [x] **Step 7: Verify no real runner remains**

Run:

```bash
pgrep -af "tools/run_matrix.py --real"
```

Expected: exit 1, meaning no matching process remains.

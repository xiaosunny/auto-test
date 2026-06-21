from __future__ import annotations

import argparse
import json
import shlex
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from framework.config.loader import load_cluster, load_controller
from framework.health.checks import collect_cluster_health
from framework.remote.ssh import SshCommandRunner


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--controller", default="config/controller.yaml")
    parser.add_argument("--cluster", default="config/clusters/default_3c3cache.yaml")
    parser.add_argument("--cache-group", default="default")
    parser.add_argument("--json-output")
    args = parser.parse_args()

    report = run_prechecks(
        controller_path=Path(args.controller),
        cluster_path=Path(args.cluster),
        cache_group_name=args.cache_group,
    )
    _print_report(report)
    if args.json_output:
        output_path = Path(args.json_output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    return 0 if report["status"] == "passed" else 1


def run_prechecks(
    *,
    controller_path: Path,
    cluster_path: Path,
    cache_group_name: str,
) -> dict:
    project_root = Path.cwd()
    controller = load_controller(controller_path, project_root)
    cluster = load_cluster(cluster_path)
    runner = SshCommandRunner(cluster.ssh)

    checks = [
        _check_dingo_binary(cluster, runner, controller.tools.dingo_bin),
        _check_allure_command(),
        _check_ssh_connectivity(cluster, runner),
        _check_remote_client_conf(cluster, runner),
        _check_remote_cache_conf(cluster, runner),
        _check_remote_mount_parent(cluster, runner),
        _check_cluster_health(
            cluster,
            runner,
            dingo_bin=controller.tools.dingo_bin,
            cache_group_name=cache_group_name,
        ),
    ]
    return {
        "status": "failed" if any(check["status"] == "failed" for check in checks) else "passed",
        "checks": checks,
    }


def _check_dingo_binary(cluster, runner, dingo_bin: str) -> dict:
    command = (
        f"test -x {shlex.quote(dingo_bin)}"
        if Path(dingo_bin).is_absolute()
        else f"command -v {shlex.quote(dingo_bin)}"
    )
    failed = []
    for host in _hosts(cluster):
        result = runner.run(
            command,
            host=host,
            timeout_seconds=cluster.ssh.command_timeout_seconds,
        )
        if result.exit_code != 0:
            failed.append(f"{host}:{dingo_bin}")
    if failed:
        return _failed("dingo binary", "; ".join(failed))
    return _passed("dingo binary", f"{len(_hosts(cluster))} host(s)")


def _check_allure_command() -> dict:
    if shutil.which("allure"):
        return _passed("allure command", "allure")
    if shutil.which("npx"):
        return _passed("allure command", "npx --yes allure-commandline")
    return _failed("allure command", "neither allure nor npx is available")


def _check_ssh_connectivity(cluster, runner) -> dict:
    failed = []
    for host in _hosts(cluster):
        result = runner.run(
            "true",
            host=host,
            timeout_seconds=cluster.ssh.connect_timeout_seconds,
        )
        if result.exit_code != 0:
            failed.append(f"{host}: {result.stderr or result.stdout or result.exit_code}")
    if failed:
        return _failed("ssh connectivity", "; ".join(failed))
    return _passed("ssh connectivity", f"{len(_hosts(cluster))} host(s)")


def _check_remote_client_conf(cluster, runner) -> dict:
    failed = []
    for client in cluster.clients:
        result = runner.run(
            f"test -r {shlex.quote(client.client_conf)}",
            host=client.host,
            timeout_seconds=cluster.ssh.command_timeout_seconds,
        )
        if result.exit_code != 0:
            failed.append(f"{client.id}: {client.host}:{client.client_conf}")
    if failed:
        return _failed("remote client conf", "; ".join(failed))
    return _passed("remote client conf", f"{len(cluster.clients)} file(s)")


def _check_remote_cache_conf(cluster, runner) -> dict:
    failed = []
    for cache_node in cluster.cache_nodes:
        result = runner.run(
            f"test -r {shlex.quote(cache_node.cache_conf)}",
            host=cache_node.host,
            timeout_seconds=cluster.ssh.command_timeout_seconds,
        )
        if result.exit_code != 0:
            failed.append(f"{cache_node.id}: {cache_node.host}:{cache_node.cache_conf}")
    if failed:
        return _failed("remote cache conf", "; ".join(failed))
    return _passed("remote cache conf", f"{len(cluster.cache_nodes)} file(s)")


def _check_remote_mount_parent(cluster, runner) -> dict:
    failed = []
    for client in cluster.clients:
        parent = str(Path(client.mount_point).parent)
        result = runner.run(
            f"test -d {shlex.quote(parent)} -a -w {shlex.quote(parent)}",
            host=client.host,
            timeout_seconds=cluster.ssh.command_timeout_seconds,
        )
        if result.exit_code != 0:
            failed.append(f"{client.id}: {client.host}:{parent}")
    if failed:
        return _failed("remote mount parent", "; ".join(failed))
    return _passed("remote mount parent", f"{len(cluster.clients)} parent dir(s)")


def _check_cluster_health(cluster, runner, *, dingo_bin: str, cache_group_name: str) -> dict:
    health = collect_cluster_health(
        cluster,
        runner,
        dingo_bin=dingo_bin,
        cache_group_name=cache_group_name,
    )
    if health.get("status") == "clean":
        return _passed("cluster health", "clean", details=health)
    issues = [str(issue) for issue in health.get("issues", []) if issue]
    return _failed(
        "cluster health",
        "; ".join(issues) if issues else "dirty",
        details=health,
    )


def _hosts(cluster) -> list[str]:
    return sorted(
        {client.host for client in cluster.clients}
        | {cache_node.host for cache_node in cluster.cache_nodes}
    )


def _passed(name: str, message: str, *, details: dict | None = None) -> dict:
    result = {"name": name, "status": "passed", "message": message}
    if details is not None:
        result["details"] = details
    return result


def _failed(name: str, message: str, *, details: dict | None = None) -> dict:
    result = {"name": name, "status": "failed", "message": message}
    if details is not None:
        result["details"] = details
    return result


def _print_report(report: dict) -> None:
    print(f"precheck status: {report['status']}")
    for check in report["checks"]:
        print(f"{check['status']}: {check['name']} - {check['message']}")


if __name__ == "__main__":
    raise SystemExit(main())

from __future__ import annotations

from typing import Any

from framework.remote.command import (
    CommandResult,
    CommandRunner,
    LocalCommandRunner,
    render_command_template,
)


class DingoCommandClient:
    def __init__(
        self,
        runner: CommandRunner | None = None,
        *,
        dingo_bin: str = "dingo",
        timeout_seconds: int = 120,
    ):
        self.runner = runner or LocalCommandRunner()
        self.dingo_bin = dingo_bin
        self.timeout_seconds = timeout_seconds

    def run_template(
        self,
        *,
        host: str,
        template: str,
        timeout_seconds: int | None = None,
        **variables: Any,
    ) -> CommandResult:
        command = render_command_template(
            template,
            self._variables(host=host, **variables),
        )
        return self.runner.run(
            command,
            host=host,
            timeout_seconds=timeout_seconds or self.timeout_seconds,
        )

    def fs_mount(
        self,
        *,
        host: str,
        meta_url: str,
        mount_point: str,
        client_conf: str,
        mount_cmd: str | None = None,
        extra_vars: dict[str, Any] | None = None,
    ) -> CommandResult:
        return self.run_template(
            host=host,
            template=(
                mount_cmd
                or "{dingo_bin} fs mount {meta_url} {mount_point} --conf {client_conf}"
            ),
            meta_url=meta_url,
            mount_point=mount_point,
            client_conf=client_conf,
            **(extra_vars or {}),
        )

    def fs_unmount(
        self,
        *,
        host: str,
        unmount_cmd: str,
        mount_point: str,
        client_conf: str = "",
        meta_url: str = "",
    ) -> CommandResult:
        return self.run_template(
            host=host,
            template=unmount_cmd,
            mount_point=mount_point,
            client_conf=client_conf,
            meta_url=meta_url,
        )

    def fs_stats(
        self, *, host: str, mount_point: str, stats_cmd: str | None = None
    ) -> CommandResult:
        return self.run_template(
            host=host,
            template=(
                stats_cmd
                or "{dingo_bin} fs stats {mount_point} --schema ufbor --count 1"
            ),
            mount_point=mount_point,
        )

    def cache_start(
        self,
        *,
        host: str,
        cache_conf: str,
        cache_id: str = "",
        group_name: str = "",
        listen_ip: str = "",
        listen_port: int | str = "",
        cache_flags: str = "",
        start_cmd: str | None = None,
        mds_addr: str = "",
    ) -> CommandResult:
        return self.run_template(
            host=host,
            template=start_cmd or "{dingo_bin} cache start --conf {cache_conf}",
            cache_conf=cache_conf,
            cache_id=cache_id,
            group_name=group_name,
            listen_ip=listen_ip,
            listen_port=listen_port,
            cache_flags=cache_flags,
            mds_addr=mds_addr,
        )

    def cache_members(
        self,
        *,
        host: str,
        list_members_cmd: str,
        mds_addr: str = "",
        group_name: str = "",
        cache_conf: str = "",
    ) -> CommandResult:
        return self.run_template(
            host=host,
            template=list_members_cmd,
            mds_addr=mds_addr,
            group_name=group_name,
            cache_conf=cache_conf,
        )

    def cache_groups(
        self,
        *,
        host: str,
        list_groups_cmd: str,
        mds_addr: str = "",
        cache_conf: str = "",
    ) -> CommandResult:
        return self.run_template(
            host=host,
            template=list_groups_cmd,
            mds_addr=mds_addr,
            cache_conf=cache_conf,
        )

    def cache_stop(
        self,
        *,
        host: str,
        stop_cmd: str,
        cache_conf: str = "",
        cache_id: str = "",
    ) -> CommandResult:
        return self.run_template(
            host=host,
            template=stop_cmd,
            cache_conf=cache_conf,
            cache_id=cache_id,
        )

    def _variables(self, *, host: str, **variables: Any) -> dict[str, Any]:
        return {"dingo_bin": self.dingo_bin, "host": host, **variables}

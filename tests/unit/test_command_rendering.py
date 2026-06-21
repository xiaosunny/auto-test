import pytest

from framework.config.errors import ConfigError
from framework.remote.command import CommandResult, render_command_template


def test_render_command_template_replaces_explicit_variables():
    command = render_command_template(
        "ssh {host} dingo fs mount {meta_url} {mount_point} --conf {client_conf}",
        {
            "host": "10.0.0.1",
            "meta_url": "mds://10.0.0.10:6700/fs",
            "mount_point": "/mnt/dingo",
            "client_conf": "/etc/dingo/client.conf",
        },
    )

    assert (
        command
        == "ssh 10.0.0.1 dingo fs mount mds://10.0.0.10:6700/fs /mnt/dingo --conf /etc/dingo/client.conf"
    )


def test_render_command_template_formats_bool_values_lowercase():
    command = render_command_template(
        "dingo cache start --enable_cache={enable_cache} --enable_stage={enable_stage}",
        {"enable_cache": True, "enable_stage": False},
    )

    assert command == "dingo cache start --enable_cache=true --enable_stage=false"


def test_render_command_template_rejects_missing_variables():
    with pytest.raises(ConfigError, match="missing command template variable: client_conf"):
        render_command_template(
            "dingo fs mount {meta_url} {mount_point} --conf {client_conf}",
            {"meta_url": "mds://fs", "mount_point": "/mnt/dingo"},
        )


def test_command_result_ok_reflects_exit_code():
    assert CommandResult(command="true", exit_code=0).ok
    assert not CommandResult(command="false", exit_code=1).ok

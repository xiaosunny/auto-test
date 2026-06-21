"""File mutation steps for client cache consistency tests."""

import os
import shlex
import uuid
from typing import Any, Dict, Tuple

import allure


class MutationIoOpsMixin:
    def _mutation_expected_sources(self) -> Dict[str, Dict[str, str]]:
        sources = getattr(self, "file_expected_sources", None)
        if sources is None:
            sources = {}
            self.file_expected_sources = sources
        return sources

    @staticmethod
    def _mutation_tmp_path(prefix: str = "expected") -> str:
        return f"/tmp/dingofs_mutation_{prefix}_{uuid.uuid4().hex}.dat"

    def _cleanup_mutation_expected_source(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        host = str(params.get("host") or "")
        path = str(params.get("path") or "")
        if not host or not path:
            return {"success": True, "message": "No mutation expected source to clean"}

        cmd = f"rm -f {shlex.quote(path)} 2>/dev/null || true"
        rc, stdout, stderr = self.execute_command(host, cmd, timeout=int(params.get("timeout", 30)))
        return {
            "success": rc == 0,
            "message": f"Cleaned mutation expected source: {host}:{path}",
            "command": cmd,
            "output": stdout + stderr,
        }

    def _register_mutation_source_cleanup(self, host: str, path: str) -> None:
        self._register_case_finalizer(
            key=f"mutation-source:{host}:{path}",
            step_name="cleanup_mutation_expected_source",
            desc=f"清理文件变更期望源 {path}",
            callback=self._cleanup_mutation_expected_source,
            params={"host": host, "path": path},
        )

    def _remove_mutation_source(self, host: str, path: str) -> None:
        if path:
            self.execute_command(host, f"rm -f {shlex.quote(path)} 2>/dev/null || true", timeout=30)

    def _replace_expected_source(self, key: str, host: str, path: str, checksum: str) -> None:
        sources = self._mutation_expected_sources()
        old = sources.get(key) or {}
        old_path = old.get("path", "")
        old_host = old.get("host", host)
        sources[key] = {"host": host, "path": path}
        self.file_checksums[key] = checksum
        self._register_mutation_source_cleanup(host, path)
        if old_path and old_path != path:
            self._remove_mutation_source(old_host, old_path)

    def _expected_source_for_key(self, key: str) -> Tuple[bool, str, str]:
        source = self._mutation_expected_sources().get(key) or {}
        path = source.get("path", "")
        host = source.get("host", "")
        if not path or not host:
            return False, "", f"No expected source recorded for checksum key: {key}"
        return True, path, host

    def _create_expected_source(
        self,
        host: str,
        params: Dict[str, Any],
        prefix: str = "expected",
    ) -> Tuple[bool, str, str, str, str]:
        bs = shlex.quote(str(params.get("bs", "1M")))
        count = shlex.quote(str(params.get("count", 1)))
        data_source = shlex.quote(str(params.get("data_source") or "/dev/urandom"))
        path = self._mutation_tmp_path(prefix)
        cmd = f"dd if={data_source} of={shlex.quote(path)} bs={bs} count={count} 2>&1"
        rc, stdout, stderr = self.execute_command(host, cmd, timeout=int(params.get("timeout", 600)))
        if rc != 0:
            self._remove_mutation_source(host, path)
            return False, path, cmd, "", stdout + stderr

        ok, checksum, checksum_cmd, checksum_output = self._calculate_remote_sha256(host, path)
        if not ok:
            self._remove_mutation_source(host, path)
            return False, path, checksum_cmd, "", checksum_output
        return True, path, cmd, checksum, stdout + stderr + checksum_output

    def _mutate_overwrite(self, host: str, file_path: str, key: str, params: Dict[str, Any]) -> Dict[str, Any]:
        ok, source_path, source_cmd, checksum, source_output = self._create_expected_source(host, params)
        if not ok:
            return {
                "success": False,
                "message": f"Failed to prepare overwrite source for {key}",
                "command": source_cmd,
                "output": source_output,
            }

        bs = shlex.quote(str(params.get("bs", "1M")))
        cmd = (
            f"dd if={shlex.quote(source_path)} of={shlex.quote(file_path)} "
            f"bs={bs} conv=fdatasync 2>&1"
        )
        rc, stdout, stderr = self.execute_command(host, cmd, timeout=int(params.get("timeout", 600)))
        if rc != 0:
            self._remove_mutation_source(host, source_path)
            return {
                "success": False,
                "message": f"Failed to overwrite {file_path}: {stderr or stdout}",
                "command": cmd,
                "output": source_output + stdout + stderr,
            }

        self.execute_command(host, "sync", timeout=60)
        self._replace_expected_source(key, host, source_path, checksum)
        return {
            "success": True,
            "message": f"Overwrote {file_path}; checksum key={key}",
            "command": cmd,
            "output": source_output + stdout + stderr + f"\nsha256={checksum}\n",
        }

    def _mutate_append(self, host: str, file_path: str, key: str, params: Dict[str, Any]) -> Dict[str, Any]:
        found, old_source, old_host = self._expected_source_for_key(key)
        if not found:
            return {"success": False, "message": old_host}
        if old_host != host:
            return {"success": False, "message": f"Expected source for {key} is on {old_host}, not {host}"}

        ok, append_source, source_cmd, _, source_output = self._create_expected_source(host, params, prefix="append")
        if not ok:
            return {
                "success": False,
                "message": f"Failed to prepare append source for {key}",
                "command": source_cmd,
                "output": source_output,
            }

        new_source = self._mutation_tmp_path("expected")
        build_cmd = (
            f"cat {shlex.quote(old_source)} {shlex.quote(append_source)} "
            f"> {shlex.quote(new_source)}"
        )
        rc, stdout, stderr = self.execute_command(host, build_cmd, timeout=600)
        if rc != 0:
            self._remove_mutation_source(host, append_source)
            self._remove_mutation_source(host, new_source)
            return {
                "success": False,
                "message": f"Failed to build appended expected source: {stderr or stdout}",
                "command": build_cmd,
                "output": source_output + stdout + stderr,
            }

        ok, checksum, checksum_cmd, checksum_output = self._calculate_remote_sha256(host, new_source)
        if not ok:
            self._remove_mutation_source(host, append_source)
            self._remove_mutation_source(host, new_source)
            return {
                "success": False,
                "message": f"Failed to calculate appended checksum for {key}",
                "command": checksum_cmd,
                "output": source_output + checksum_output,
            }

        append_cmd = f"cat {shlex.quote(append_source)} >> {shlex.quote(file_path)}"
        rc, stdout2, stderr2 = self.execute_command(host, append_cmd, timeout=600)
        self._remove_mutation_source(host, append_source)
        if rc != 0:
            self._remove_mutation_source(host, new_source)
            return {
                "success": False,
                "message": f"Failed to append {file_path}: {stderr2 or stdout2}",
                "command": append_cmd,
                "output": source_output + stdout + stderr + checksum_output + stdout2 + stderr2,
            }

        self.execute_command(host, "sync", timeout=60)
        self._replace_expected_source(key, host, new_source, checksum)
        return {
            "success": True,
            "message": f"Appended {file_path}; checksum key={key}",
            "command": append_cmd,
            "output": source_output + stdout + stderr + checksum_output + stdout2 + stderr2 + f"\nsha256={checksum}\n",
        }

    def _mutate_truncate(self, host: str, file_path: str, key: str, params: Dict[str, Any]) -> Dict[str, Any]:
        size = params.get("size") or params.get("target_size")
        if size is None or size == "":
            return {"success": False, "message": "truncate operation requires size"}

        found, old_source, old_host = self._expected_source_for_key(key)
        if not found:
            return {"success": False, "message": old_host}
        if old_host != host:
            return {"success": False, "message": f"Expected source for {key} is on {old_host}, not {host}"}

        new_source = self._mutation_tmp_path("expected")
        build_cmd = (
            f"cp {shlex.quote(old_source)} {shlex.quote(new_source)} "
            f"&& truncate -s {shlex.quote(str(size))} {shlex.quote(new_source)}"
        )
        rc, stdout, stderr = self.execute_command(host, build_cmd, timeout=600)
        if rc != 0:
            self._remove_mutation_source(host, new_source)
            return {
                "success": False,
                "message": f"Failed to build truncated expected source: {stderr or stdout}",
                "command": build_cmd,
                "output": stdout + stderr,
            }

        ok, checksum, checksum_cmd, checksum_output = self._calculate_remote_sha256(host, new_source)
        if not ok:
            self._remove_mutation_source(host, new_source)
            return {
                "success": False,
                "message": f"Failed to calculate truncated checksum for {key}",
                "command": checksum_cmd,
                "output": checksum_output,
            }

        truncate_cmd = f"truncate -s {shlex.quote(str(size))} {shlex.quote(file_path)}"
        rc, stdout2, stderr2 = self.execute_command(host, truncate_cmd, timeout=600)
        if rc != 0:
            self._remove_mutation_source(host, new_source)
            return {
                "success": False,
                "message": f"Failed to truncate {file_path}: {stderr2 or stdout2}",
                "command": truncate_cmd,
                "output": stdout + stderr + checksum_output + stdout2 + stderr2,
            }

        self.execute_command(host, "sync", timeout=60)
        self._replace_expected_source(key, host, new_source, checksum)
        return {
            "success": True,
            "message": f"Truncated {file_path} to {size}; checksum key={key}",
            "command": truncate_cmd,
            "output": stdout + stderr + checksum_output + stdout2 + stderr2 + f"\nsha256={checksum}\n",
        }

    def _mutate_unlink(self, host: str, file_path: str, key: str, params: Dict[str, Any]) -> Dict[str, Any]:
        cmd = f"rm -f {shlex.quote(file_path)}"
        rc, stdout, stderr = self.execute_command(host, cmd, timeout=int(params.get("timeout", 60)))
        if rc != 0:
            return {
                "success": False,
                "message": f"Failed to unlink {file_path}: {stderr or stdout}",
                "command": cmd,
                "output": stdout + stderr,
            }

        self.execute_command(host, "sync", timeout=60)
        source = self._mutation_expected_sources().pop(key, None) or {}
        self.file_checksums.pop(key, None)
        if source.get("path"):
            self._remove_mutation_source(source.get("host", host), source["path"])
        return {
            "success": True,
            "message": f"Unlinked {file_path}; checksum key removed={key}",
            "command": cmd,
            "output": stdout + stderr,
        }

    def _mutate_rename(self, host: str, file_path: str, key: str, params: Dict[str, Any], client, client_name: str) -> Dict[str, Any]:
        target_filename = params.get("target_filename") or params.get("target")
        if not target_filename:
            return {"success": False, "message": "rename operation requires target_filename"}

        target_path = self._build_client_file_path(client, client_name, target_filename)
        target_key = params.get("target_checksum_key") or target_filename
        found, old_source, old_host = self._expected_source_for_key(key)
        if not found:
            return {"success": False, "message": old_host}
        if old_host != host:
            return {"success": False, "message": f"Expected source for {key} is on {old_host}, not {host}"}

        rc_mkdir, mkdir_stdout, mkdir_stderr = self._ensure_remote_parent_dir(host, target_path)
        if rc_mkdir != 0:
            return {
                "success": False,
                "message": f"Failed to create target directory for {target_path}: {mkdir_stderr}",
                "command": f"mkdir -p {os.path.dirname(target_path)}",
                "output": mkdir_stdout + mkdir_stderr,
            }

        cmd = f"mv {shlex.quote(file_path)} {shlex.quote(target_path)}"
        rc, stdout, stderr = self.execute_command(host, cmd, timeout=int(params.get("timeout", 60)))
        if rc != 0:
            return {
                "success": False,
                "message": f"Failed to rename {file_path} to {target_path}: {stderr or stdout}",
                "command": cmd,
                "output": stdout + stderr,
            }

        self.execute_command(host, "sync", timeout=60)
        old_target = self._mutation_expected_sources().get(target_key) or {}
        if old_target.get("path") and old_target.get("path") != old_source:
            self._remove_mutation_source(old_target.get("host", host), old_target["path"])

        checksum = self.file_checksums.get(key, "")
        self._mutation_expected_sources().pop(key, None)
        self.file_checksums.pop(key, None)
        self._mutation_expected_sources()[target_key] = {"host": host, "path": old_source}
        if checksum:
            self.file_checksums[target_key] = checksum

        return {
            "success": True,
            "message": f"Renamed {file_path} to {target_path}; checksum key {key}->{target_key}",
            "command": cmd,
            "output": stdout + stderr,
        }

    @allure.step("变更客户端挂载文件")
    def _step_mutate_file(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        client_name = params.get("client", "fs1")
        client = self.get_client_by_name(client_name)
        if not client:
            return {"success": False, "message": "Client not found in env config"}

        operation = str(params.get("operation") or params.get("op") or "overwrite").strip().lower()
        filename = params.get("filename")
        if not filename:
            return {"success": False, "message": "filename is required"}

        host = client.host
        file_path = self._build_client_file_path(client, client_name, filename)
        key = self._checksum_key(params)

        if operation != "unlink":
            rc_mkdir, mkdir_stdout, mkdir_stderr = self._ensure_remote_parent_dir(host, file_path)
            if rc_mkdir != 0:
                return {
                    "success": False,
                    "message": f"Failed to create data directory for {file_path}: {mkdir_stderr}",
                    "command": f"mkdir -p {os.path.dirname(file_path)}",
                    "output": mkdir_stdout + mkdir_stderr,
                }

        if operation == "overwrite":
            return self._mutate_overwrite(host, file_path, key, params)
        if operation == "append":
            return self._mutate_append(host, file_path, key, params)
        if operation == "truncate":
            return self._mutate_truncate(host, file_path, key, params)
        if operation == "unlink":
            return self._mutate_unlink(host, file_path, key, params)
        if operation == "rename":
            return self._mutate_rename(host, file_path, key, params, client, client_name)

        return {"success": False, "message": f"unsupported mutate operation: {operation}"}

    @allure.step("验证客户端挂载文件不存在")
    def _step_verify_file_absent(self, params: Dict[str, Any], verify: Dict[str, Any] = None) -> Dict[str, Any]:
        client_name = params.get("client", "fs1")
        client = self.get_client_by_name(client_name)
        if not client:
            return {"success": False, "message": "Client not found in env config"}

        filename = params.get("filename")
        if not filename:
            return {"success": False, "message": "filename is required"}

        file_path = self._build_client_file_path(client, client_name, filename)
        cmd = f"test ! -e {shlex.quote(file_path)}"
        rc, stdout, stderr = self.execute_command(client.host, cmd, timeout=int(params.get("timeout", 30)))
        if rc != 0:
            return {
                "success": False,
                "message": f"File still exists: {file_path}",
                "command": cmd,
                "output": stdout + stderr,
            }
        return {
            "success": True,
            "message": f"File absent: {file_path}",
            "command": cmd,
            "output": stdout + stderr,
        }

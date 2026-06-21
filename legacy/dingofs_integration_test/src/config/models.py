"""Data models for DingoFS configuration"""

from dataclasses import dataclass, field
from typing import Optional, Dict, Any, List


@dataclass
class S3Config:
    """S3 storage backend configuration"""
    s3_ak: str = ""
    s3_sk: str = ""
    s3_endpoint: str = ""
    s3_bucketname: str = ""


@dataclass
class RadosConfig:
    """RADOS storage backend configuration"""
    rados_username: str = ""
    rados_key: str = ""
    rados_mon: str = ""
    rados_poolname: str = ""
    rados_clustername: str = ""


@dataclass
class StorageConfig:
    """Storage backend configuration"""
    storage_type: str = ""  # s3 or rados
    storage_env: str = ""  # key in storage.yaml
    partition_type: str = ""  # hash or mono
    s3: Optional[S3Config] = None
    rados: Optional[RadosConfig] = None


@dataclass
class ClientConfig:
    """Client configuration for DingoFS"""
    host: str = ""
    fs_name: str = ""
    client_count: int = 1
    dingo_tool_path: str = ""
    smooth_upgrade_target_client_binary: str = ""
    mount_path: str = ""
    client_log_path: str = ""
    client_conf: Dict[str, Any] = field(default_factory=dict)
    client_conf_path: str = ""
    # Additional fields for multi-host format
    script_path: str = ""
    client_bin_path: str = ""
    client_cache_dirs: List[str] = field(default_factory=list)


@dataclass
class RemoteCacheConfig:
    """Remote cache group configuration"""
    host: str = ""
    remote_cache_count: int = 1
    dingo_tool_path: str = ""
    remote_cache_conf: Dict[str, Any] = field(default_factory=dict)
    remote_cache_conf_path: str = ""
    # Additional fields for multi-host format
    cache_bin_path: str = ""
    cache_log_path: str = ""
    remote_cache_dirs: List[str] = field(default_factory=list)
    # Member ID for cache group (generated during setup)
    member_id: str = ""


@dataclass
class EnvironmentConfig:
    """Complete environment configuration"""
    name: str = ""
    base: Optional[str] = None
    mds_addr: str = ""
    dingo_tool_path: str = ""
    smooth_upgrade_target_client_binary: str = ""
    ssh_user: str = ""
    run_as_user: str = ""
    storage: Optional[StorageConfig] = None
    clients: List[ClientConfig] = field(default_factory=list)
    remote_caches: List[RemoteCacheConfig] = field(default_factory=list)

    def get_client_by_host(self, host: str) -> Optional[ClientConfig]:
        """Get client configuration by host"""
        for client in self.clients:
            if client.host == host:
                return client
        return None

    def get_remote_cache_by_host(self, host: str) -> Optional[RemoteCacheConfig]:
        """Get remote cache configuration by host"""
        for cache in self.remote_caches:
            if cache.host == host:
                return cache
        return None

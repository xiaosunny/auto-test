"""Shared client executor constants."""

from src.config.logger import get_logger

logger = get_logger("client_test")
CLIENT_DISK_RUNTIME_ROOT = "/tmp/dingofs-client-disk-tests"
DEFAULT_CACHE_USAGE_ZERO_TOLERANCE_BYTES = 1024 * 1024

"""DingoFS Automation Framework - Logging Module"""

import os
import logging
import datetime
from typing import Optional

# Log directory
LOG_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "log")


def setup_logger(
    name: str = "dingofs",
    log_file: Optional[str] = None,
    level: int = logging.INFO
) -> logging.Logger:
    """
    Setup a logger with both file and console handlers.

    Args:
        name: Logger name
        log_file: Log file name (if None, auto-generate with timestamp)
        level: Logging level

    Returns:
        Configured logger
    """
    # Create log directory if not exists
    if not os.path.exists(LOG_DIR):
        os.makedirs(LOG_DIR, exist_ok=True)

    # Generate log file name if not provided
    if log_file is None:
        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        log_file = f"dingofs_{timestamp}.log"

    log_path = os.path.join(LOG_DIR, log_file)

    # Create logger
    logger = logging.getLogger(name)
    logger.setLevel(level)

    # Avoid duplicate handlers
    if logger.handlers:
        return logger

    # Create formatters
    formatter = logging.Formatter(
        '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )

    # File handler
    file_handler = logging.FileHandler(log_path, encoding='utf-8')
    file_handler.setLevel(level)
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    # Console handler
    console_handler = logging.StreamHandler()
    console_handler.setLevel(level)
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    return logger


def get_logger(name: str = "dingofs") -> logging.Logger:
    """
    Get or create a logger.

    Args:
        name: Logger name

    Returns:
        Logger instance
    """
    logger = logging.getLogger(name)
    if not logger.handlers:
        return setup_logger(name)
    return logger


def log_command(logger: logging.Logger, command: str, result: Optional[str] = None):
    """
    Log a command execution with its result.

    Args:
        logger: Logger instance
        command: The command that was executed
        result: The result of the command execution
    """
    logger.info("=" * 60)
    logger.info(f"COMMAND: {command}")
    if result is not None:
        logger.info(f"RESULT: {result}")
    logger.info("=" * 60)


# Default logger instance
default_logger = get_logger()

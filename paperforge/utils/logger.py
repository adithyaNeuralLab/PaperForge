"""Structured logging setup using Rich and standard logging."""

from __future__ import annotations

import logging
from typing import Optional

from rich.logging import RichHandler


_CONFIGURED = False


def setup_logging(level: str = "INFO", log_file: Optional[str] = None) -> logging.Logger:
    """Configure root PaperForge logger with Rich console output and optional file handler."""
    global _CONFIGURED
    logger = logging.getLogger("paperforge")
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logger.setLevel(numeric_level)

    if not _CONFIGURED:
        logger.handlers.clear()
        console_handler = RichHandler(
            rich_tracebacks=True,
            show_time=True,
            show_path=False,
            markup=False,
        )
        console_handler.setLevel(numeric_level)
        console_handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(console_handler)

        if log_file:
            file_handler = logging.FileHandler(log_file, encoding="utf-8")
            file_handler.setLevel(numeric_level)
            file_handler.setFormatter(
                logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
            )
            logger.addHandler(file_handler)

        logger.propagate = False
        _CONFIGURED = True
    else:
        for handler in logger.handlers:
            handler.setLevel(numeric_level)

    return logger


def get_logger(name: str) -> logging.Logger:
    """Return a child logger under the ``paperforge`` namespace."""
    if not _CONFIGURED:
        setup_logging()
    if name.startswith("paperforge"):
        return logging.getLogger(name)
    return logging.getLogger(f"paperforge.{name}")

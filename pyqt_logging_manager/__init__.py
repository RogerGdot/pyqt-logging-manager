"""
pyqt-logging-manager
====================

Wiederverwendbare Logging-Utilities für PyQt6-Anwendungen.
"""

from pyqt_logging_manager.logging_helpers import (
    GuiLogger,
    LogColumn,
    LogHistoryDialog,
    LoggingManager,
    WrappingFormatter,
    add_measurement_log_handler,
    display_log_message,
    get_color_for_level,
    remove_measurement_log_handler,
    rotate_default_log_files,
    setup_exception_hook,
    setup_multi_handler_logger,
)

__all__ = [
    "LoggingManager",
    "LogColumn",
    "GuiLogger",
    "WrappingFormatter",
    "LogHistoryDialog",
    "display_log_message",
    "get_color_for_level",
    "setup_exception_hook",
    "setup_multi_handler_logger",
    "add_measurement_log_handler",
    "remove_measurement_log_handler",
    "rotate_default_log_files",
]

__version__ = "0.1.0"
__author__ = "Gregor Oppitz"

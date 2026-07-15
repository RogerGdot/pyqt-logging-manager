"""
Logging Utilities for PyQt6 Applications
=========================================

This module provides reusable logging utilities for PyQt6 applications,
including multi-handler logger setup, GUI log output, and exception handling.

Classes:
    - GuiLogger:        Qt-based logging handler that emits signals
    - WrappingFormatter: Logging formatter with automatic line wrapping
    - LogHistoryDialog: Dialog for displaying and filtering log records
    - LogColumn:        Enum of available formatter column types
    - LoggingManager:   Central all-in-one logging manager

Functions:
    - setup_multi_handler_logger:   Set up a logger with file, error, and GUI handlers
    - display_log_message:          Display a color-coded log message in QTextEdit
    - setup_exception_hook:         Install a global exception handler
    - get_color_for_level:          Resolve the display color for a log level
    - add_measurement_log_handler:  Add a temporary FileHandler
    - remove_measurement_log_handler: Remove a temporary FileHandler
    - rotate_default_log_files:     Rotate default log files

Author: Gregor Oppitz
Python: 3.13+
"""

import logging
import logging.handlers
import os
import sys
import textwrap
import time
from enum import Enum

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QTextCursor
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QMessageBox,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)


_WINDOWS_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def _safe_filename_component(value: str) -> str:
    """Return a filesystem-safe name without path separators."""
    safe_name = "".join(char if char.isalnum() or char in "_-" else "_" for char in value) or "log"
    return f"_{safe_name}" if safe_name.upper() in _WINDOWS_RESERVED_NAMES else safe_name


def _safe_log_path(log_dir: str, filename: str) -> str:
    """Return a log path and reject symlinks or paths outside log_dir."""
    directory = os.path.realpath(log_dir)
    filepath = os.path.realpath(os.path.join(directory, filename))
    try:
        is_inside = os.path.commonpath((directory, filepath)) == directory
    except ValueError:
        is_inside = False
    if not is_inside:
        raise ValueError("log file path must stay inside log_dir")
    return filepath


class GuiLogger(QObject, logging.Handler):
    """Qt-based logging handler that forwards records as signals.

    Inherits from QObject for signals and logging.Handler for logging integration.
    The signal can be connected to a Qt slot that runs in the GUI thread.
    """

    logger_signal = pyqtSignal(str, int, str)

    def __init__(self) -> None:
        QObject.__init__(self)
        logging.Handler.__init__(self)
        # Avoid reference errors while the application is shutting down.
        self.flushOnClose = False

    def emit(self, record) -> None:
        log_entry = self.format(record)
        self.logger_signal.emit(log_entry, record.levelno, record.levelname)

    def close(self) -> None:
        super().close()


class WrappingFormatter(logging.Formatter):
    """Logging formatter with automatic line wrapping.

    Wraps long lines and aligns continuation lines below the first message
    line so the log entry remains readable. Tracebacks are wrapped as well.
    """

    def __init__(self, fmt, datefmt=None, width=128):
        super().__init__(fmt, datefmt=datefmt)
        self.width = width
        # The base formatter returns header and message without a traceback.
        self._base = logging.Formatter(fmt, datefmt)

    def format(self, record):
        # Complete log string including exception details.
        full = super().format(record)
        # Header and message only, without traceback.
        no_exc = self._base.format(record)
        msg = record.getMessage()
        # Split prefix (timestamp, level, name) from the body (message + traceback).
        idx = no_exc.find(msg)
        prefix = no_exc[:idx]
        body = full[len(prefix):]

        # Wrap each body line individually.
        wrapped = []
        for line in body.splitlines():
            parts = textwrap.wrap(line, width=self.width) or [""]
            for i, part in enumerate(parts):
                if i == 0:
                    wrapped.append(prefix + part)
                else:
                    # Indent continuation lines to align with the message start.
                    wrapped.append(" " * len(prefix) + part)

        return "\n".join(wrapped)


class LogColumn(Enum):
    """Available column types for the LoggingManager formatter.

    Each column maps to a Python logging field. Pass it together with a width
    as a tuple:

        (LogColumn.TIMESTAMP, 32)  ->  timestamp, 32 characters wide
        (LogColumn.MESSAGE,    0)  ->  message without fixed width

    Width 0 means no padding; the field is as wide as needed.
    """
    TIMESTAMP = "%(asctime)s"    # Date and time
    LEVEL     = "%(levelname)s"  # Log-Level (DEBUG, INFO, WARNING ...)
    LOGGER    = "%(name)s"       # Logger name, e.g. "MAIN" or "CALC_ENGINE"
    MESSAGE   = "%(message)s"    # The actual log message
    FILE      = "%(filename)s"   # Source file without path
    LINE      = "%(lineno)d"     # Source line number
    FUNCTION  = "%(funcName)s"   # Function name


class LoggingManager:
    """Central logging manager for PyQt6 applications.

    Wraps the complete logging setup in one class: file handlers, GUI handler,
    and log history dialogs. It is reusable across projects and has no
    project-specific dependencies.

    All file handlers are RotatingFileHandler instances: they rotate
    automatically when the maximum file size is reached and keep a configurable
    number of backup files.

    Usage (minimal GUI-only setup):
        manager = LoggingManager("MyTool")
        manager.connect_widget(self.plainLog)
        logger = manager.get_logger("MAIN")
        logger.info("Started")

    Usage (full setup with files):
        manager = LoggingManager(
            system_name="MyApplication",
            system_version="1.0.0",
            log_dir="logs/",
            error_log=True,
            debug=True,
        )
        manager.connect_widget(self.plainLog)
        manager.connect_extra_slot(self._on_warning)
        logger = manager.get_logger("MAIN")
    """

    # Default format string: timestamp | level | logger name | message
    DEFAULT_FORMATTER_STRING = "%(asctime)-32.24s\t%(levelname)-16s\t%(name)-16s\t%(message)s"
    DEFAULT_FORMATTER_WIDTH = 128

    def __init__(
        self,
        system_name: str,
        system_version: str = "",
        log_dir: str | None = None,
        level: int = logging.INFO,
        delete_old_logs: bool = True,
        error_log: bool = False,
        debug: bool = False,
        max_bytes: int = 20_000_000,
        backup_count: int = 5,
        formatter_string: str | None = None,
        formatter_width: int | None = None,
        columns: list[tuple["LogColumn", int]] | None = None,
        separator: str = "\t",
        max_records: int | None = None,
    ) -> None:
        """Initialize the LoggingManager and set up all file handlers.

        Args:
            system_name:      Application name used for file names and log headers.
            system_version:   Optional version shown in the log header.
            log_dir:          Directory for log files. None means GUI-only logging.
            level:            Minimum root logger level (default: INFO).
            delete_old_logs:  Delete log files at startup (default: True).
            error_log:        Create a separate error FileHandler (default: False).
            debug:            Create a debug RotatingFileHandler (default: False).
            max_bytes:        Maximum file size for all file handlers in bytes (default: 20 MB).
            backup_count:     Maximum number of backup files per handler (default: 5).
            formatter_string: Raw Python logging format string; overrides columns.
            formatter_width:  Line wrap width in characters (default: 128).
            columns:          Structured column definition as a list of (LogColumn, width).
            separator:        Separator between columns (default: tab).
            max_records:      Maximum GUI/history entries; None keeps all entries.
        """
        # --- Store configuration ---
        self.system_name = system_name
        self.system_version = system_version
        self.log_dir = log_dir
        self.level = level
        self.delete_old_logs = delete_old_logs
        self.error_log = error_log
        self.debug = debug
        self.max_bytes = max_bytes        # Max. file size per handler, applies to all.
        self.backup_count = backup_count  # Max. number of backup files per handler.
        if max_records is not None and max_records < 1:
            raise ValueError("max_records must be at least 1 or None")
        self.max_records = max_records

        # --- Internal state ---
        # All log records as (message, level, levelname) tuples for the history dialogs.
        self.log_records: list[tuple[str, int, str]] = []

        self._widget: QTextEdit | None = None               # Reference to the GUI widget
        self._gui_handler: GuiLogger | None = None          # Qt signal handler for GUI output
        self._file_handler: logging.handlers.RotatingFileHandler | None = None        # Main log
        self._error_file_handler: logging.handlers.RotatingFileHandler | None = None  # Error-Log
        self._debug_file_handler: logging.handlers.RotatingFileHandler | None = None  # Debug-Log

        self._history_dialog: LogHistoryDialog | None = None  # Reference to the open history dialog
        self._error_dialog: LogHistoryDialog | None = None    # Reference to the open error dialog

        # --- Create formatter ---
        # Priority: formatter_string > columns > default
        width = formatter_width if formatter_width is not None else self.DEFAULT_FORMATTER_WIDTH
        if formatter_string is not None:
            fmt = formatter_string
        elif columns is not None:
            fmt = self._build_formatter_string(columns, separator)
        else:
            fmt = self.DEFAULT_FORMATTER_STRING
        self._formatter = WrappingFormatter(fmt, width=width)

        # --- Configure root logger ---
        # With an active debug handler, the root logger must be DEBUG so debug
        # messages can reach the handler at all.
        root_level = logging.DEBUG if debug else level
        self._root_logger = logging.getLogger()
        self._root_logger.setLevel(root_level)

        # --- Set up file handlers if log_dir was provided ---
        if log_dir is not None:
            self._setup_file_handlers()

    @staticmethod
    def _build_formatter_string(columns: list[tuple["LogColumn", int]], separator: str) -> str:
        """Build a Python logging format string from columns and widths.

        Args:
            columns:   List of (LogColumn, width). Width 0 means no fixed width.
            separator: Separator between columns, e.g. "\\t" or "  ".
        """
        parts = []
        for col, width in columns:
            placeholder = col.value  # e.g. "%(asctime)s"
            if width > 0:
                # Insert the width before the final format type character:
                # "%(asctime)s" -> "%(asctime)-32s"
                parts.append(f"{placeholder[:-1]}-{width}{placeholder[-1]}")
            else:
                parts.append(placeholder)
        return separator.join(parts)

    def _setup_file_handlers(self) -> None:
        """Set up all configured file handlers."""
        # Create the directory if it does not exist yet.
        os.makedirs(self.log_dir, exist_ok=True)

        safe_name = _safe_filename_component(self.system_name)
        timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
        # Append the version string only when it was provided.
        version_str = f" v{self.system_version}" if self.system_version else ""
        header_prefix = f"{self.system_name}{version_str}"

        # Main log: always active when log_dir is set.
        self._file_handler = self._create_rotating_handler(
            filename=f"{safe_name}.log",
            header=f"{header_prefix} – Application Log – {timestamp}",
            level=logging.INFO,
        )

        # Error log: optional, warnings and above only.
        if self.error_log:
            self._error_file_handler = self._create_rotating_handler(
                filename=f"{safe_name}_Error.log",
                header=f"{header_prefix} – Error Log – {timestamp}",
                level=logging.WARNING,
            )

        # Debug log: optional, all messages from DEBUG upward.
        if self.debug:
            self._debug_file_handler = self._create_rotating_handler(
                filename=f"{safe_name}_Debug.log",
                header=f"{header_prefix} – Debug Log – {timestamp}",
                level=logging.DEBUG,
            )

    def _create_rotating_handler(
        self,
        filename: str,
        header: str,
        level: int,
    ) -> logging.handlers.RotatingFileHandler:
        """Create, configure, and register a RotatingFileHandler.

        Writes a header line first, then lets the handler take over the file in
        append mode.

        Args:
            filename: File name without path.
            header:   First line in the log file.
            level:    Minimum log level for this handler.
        """
        filepath = _safe_log_path(self.log_dir, filename)

        # Delete the old file and all backup files if requested.
        if self.delete_old_logs:
            if os.path.exists(filepath):
                os.remove(filepath)
            for i in range(1, self.backup_count + 1):
                backup = f"{filepath}.{i}"
                if os.path.exists(backup):
                    os.remove(backup)

        # Preserve existing log entries unless deletion was explicitly requested.
        mode = "w" if self.delete_old_logs else "a"
        with open(filepath, mode, encoding="utf-8") as f:
            f.write(f"{header}\n")

        # Create the handler: rotate at max_bytes and keep backup_count old files.
        handler = logging.handlers.RotatingFileHandler(
            filepath,
            mode="a",
            maxBytes=self.max_bytes,
            backupCount=self.backup_count,
            encoding="utf-8",
        )
        handler.setLevel(level)
        handler.setFormatter(self._formatter)
        self._root_logger.addHandler(handler)

        return handler

    def connect_widget(self, widget: QTextEdit) -> None:
        """Connect a QTextEdit as GUI log output.

        Creates the GuiLogger and attaches it to the root logger. In PyQt6
        applications, call this method after loadUi(), because the widget is
        only available then.

        Args:
            widget: QTextEdit widget for log output.
        """
        self._widget = widget
        if self.max_records is not None:
            widget.document().setMaximumBlockCount(self.max_records)
        self._gui_handler = GuiLogger()
        self._gui_handler.setLevel(self.level)
        self._gui_handler.setFormatter(self._formatter)
        # The signal connects GuiLogger (worker thread) to the GUI thread.
        self._gui_handler.logger_signal.connect(self._on_log_message)
        self._root_logger.addHandler(self._gui_handler)

    def _on_log_message(self, message: str, level: int, levelname: str) -> None:
        """Receive log records from GuiLogger and display them in the widget.

        Called as a Qt slot; always runs in the GUI thread.
        """
        if self._widget is None:
            return

        # Display the record in the widget and store it in log_records.
        display_log_message(
            text_widget=self._widget,
            message=message,
            level=level,
            levelname=levelname,
            log_records=self.log_records,
        )
        if self.max_records is not None:
            del self.log_records[:-self.max_records]

        # Update open dialogs live with the new record.
        if self._history_dialog is not None:
            self._history_dialog.add_new_record(message, level, levelname)
        if self._error_dialog is not None and level >= logging.WARNING:
            self._error_dialog.add_new_record(message, level, levelname)

    def get_logger(self, name: str) -> logging.Logger:
        """Return a named logger.

        All loggers are children of the root logger and automatically propagate
        their records to all registered handlers.

        Args:
            name: Logger name shown in the formatter's %(name)s field.
        """
        return logging.getLogger(name)

    def connect_extra_slot(self, slot) -> None:
        """Connect an additional slot to the GuiLogger signal.

        Must be called after connect_widget(). Useful for application-specific
        logic, such as automatically opening an error dialog for warnings.

        Args:
            slot: Callable with signature (message: str, level: int, levelname: str).

        Raises:
            RuntimeError: If called before connect_widget().
        """
        if self._gui_handler is None:
            raise RuntimeError("connect_extra_slot() must be called after connect_widget().")
        self._gui_handler.logger_signal.connect(slot)

    def show_history(self, parent: QWidget | None = None) -> None:
        """Open the log history dialog with all records.

        If the dialog is already open, it is brought to the foreground.

        Args:
            parent: Optional parent widget for dialog positioning.
        """
        if self._history_dialog is None or not self._history_dialog.isVisible():
            self._history_dialog = LogHistoryDialog(self.log_records, mode="all", parent=parent, max_records=self.max_records)
            # Clear the reference when the dialog is closed.
            self._history_dialog.finished.connect(lambda: setattr(self, "_history_dialog", None))
            self._history_dialog.show()
        else:
            # Dialog is already open; bring it to the foreground.
            self._history_dialog.raise_()
            self._history_dialog.activateWindow()

    def show_errors(self, parent: QWidget | None = None) -> None:
        """Open the error log dialog for warnings and errors only.

        If the dialog is already open, it is brought to the foreground.

        Args:
            parent: Optional parent widget for dialog positioning.
        """
        if self._error_dialog is None or not self._error_dialog.isVisible():
            self._error_dialog = LogHistoryDialog(self.log_records, mode="errors", parent=parent, max_records=self.max_records)
            # Clear the reference when the dialog is closed.
            self._error_dialog.finished.connect(lambda: setattr(self, "_error_dialog", None))
            self._error_dialog.show()
        else:
            # Dialog is already open; bring it to the foreground.
            self._error_dialog.raise_()
            self._error_dialog.activateWindow()


class LogHistoryDialog(QDialog):
    """Dialog for displaying and filtering log records.

    Supports two modes:
    - 'all':    Shows all log levels with filter buttons.
    - 'errors': Shows warnings and errors only, with a checkbox to hide warnings.
    """

    def __init__(
        self,
        log_records: list[tuple[str, int, str]],
        mode: str = "all",
        parent: QWidget | None = None,
        max_records: int | None = None,
    ):
        """Initialize the log history dialog.

        Args:
            log_records: List of (message, level, levelname) tuples.
            mode:        Display mode: 'all' or 'errors' (default: 'all').
            parent:      Optional parent widget.
            max_records: Maximum displayed entries; None keeps all entries.
        """
        super().__init__(parent)
        self.log_records = log_records
        self.mode = mode
        self.max_records = max_records
        self.current_filter = logging.WARNING if mode == "errors" else logging.DEBUG
        self.hide_warnings = False

        # Destroy the dialog immediately on close so QTextEdit memory is released.
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

        self.setup_ui()
        self.apply_filter()

    def setup_ui(self) -> None:
        """Create the dialog user interface."""
        self.setWindowTitle("Log History" if self.mode == "all" else "Error Log")
        self.resize(1200, 600)

        layout = QVBoxLayout(self)
        filter_layout = QHBoxLayout()

        if self.mode == "all":
            self.btn_all = QPushButton("All")
            self.btn_warnings_errors = QPushButton("Warnings + Errors")
            self.btn_errors_only = QPushButton("Errors Only")

            for btn in (self.btn_all, self.btn_warnings_errors, self.btn_errors_only):
                btn.setCheckable(True)
                btn.setStyleSheet("""
                    QPushButton {
                        background-color: #3a3f4b; color: white;
                        border: 1px solid #555; padding: 5px 15px; border-radius: 3px;
                    }
                    QPushButton:checked { background-color: #0d7377; border: 1px solid #14a085; font-weight: bold; }
                    QPushButton:hover   { background-color: #4a5568; }
                """)

            self.btn_all.clicked.connect(lambda: self.apply_filter(logging.DEBUG))
            self.btn_warnings_errors.clicked.connect(lambda: self.apply_filter(logging.WARNING))
            self.btn_errors_only.clicked.connect(lambda: self.apply_filter(logging.ERROR))

            filter_layout.addWidget(self.btn_all)
            filter_layout.addWidget(self.btn_warnings_errors)
            filter_layout.addWidget(self.btn_errors_only)
        else:
            self.chk_hide_warnings = QCheckBox("Hide Warnings")
            self.chk_hide_warnings.stateChanged.connect(self.on_hide_warnings_changed)
            filter_layout.addWidget(self.chk_hide_warnings)

        filter_layout.addStretch()
        layout.addLayout(filter_layout)

        # Monospace font for correct column alignment.
        self.log_text_edit = QTextEdit()
        self.log_text_edit.setReadOnly(True)
        if self.max_records is not None:
            self.log_text_edit.document().setMaximumBlockCount(self.max_records)
        self.log_text_edit.setFont(QFont("Consolas", 9))
        layout.addWidget(self.log_text_edit)
        self.setLayout(layout)

    def apply_filter(self, min_level: int | None = None) -> None:
        """Apply the current filter and update the display."""
        if min_level is not None:
            self.current_filter = min_level

        if self.mode == "all":
            self.btn_all.setChecked(self.current_filter == logging.DEBUG)
            self.btn_warnings_errors.setChecked(self.current_filter == logging.WARNING)
            self.btn_errors_only.setChecked(self.current_filter == logging.ERROR)

        effective_level = logging.ERROR if (self.mode == "errors" and self.hide_warnings) else self.current_filter

        self.log_text_edit.clear()
        for msg, level, _name in self.log_records:
            if level >= effective_level:
                self.log_text_edit.setTextColor(QColor(get_color_for_level(level)))
                self.log_text_edit.setFontWeight(QFont.Weight.Bold if level >= logging.WARNING else QFont.Weight.Normal)
                self.log_text_edit.append(msg)

        self.log_text_edit.moveCursor(QTextCursor.MoveOperation.End)

    def on_hide_warnings_changed(self, state: int) -> None:
        """Handle the 'Hide Warnings' checkbox."""
        self.hide_warnings = state == Qt.CheckState.Checked.value
        self.apply_filter()

    def add_new_record(self, message: str, level: int, levelname: str) -> None:  # noqa: ARG002
        """Add one new log record to the dialog live.

        Args:
            message:   Log text.
            level:     Logging level, e.g. logging.WARNING.
            levelname: Level name as string.
        """
        effective_level = logging.ERROR if (self.mode == "errors" and self.hide_warnings) else self.current_filter
        if level < effective_level:
            return

        self.log_text_edit.setTextColor(QColor(get_color_for_level(level)))
        self.log_text_edit.setFontWeight(QFont.Weight.Bold if level >= logging.WARNING else QFont.Weight.Normal)
        self.log_text_edit.append(message)
        self.log_text_edit.moveCursor(QTextCursor.MoveOperation.End)


# ---------------------------------------------------------------------------
# Standalone helper functions
# ---------------------------------------------------------------------------

def get_color_for_level(level: int) -> str:
    """Return the display color for a log level.

    Args:
        level: Logging level (logging.DEBUG, logging.INFO, etc.).

    Returns:
        HTML color string, either a name or hex code.
    """
    if level == logging.DEBUG:
        return "blue"
    elif level == logging.INFO:
        return "white"
    elif level == logging.WARNING:
        return "#E6CF6A"
    elif level == logging.ERROR:
        return "#FF5555"
    elif level == logging.CRITICAL:
        return "purple"
    else:
        return "black"


def display_log_message(
    text_widget: QTextEdit,
    message: str,
    level: int,
    levelname: str,
    log_records: list[tuple[str, int, str]] | None = None,
    color_map: dict[int, str] | None = None,
) -> None:
    """Display a color-coded log message in a QTextEdit widget.

    Args:
        text_widget: QTextEdit widget for output.
        message:     Log message text.
        level:       Logging level (logging.DEBUG, logging.INFO, etc.).
        levelname:   Level name as string, e.g. "INFO".
        log_records: Optional list for storing records for history.
        color_map:   Optional custom color map {level: color}.
    """
    if log_records is not None:
        log_records.append((message, level, levelname))

    color = color_map.get(level) if color_map and level in color_map else get_color_for_level(level)

    text_widget.setTextColor(QColor(color))
    text_widget.setFontWeight(QFont.Weight.Bold if level >= logging.WARNING else QFont.Weight.Normal)
    text_widget.append(message)
    text_widget.moveCursor(QTextCursor.MoveOperation.End)


def setup_exception_hook(
    logger: logging.Logger,
    show_dialog: bool = True,
    parent: QWidget | None = None,
) -> None:
    """Install a global exception handler for uncaught exceptions.

    Replaces sys.excepthook so that:
    1. Exceptions are logged with full traceback.
    2. An error dialog is optionally displayed.
    3. KeyboardInterrupt continues to behave normally.

    Args:
        logger:      Logger instance for exception output.
        show_dialog: If True, a QMessageBox dialog is displayed (default: True).
        parent:      Optional parent widget for the dialog.
    """
    def exception_handler(exc_type, exc_value, exc_traceback):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_traceback)
            return
        logger.critical("Uncaught exception", exc_info=(exc_type, exc_value, exc_traceback))
        if show_dialog:
            msg = QMessageBox()
            msg.setIcon(QMessageBox.Icon.Critical)
            msg.setWindowTitle("Critical Error")
            msg.setText(f"An uncaught exception occurred:\n\n{exc_type.__name__}: {exc_value}\n\nPlease check the log file for details.")
            msg.setStandardButtons(QMessageBox.StandardButton.Ok)
            msg.exec()

    sys.excepthook = exception_handler


def setup_multi_handler_logger(
    system_name: str,
    log_dir: str,
    gui_handler: GuiLogger,
    logger_level: int = logging.INFO,
    delete_old_logs: bool = True,
    formatter_string: str = "%(asctime)-32.24s\t%(levelname)-16s\t%(name)-16s\t%(message)s",
) -> tuple[logging.Logger, logging.FileHandler, logging.FileHandler]:
    """Set up a logger with file, error, and GUI handlers.

    Note: LoggingManager is recommended for new projects.

    Args:
        system_name:      System name; unsafe file-name characters become underscores.
        log_dir:          Directory for log files.
        gui_handler:      GuiLogger instance connected to GUI output.
        logger_level:     Minimum root logger level (default: INFO).
        delete_old_logs:  Delete old log files (default: True).
        formatter_string: Format string for log messages.

    Returns:
        Tuple of (root_logger, file_handler, error_file_handler).
    """
    safe_name = _safe_filename_component(system_name)
    logfile = _safe_log_path(log_dir, f"{safe_name}.log")
    error_logfile = _safe_log_path(log_dir, f"{safe_name}_Error.log")

    if delete_old_logs:
        for f in (logfile, error_logfile):
            if os.path.exists(f):
                os.remove(f)

    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(logfile, "w", encoding="utf-8") as f:
        f.write(f"{system_name} Application Log - {timestamp}\n")
    with open(error_logfile, "w", encoding="utf-8") as f:
        f.write(f"{system_name} Error Log - {timestamp}\n")

    root_logger = logging.getLogger()
    root_logger.setLevel(logger_level)
    formatter = WrappingFormatter(formatter_string)

    file_handler = logging.FileHandler(logfile, encoding="utf-8")
    file_handler.setLevel(logging.INFO)
    file_handler.setFormatter(formatter)
    root_logger.addHandler(file_handler)

    error_file_handler = logging.FileHandler(error_logfile, encoding="utf-8")
    error_file_handler.setLevel(logging.WARNING)
    error_file_handler.setFormatter(formatter)
    root_logger.addHandler(error_file_handler)

    gui_handler.setLevel(logging.INFO)
    gui_handler.setFormatter(formatter)
    root_logger.addHandler(gui_handler)

    return root_logger, file_handler, error_file_handler


def add_measurement_log_handler(
    log_dir: str,
    measurement_name: str,
    formatter_string: str = "%(asctime)-32.24s\t%(levelname)-16s\t%(name)-16s\t%(message)s",
) -> logging.FileHandler:
    """Add a temporary FileHandler for a measurement to the root logger.

    Args:
        log_dir:          Target directory for the log file.
        measurement_name: Measurement name used in the file name.
        formatter_string: Format string for log messages.

    Returns:
        The created FileHandler for a later call to remove_measurement_log_handler.
    """
    safe_name = _safe_filename_component(measurement_name)
    logfile = _safe_log_path(log_dir, f"MeasLog_{safe_name}.log")

    with open(logfile, "w", encoding="utf-8") as f:
        f.write(f"Measurement Log - {measurement_name} - {time.strftime('%Y-%m-%d %H:%M:%S')}\n")

    handler = logging.FileHandler(logfile, mode="a", encoding="utf-8")
    handler.setLevel(logging.INFO)
    handler.setFormatter(WrappingFormatter(formatter_string))
    logging.getLogger().addHandler(handler)
    return handler


def remove_measurement_log_handler(handler: logging.FileHandler) -> None:
    """Remove the measurement FileHandler from the root logger and close the file.

    Args:
        handler: Handler returned by add_measurement_log_handler.
    """
    root_logger = logging.getLogger()
    if handler in root_logger.handlers:
        root_logger.removeHandler(handler)
    handler.close()


def rotate_default_log_files(system_name: str, log_dir: str, max_backups: int = 5) -> None:
    """Rotate the default log files.

    The current log file is renamed to _backup_1.log. Older backups are shifted
    upward (_backup_1 -> _backup_2, etc.). If there are more than max_backups
    copies, the oldest one is deleted.

    Args:
        system_name:  System name; unsafe file-name characters become underscores.
        log_dir:      Directory containing the log files.
        max_backups:  Maximum number of backup copies (default: 5).
    """
    safe_name = _safe_filename_component(system_name)
    root_logger = logging.getLogger()

    for suffix, label in [("", "Application Log"), ("_Error", "Error Log")]:
        log_path = _safe_log_path(log_dir, f"{safe_name}{suffix}.log")

        target_handler = None
        for h in root_logger.handlers:
            if isinstance(h, logging.FileHandler):
                if os.path.abspath(h.baseFilename) == os.path.abspath(log_path):
                    target_handler = h
                    break

        if target_handler:
            target_handler.acquire()
            try:
                if target_handler.stream:
                    target_handler.stream.close()
                    target_handler.stream = None
            finally:
                target_handler.release()

        if os.path.exists(log_path):
            for i in range(max_backups, 0, -1):
                src = os.path.join(log_dir, f"{safe_name}{suffix}_backup_{i}.log")
                if i == max_backups:
                    if os.path.exists(src):
                        os.remove(src)
                else:
                    dst = os.path.join(log_dir, f"{safe_name}{suffix}_backup_{i + 1}.log")
                    if os.path.exists(src):
                        os.rename(src, dst)
            os.rename(log_path, os.path.join(log_dir, f"{safe_name}{suffix}_backup_1.log"))

        timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(log_path, "w", encoding="utf-8") as f:
            f.write(f"{system_name} {label} - {timestamp}\n")

        if target_handler:
            target_handler.acquire()
            try:
                target_handler.stream = open(log_path, "a", encoding="utf-8")  # noqa: SIM115
            finally:
                target_handler.release()

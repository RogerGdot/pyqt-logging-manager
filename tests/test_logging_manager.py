import logging

import pytest
from PyQt6.QtWidgets import QApplication, QTextEdit

from pyqt_logging_manager import LoggingManager


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_max_records_limits_history_and_connected_widget(app):
    manager = LoggingManager("Test", max_records=2)
    widget = QTextEdit()
    manager.connect_widget(widget)

    manager._on_log_message("one", logging.INFO, "INFO")
    manager._on_log_message("two", logging.INFO, "INFO")
    manager._on_log_message("three", logging.INFO, "INFO")

    assert [record[0] for record in manager.log_records] == ["two", "three"]
    assert widget.document().maximumBlockCount() == 2
    assert widget.toPlainText().splitlines() == ["two", "three"]

    manager.show_history()
    assert manager._history_dialog.log_text_edit.document().maximumBlockCount() == 2


def test_existing_log_is_preserved_when_deletion_is_disabled(tmp_path):
    log_file = tmp_path / "Test.log"
    log_file.write_text("existing entry\n", encoding="utf-8")

    manager = LoggingManager("Test", log_dir=str(tmp_path), delete_old_logs=False)

    try:
        content = log_file.read_text(encoding="utf-8")
        assert content.startswith("existing entry\n")
        assert "Test – Application Log –" in content
    finally:
        manager._root_logger.removeHandler(manager._file_handler)
        manager._file_handler.close()


def test_system_name_cannot_escape_log_directory(tmp_path):
    log_dir = tmp_path / "logs"
    outside_file = tmp_path / "outside.log"

    manager = LoggingManager("../outside", log_dir=str(log_dir))

    try:
        assert not outside_file.exists()
        assert [path.name for path in log_dir.iterdir()] == ["___outside.log"]
    finally:
        manager._root_logger.removeHandler(manager._file_handler)
        manager._file_handler.close()


def test_log_file_symlink_cannot_escape_log_directory(tmp_path):
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    outside_file = tmp_path / "outside.log"
    outside_file.write_text("keep\n", encoding="utf-8")
    (log_dir / "___outside.log").symlink_to(outside_file)

    with pytest.raises(ValueError, match="inside log_dir"):
        LoggingManager("../outside", log_dir=str(log_dir))

    assert outside_file.read_text(encoding="utf-8") == "keep\n"


@pytest.mark.parametrize("reserved_name", ["CON", "NUL", "PRN", "AUX", "COM1", "LPT9"])
def test_windows_reserved_names_are_prefixed(tmp_path, reserved_name):
    manager = LoggingManager(reserved_name, log_dir=str(tmp_path))

    try:
        assert (tmp_path / f"_{reserved_name}.log").exists()
    finally:
        manager._root_logger.removeHandler(manager._file_handler)
        manager._file_handler.close()

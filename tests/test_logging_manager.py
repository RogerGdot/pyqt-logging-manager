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

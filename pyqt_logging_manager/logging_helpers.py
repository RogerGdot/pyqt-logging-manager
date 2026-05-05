"""
Logging Utilities for PyQt6 Applications
=========================================

Dieses Modul stellt wiederverwendbare Logging-Hilfsmittel für PyQt6-Anwendungen bereit,
einschließlich Multi-Handler-Logger-Setup, GUI-Log-Anzeige und Exception-Handling.

Klassen:
    - GuiLogger:        Qt-basierter Logging-Handler, der Signale aussendet
    - WrappingFormatter: Logging-Formatter mit automatischem Zeilenumbruch
    - LogHistoryDialog: Dialog zum Anzeigen und Filtern von Log-Einträgen
    - LogColumn:        Enum der verfügbaren Spaltentypen für den Formatter
    - LoggingManager:   Zentraler All-in-One Logging-Manager

Funktionen:
    - setup_multi_handler_logger:   Logger mit File-, Error- und GUI-Handler einrichten
    - display_log_message:          Log-Nachricht farbkodiert in QTextEdit anzeigen
    - setup_exception_hook:         Globalen Exception-Handler installieren
    - get_color_for_level:          Farbe für einen Log-Level ermitteln
    - add_measurement_log_handler:  Temporären FileHandler hinzufügen
    - remove_measurement_log_handler: Temporären FileHandler entfernen
    - rotate_default_log_files:     Log-Dateien rotieren

Autor: Gregor Oppitz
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


class GuiLogger(QObject, logging.Handler):
    """Qt-basierter Logging-Handler, der Einträge als Signal weiterleitet.

    Erbt von QObject (für Signale) und logging.Handler (für Logging-Integration).
    Das Signal kann mit einem Qt-Slot verbunden werden, der im GUI-Thread läuft.
    """

    logger_signal = pyqtSignal(str, int, str)

    def __init__(self) -> None:
        QObject.__init__(self)
        logging.Handler.__init__(self)
        # Verhindert Referenzfehler beim Schließen der Anwendung
        self.flushOnClose = False

    def emit(self, record) -> None:
        log_entry = self.format(record)
        self.logger_signal.emit(log_entry, record.levelno, record.levelname)

    def close(self) -> None:
        super().close()


class WrappingFormatter(logging.Formatter):
    """Logging-Formatter mit automatischem Zeilenumbruch.

    Bricht lange Zeilen um und richtet Folgezeilen bündig unter der ersten
    Nachrichtenzeile aus, damit der Log-Eintrag lesbar bleibt.
    Tracebacks werden ebenfalls korrekt umgebrochen.
    """

    def __init__(self, fmt, datefmt=None, width=128):
        super().__init__(fmt, datefmt=datefmt)
        self.width = width
        # Basis-Formatter liefert Header+Message ohne Traceback
        self._base = logging.Formatter(fmt, datefmt)

    def format(self, record):
        # Vollständiger Log-String inklusive Exception
        full = super().format(record)
        # Nur Header+Message, ohne Traceback
        no_exc = self._base.format(record)
        msg = record.getMessage()
        # Prefix (Zeitstempel, Level, Name) vom Body (Nachricht + Traceback) trennen
        idx = no_exc.find(msg)
        prefix = no_exc[:idx]
        body = full[len(prefix):]

        # Jede Zeile im Body einzeln umbrechen
        wrapped = []
        for line in body.splitlines():
            parts = textwrap.wrap(line, width=self.width) or [""]
            for i, part in enumerate(parts):
                if i == 0:
                    wrapped.append(prefix + part)
                else:
                    # Folgezeilen einrücken, bündig mit Nachrichtenbeginn
                    wrapped.append(" " * len(prefix) + part)

        return "\n".join(wrapped)


class LogColumn(Enum):
    """Verfügbare Spaltentypen für den LoggingManager-Formatter.

    Jede Spalte entspricht einem Python-Logging-Feld.
    Wird zusammen mit einer Breite als Tupel übergeben:

        (LogColumn.TIMESTAMP, 32)  →  Zeitstempel, 32 Zeichen breit
        (LogColumn.MESSAGE,    0)  →  Nachricht ohne feste Breite

    Breite 0 bedeutet: kein Padding, Feld so breit wie nötig.
    """
    TIMESTAMP = "%(asctime)s"    # Datum und Uhrzeit
    LEVEL     = "%(levelname)s"  # Log-Level (DEBUG, INFO, WARNING ...)
    LOGGER    = "%(name)s"       # Name des Loggers (z.B. "MAIN", "CALC_ENGINE")
    MESSAGE   = "%(message)s"    # Die eigentliche Log-Nachricht
    FILE      = "%(filename)s"   # Quelldatei (ohne Pfad)
    LINE      = "%(lineno)d"     # Zeilennummer in der Quelldatei
    FUNCTION  = "%(funcName)s"   # Funktionsname


class LoggingManager:
    """Zentraler Logging-Manager für PyQt6-Anwendungen.

    Kapselt den gesamten Logging-Setup in einer Klasse:
    File-Handler, GUI-Handler, Log-History-Dialoge.
    Projektübergreifend wiederverwendbar — keine projektspezifischen Abhängigkeiten.

    Alle File-Handler sind RotatingFileHandler: sie rotieren automatisch
    wenn die maximale Dateigröße erreicht wird und behalten eine konfigurierbare
    Anzahl an Backup-Dateien.

    Nutzung (minimale Variante, nur GUI):
        manager = LoggingManager("MeinTool")
        manager.connect_widget(self.plainLog)
        logger = manager.get_logger("MAIN")
        logger.info("Gestartet")

    Nutzung (vollständig mit Files):
        manager = LoggingManager(
            system_name="MeinProgramm",
            system_version="1.0.0",
            log_dir="logs/",
            error_log=True,
            debug=True,
        )
        manager.connect_widget(self.plainLog)
        manager.connect_extra_slot(self._on_warning)
        logger = manager.get_logger("MAIN")
    """

    # Standard-Formatstring: Zeitstempel | Level | Logger-Name | Nachricht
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
    ) -> None:
        """Initialisiert den LoggingManager und richtet alle File-Handler ein.

        Args:
            system_name:      Anwendungsname (wird für Dateinamen und Log-Header genutzt)
            system_version:   Versionsnummer (optional, erscheint im Log-Header)
            log_dir:          Verzeichnis für Log-Dateien. None = keine Files, nur GUI
            level:            Mindest-Log-Level des Root-Loggers (default: INFO)
            delete_old_logs:  Log-Dateien beim Start löschen (default: True)
            error_log:        Separaten Error-FileHandler anlegen (default: False)
            debug:            Debug-RotatingFileHandler anlegen (default: False)
            max_bytes:        Max. Dateigröße für alle File-Handler in Bytes (default: 20 MB)
            backup_count:     Max. Anzahl Backup-Dateien pro Handler (default: 5)
            formatter_string: Raw Python-Logging-Formatstring (überschreibt columns)
            formatter_width:  Zeilenbreite für Umbruch in Zeichen (default: 128)
            columns:          Strukturierte Spaltendefinition als Liste von (LogColumn, Breite)
            separator:        Trennzeichen zwischen Spalten (default: Tab)
        """
        # --- Konfiguration speichern ---
        self.system_name = system_name
        self.system_version = system_version
        self.log_dir = log_dir
        self.level = level
        self.delete_old_logs = delete_old_logs
        self.error_log = error_log
        self.debug = debug
        self.max_bytes = max_bytes        # max. Dateigröße pro Handler (gilt für alle)
        self.backup_count = backup_count  # max. Anzahl Backup-Dateien pro Handler

        # --- Interne Zustände ---
        # Alle Log-Einträge als Tupel (message, level, levelname) für die History-Dialoge
        self.log_records: list[tuple[str, int, str]] = []

        self._widget: QTextEdit | None = None               # Referenz auf das GUI-Widget
        self._gui_handler: GuiLogger | None = None          # Qt-Signal-Handler für GUI-Ausgabe
        self._file_handler: logging.handlers.RotatingFileHandler | None = None        # Haupt-Log
        self._error_file_handler: logging.handlers.RotatingFileHandler | None = None  # Error-Log
        self._debug_file_handler: logging.handlers.RotatingFileHandler | None = None  # Debug-Log

        self._history_dialog: LogHistoryDialog | None = None  # Referenz auf offenen History-Dialog
        self._error_dialog: LogHistoryDialog | None = None    # Referenz auf offenen Error-Dialog

        # --- Formatter erstellen ---
        # Priorität: formatter_string > columns > Standard
        width = formatter_width if formatter_width is not None else self.DEFAULT_FORMATTER_WIDTH
        if formatter_string is not None:
            fmt = formatter_string
        elif columns is not None:
            fmt = self._build_formatter_string(columns, separator)
        else:
            fmt = self.DEFAULT_FORMATTER_STRING
        self._formatter = WrappingFormatter(fmt, width=width)

        # --- Root-Logger konfigurieren ---
        # Bei aktivem Debug-Handler muss der Root-Logger auf DEBUG stehen,
        # damit Debug-Nachrichten überhaupt bis zum Handler durchkommen
        root_level = logging.DEBUG if debug else level
        self._root_logger = logging.getLogger()
        self._root_logger.setLevel(root_level)

        # --- File-Handler einrichten, falls log_dir angegeben ---
        if log_dir is not None:
            self._setup_file_handlers()

    @staticmethod
    def _build_formatter_string(columns: list[tuple["LogColumn", int]], separator: str) -> str:
        """Baut einen Python-Logging-Formatstring aus Spalten und Breiten zusammen.

        Args:
            columns:   Liste aus (LogColumn, Breite). Breite 0 = keine feste Breite.
            separator: Trennzeichen zwischen den Spalten (z.B. "\\t" oder "  ").
        """
        parts = []
        for col, width in columns:
            placeholder = col.value  # z.B. "%(asctime)s"
            if width > 0:
                # Breite vor dem letzten Zeichen (Formattyp) einfügen:
                # "%(asctime)s" → "%(asctime)-32s"
                parts.append(f"{placeholder[:-1]}-{width}{placeholder[-1]}")
            else:
                parts.append(placeholder)
        return separator.join(parts)

    def _setup_file_handlers(self) -> None:
        """Richtet alle konfigurierten File-Handler ein."""
        # Verzeichnis anlegen falls noch nicht vorhanden
        os.makedirs(self.log_dir, exist_ok=True)

        safe_name = self.system_name.replace(" ", "_")
        timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
        # Versions-String nur anhängen wenn angegeben
        version_str = f" v{self.system_version}" if self.system_version else ""
        header_prefix = f"{self.system_name}{version_str}"

        # Haupt-Log — immer aktiv wenn log_dir gesetzt
        self._file_handler = self._create_rotating_handler(
            filename=f"{safe_name}.log",
            header=f"{header_prefix} – Application Log – {timestamp}",
            level=logging.INFO,
        )

        # Error-Log — optional, nur Warnings und darüber
        if self.error_log:
            self._error_file_handler = self._create_rotating_handler(
                filename=f"{safe_name}_Error.log",
                header=f"{header_prefix} – Error Log – {timestamp}",
                level=logging.WARNING,
            )

        # Debug-Log — optional, alle Nachrichten ab DEBUG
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
        """Erstellt, konfiguriert und registriert einen RotatingFileHandler.

        Schreibt zuerst eine Header-Zeile in die Datei, dann übernimmt
        der Handler die Datei im Append-Modus.

        Args:
            filename: Dateiname ohne Pfad
            header:   Erste Zeile in der Log-Datei
            level:    Mindest-Log-Level für diesen Handler
        """
        filepath = os.path.join(self.log_dir, filename)

        # Alte Datei und alle Backup-Dateien löschen falls gewünscht
        if self.delete_old_logs:
            if os.path.exists(filepath):
                os.remove(filepath)
            for i in range(1, self.backup_count + 1):
                backup = f"{filepath}.{i}"
                if os.path.exists(backup):
                    os.remove(backup)

        # Header-Zeile schreiben bevor der Handler die Datei übernimmt
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(f"{header}\n")

        # Handler erstellen: rotiert bei max_bytes, behält backup_count alte Dateien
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
        """Verbindet einen QTextEdit als GUI-Log-Anzeige.

        Erstellt den GuiLogger und hängt ihn an den Root-Logger.
        In PyQt6-Anwendungen wird diese Methode nach loadUi() aufgerufen,
        weil das Widget erst dann verfügbar ist.

        Args:
            widget: QTextEdit-Widget für die Log-Ausgabe
        """
        self._widget = widget
        self._gui_handler = GuiLogger()
        self._gui_handler.setLevel(self.level)
        self._gui_handler.setFormatter(self._formatter)
        # Signal verbindet GuiLogger (Worker-Thread) mit GUI-Thread
        self._gui_handler.logger_signal.connect(self._on_log_message)
        self._root_logger.addHandler(self._gui_handler)

    def _on_log_message(self, message: str, level: int, levelname: str) -> None:
        """Empfängt Log-Einträge vom GuiLogger und zeigt sie im Widget an.

        Wird als Qt-Slot aufgerufen — läuft immer im GUI-Thread.
        """
        if self._widget is None:
            return

        # Eintrag im Widget anzeigen und in log_records speichern
        display_log_message(
            text_widget=self._widget,
            message=message,
            level=level,
            levelname=levelname,
            log_records=self.log_records,
        )

        # Offene Dialoge live mit dem neuen Eintrag aktualisieren
        if self._history_dialog is not None:
            self._history_dialog.add_new_record(message, level, levelname)
        if self._error_dialog is not None and level >= logging.WARNING:
            self._error_dialog.add_new_record(message, level, levelname)

    def get_logger(self, name: str) -> logging.Logger:
        """Gibt einen benannten Logger zurück.

        Alle Logger sind Kinder des Root-Loggers und propagieren
        ihre Einträge automatisch an alle registrierten Handler.

        Args:
            name: Logger-Name (erscheint im %(name)s Feld des Formatters)
        """
        return logging.getLogger(name)

    def connect_extra_slot(self, slot) -> None:
        """Verbindet einen zusätzlichen Slot mit dem GuiLogger-Signal.

        Muss nach connect_widget() aufgerufen werden. Nützlich für
        anwendungsspezifische Logik, z.B. automatisches Öffnen eines
        Error-Dialogs bei Warnings.

        Args:
            slot: Callable mit Signatur (message: str, level: int, levelname: str)

        Raises:
            RuntimeError: Wenn vor connect_widget() aufgerufen
        """
        if self._gui_handler is None:
            raise RuntimeError("connect_extra_slot() muss nach connect_widget() aufgerufen werden.")
        self._gui_handler.logger_signal.connect(slot)

    def show_history(self, parent: QWidget | None = None) -> None:
        """Öffnet den Log-History-Dialog mit allen Einträgen.

        Wenn der Dialog bereits offen ist, wird er in den Vordergrund gebracht.

        Args:
            parent: Optionales Eltern-Widget für die Dialog-Positionierung
        """
        if self._history_dialog is None or not self._history_dialog.isVisible():
            self._history_dialog = LogHistoryDialog(self.log_records, mode="all", parent=parent)
            # Referenz aufräumen wenn Dialog geschlossen wird
            self._history_dialog.finished.connect(lambda: setattr(self, "_history_dialog", None))
            self._history_dialog.show()
        else:
            # Dialog ist schon offen — in den Vordergrund bringen
            self._history_dialog.raise_()
            self._history_dialog.activateWindow()

    def show_errors(self, parent: QWidget | None = None) -> None:
        """Öffnet den Error-Log-Dialog (nur Warnings und Errors).

        Wenn der Dialog bereits offen ist, wird er in den Vordergrund gebracht.

        Args:
            parent: Optionales Eltern-Widget für die Dialog-Positionierung
        """
        if self._error_dialog is None or not self._error_dialog.isVisible():
            self._error_dialog = LogHistoryDialog(self.log_records, mode="errors", parent=parent)
            # Referenz aufräumen wenn Dialog geschlossen wird
            self._error_dialog.finished.connect(lambda: setattr(self, "_error_dialog", None))
            self._error_dialog.show()
        else:
            # Dialog ist schon offen — in den Vordergrund bringen
            self._error_dialog.raise_()
            self._error_dialog.activateWindow()


class LogHistoryDialog(QDialog):
    """Dialog zum Anzeigen und Filtern von Log-Einträgen.

    Unterstützt zwei Modi:
    - 'all':    Zeigt alle Log-Level mit Filter-Buttons
    - 'errors': Zeigt nur Warnings+Errors, mit Checkbox zum Ausblenden von Warnings
    """

    def __init__(self, log_records: list[tuple[str, int, str]], mode: str = "all", parent: QWidget | None = None):
        """Initialisiert den Log-History-Dialog.

        Args:
            log_records: Liste von Tupeln (message, level, levelname)
            mode:        Anzeigemodus — 'all' oder 'errors' (default: 'all')
            parent:      Optionales Eltern-Widget
        """
        super().__init__(parent)
        self.log_records = log_records
        self.mode = mode
        self.current_filter = logging.WARNING if mode == "errors" else logging.DEBUG
        self.hide_warnings = False

        # Dialog beim Schließen sofort zerstören, damit der QTextEdit-Speicher freigegeben wird
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

        self.setup_ui()
        self.apply_filter()

    def setup_ui(self) -> None:
        """Erstellt die Benutzeroberfläche des Dialogs."""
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

        # Monospace-Schrift für korrekte Spaltenausrichtung
        self.log_text_edit = QTextEdit()
        self.log_text_edit.setReadOnly(True)
        self.log_text_edit.setFont(QFont("Consolas", 9))
        layout.addWidget(self.log_text_edit)
        self.setLayout(layout)

    def apply_filter(self, min_level: int | None = None) -> None:
        """Wendet den aktuellen Filter an und aktualisiert die Anzeige."""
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
        """Handler für die 'Hide Warnings' Checkbox."""
        self.hide_warnings = state == Qt.CheckState.Checked.value
        self.apply_filter()

    def add_new_record(self, message: str, level: int, levelname: str) -> None:  # noqa: ARG002
        """Fügt einen einzelnen neuen Log-Eintrag live zum Dialog hinzu.

        Args:
            message:   Der Log-Text
            level:     Logging-Level (z.B. logging.WARNING)
            levelname: Name des Levels als String
        """
        effective_level = logging.ERROR if (self.mode == "errors" and self.hide_warnings) else self.current_filter
        if level < effective_level:
            return

        self.log_text_edit.setTextColor(QColor(get_color_for_level(level)))
        self.log_text_edit.setFontWeight(QFont.Weight.Bold if level >= logging.WARNING else QFont.Weight.Normal)
        self.log_text_edit.append(message)
        self.log_text_edit.moveCursor(QTextCursor.MoveOperation.End)


# ---------------------------------------------------------------------------
# Standalone-Hilfsfunktionen
# ---------------------------------------------------------------------------

def get_color_for_level(level: int) -> str:
    """Gibt die Anzeigefarbe für einen Log-Level zurück.

    Args:
        level: Logging-Level (logging.DEBUG, logging.INFO, etc.)

    Returns:
        HTML-Farbstring (Name oder Hex-Code)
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
    """Zeigt eine Log-Nachricht farbkodiert in einem QTextEdit-Widget an.

    Args:
        text_widget: QTextEdit-Widget für die Ausgabe
        message:     Log-Nachrichtentext
        level:       Logging-Level (logging.DEBUG, logging.INFO, etc.)
        levelname:   Level-Name als String (z.B. "INFO")
        log_records: Optionale Liste zum Speichern der Einträge für die History
        color_map:   Optionale benutzerdefinierte Farb-Map {level: farbe}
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
    """Installiert einen globalen Exception-Handler für nicht abgefangene Ausnahmen.

    Ersetzt sys.excepthook so, dass:
    1. Ausnahmen mit vollem Traceback geloggt werden
    2. Optional ein Fehlerdialog angezeigt wird
    3. KeyboardInterrupt normal weiterläuft

    Args:
        logger:      Logger-Instanz für die Exception-Ausgabe
        show_dialog: Bei True wird ein QMessageBox-Dialog angezeigt (default: True)
        parent:      Optionales Eltern-Widget für den Dialog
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
    """Richtet einen Logger mit File-, Error- und GUI-Handler ein.

    Hinweis: Für neue Projekte wird LoggingManager empfohlen.

    Args:
        system_name:      Systemname (für Dateinamen, Leerzeichen → Unterstriche)
        log_dir:          Verzeichnis für Log-Dateien
        gui_handler:      GuiLogger-Instanz, verbunden mit GUI-Anzeige
        logger_level:     Mindest-Level des Root-Loggers (default: INFO)
        delete_old_logs:  Alte Log-Dateien löschen (default: True)
        formatter_string: Format-String für Log-Nachrichten

    Returns:
        Tupel aus (root_logger, file_handler, error_file_handler)
    """
    safe_name = system_name.replace(" ", "_")
    logfile = os.path.join(log_dir, f"{safe_name}.log")
    error_logfile = os.path.join(log_dir, f"{safe_name}_Error.log")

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
    """Fügt dem Root-Logger einen temporären FileHandler für eine Messung hinzu.

    Args:
        log_dir:          Zielverzeichnis für die Log-Datei
        measurement_name: Messungsname (wird im Dateinamen verwendet)
        formatter_string: Format-String für Log-Nachrichten

    Returns:
        Der erstellte FileHandler (Referenz für späteren Aufruf von remove_measurement_log_handler)
    """
    safe_name = measurement_name.replace(" ", "_")
    logfile = os.path.join(log_dir, f"MeasLog_{safe_name}.log")

    with open(logfile, "w", encoding="utf-8") as f:
        f.write(f"Measurement Log - {measurement_name} - {time.strftime('%Y-%m-%d %H:%M:%S')}\n")

    handler = logging.FileHandler(logfile, mode="a", encoding="utf-8")
    handler.setLevel(logging.INFO)
    handler.setFormatter(WrappingFormatter(formatter_string))
    logging.getLogger().addHandler(handler)
    return handler


def remove_measurement_log_handler(handler: logging.FileHandler) -> None:
    """Entfernt den Mess-FileHandler vom Root-Logger und schließt die Datei.

    Args:
        handler: Der von add_measurement_log_handler zurückgegebene Handler
    """
    root_logger = logging.getLogger()
    if handler in root_logger.handlers:
        root_logger.removeHandler(handler)
    handler.close()


def rotate_default_log_files(system_name: str, log_dir: str, max_backups: int = 5) -> None:
    """Rotiert die Standard-Log-Dateien.

    Die aktuelle Log-Datei wird zu _backup_1.log umbenannt. Ältere Backups werden
    hochgezählt (_backup_1 → _backup_2 usw.). Bei mehr als max_backups Kopien wird
    die älteste gelöscht.

    Args:
        system_name:  Systemname (für Dateinamen, Leerzeichen → Unterstriche)
        log_dir:      Verzeichnis mit den Log-Dateien
        max_backups:  Maximale Anzahl Backup-Kopien (default: 5)
    """
    safe_name = system_name.replace(" ", "_")
    root_logger = logging.getLogger()

    for suffix, label in [("", "Application Log"), ("_Error", "Error Log")]:
        log_path = os.path.join(log_dir, f"{safe_name}{suffix}.log")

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

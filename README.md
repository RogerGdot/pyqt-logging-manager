# pyqt-logging-manager

Wiederverwendbare Logging-Utilities für PyQt6-Anwendungen, entwickelt am DLR.

Das Paket kapselt den gesamten Logging-Setup — File-Handler, GUI-Handler, History-Dialoge — in einer einzigen Klasse (`LoggingManager`) und ist ohne Anpassungen in beliebigen PyQt6-Projekten einsetzbar.

---

## Inhalt

- [Features](#features)
- [Voraussetzungen](#voraussetzungen)
- [Installation](#installation)
- [Schnellstart](#schnellstart)
- [LoggingManager — vollständige API](#loggingmanager--vollständige-api)
- [LogColumn — Spalten strukturiert definieren](#logcolumn--spalten-strukturiert-definieren)
- [Weitere Klassen und Funktionen](#weitere-klassen-und-funktionen)
- [Beispiele](#beispiele)

---

## Features

- **`LoggingManager`** — einmalig initialisieren, alles läuft automatisch
- **RotatingFileHandler** für alle File-Handler (max. Dateigröße + Backup-Anzahl konfigurierbar)
- **Optionale Handler**: Haupt-Log, Error-Log, Debug-Log — nur aktivieren was gebraucht wird
- **GUI-Integration** über `QTextEdit` mit Level-basierter Farbkodierung
- **Log-History-Dialoge** mit Filter-Buttons (All / Warnings+Errors / Errors Only)
- **Strukturierte Formatter-Konfiguration** über `LogColumn`-Enum statt Raw-Format-Strings
- **Thread-sicher**: `GuiLogger` leitet Einträge aus Worker-Threads via Qt-Signal in den GUI-Thread weiter
- **Kein projektspezifischer Code** — keine externen Abhängigkeiten außer PyQt6

---

## Voraussetzungen

- Python >= 3.13
- PyQt6

---

## Installation

### Empfohlen: Editable Install aus lokalem Verzeichnis

Damit sind Änderungen am Paket sofort in allen Projekten sichtbar, ohne neu installieren zu müssen.

```bash
# Paket aus GitLab klonen
git clone git@gitlab.dlr.de:fm/fks/thermoelektrik/python-lib/pyqt-logging-manager.git

# Im Zielprojekt installieren (virtuelle Umgebung vorher aktivieren)
pip install -e /pfad/zum/pyqt-logging-manager
```

### Direkt aus GitLab installieren

```bash
pip install git+ssh://git@gitlab.dlr.de/fm/fks/thermoelektrik/python-lib/pyqt-logging-manager.git
```

### Für eine bestimmte Version/Tag

```bash
pip install git+ssh://git@gitlab.dlr.de/fm/fks/thermoelektrik/python-lib/pyqt-logging-manager.git@v0.1.0
```

---

## Schnellstart

### Minimale Nutzung (nur GUI, keine Files)

```python
from pyqt_logging_manager import LoggingManager

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        uic.loadUi("meine_app.ui", self)

        self.log_manager = LoggingManager(system_name="MeinTool")
        self.log_manager.connect_widget(self.plainLog)  # QTextEdit aus dem UI

        logger = self.log_manager.get_logger("MAIN")
        logger.info("Anwendung gestartet")
```

### Standardkonfiguration mit Files

```python
from pyqt_logging_manager import LoggingManager

self.log_manager = LoggingManager(
    system_name="MeinProgramm",
    system_version="1.2.0",
    log_dir="logs/",
)
self.log_manager.connect_widget(self.plainLog)
```

Erzeugt: `logs/MeinProgramm.log`

### Vollständige Konfiguration

```python
from pyqt_logging_manager import LoggingManager, LogColumn
import logging

self.log_manager = LoggingManager(
    system_name="MeinProgramm",
    system_version="1.2.0",
    log_dir="logs/",
    level=logging.INFO,
    delete_old_logs=True,
    error_log=True,          # → logs/MeinProgramm_Error.log
    debug=True,              # → logs/MeinProgramm_Debug.log
    max_bytes=20_000_000,    # 20 MB pro Datei
    backup_count=5,          # max. 5 Backup-Dateien
    columns=[
        (LogColumn.TIMESTAMP, 32),
        (LogColumn.LEVEL,     10),
        (LogColumn.LOGGER,    16),
        (LogColumn.MESSAGE,    0),
    ],
    separator="\t",
)
self.log_manager.connect_widget(self.plainLog)

# Eigene Logik bei Warnings ausführen (z.B. Dialog öffnen)
self.log_manager.connect_extra_slot(self._on_warning)

logger = self.log_manager.get_logger("MAIN")
logger.info("Bereit")
```

---

## LoggingManager — vollständige API

### Konstruktor

```python
LoggingManager(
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
    columns: list[tuple[LogColumn, int]] | None = None,
    separator: str = "\t",
)
```

| Parameter | Typ | Standard | Beschreibung |
|---|---|---|---|
| `system_name` | `str` | — | Anwendungsname, wird für Dateinamen und Log-Header verwendet |
| `system_version` | `str` | `""` | Versionsnummer, erscheint im Log-Header (optional) |
| `log_dir` | `str \| None` | `None` | Verzeichnis für Log-Dateien. `None` = keine Files, nur GUI |
| `level` | `int` | `logging.INFO` | Mindest-Log-Level des Root-Loggers |
| `delete_old_logs` | `bool` | `True` | Log-Dateien und Backups beim Start löschen |
| `error_log` | `bool` | `False` | Separaten Error-FileHandler anlegen (WARNING+) |
| `debug` | `bool` | `False` | Debug-RotatingFileHandler anlegen (DEBUG+) |
| `max_bytes` | `int` | `20_000_000` | Max. Dateigröße in Bytes — gilt für alle File-Handler |
| `backup_count` | `int` | `5` | Max. Anzahl Backup-Dateien pro Handler |
| `formatter_string` | `str \| None` | `None` | Raw Python-Logging-Formatstring. Überschreibt `columns`. |
| `formatter_width` | `int \| None` | `128` | Zeilenbreite für automatischen Umbruch |
| `columns` | `list \| None` | `None` | Strukturierte Spaltendefinition (siehe LogColumn) |
| `separator` | `str` | `"\t"` | Trennzeichen zwischen Spalten |

**Priorität Formatter:** `formatter_string` > `columns` > Standard-Format

### Methoden

#### `connect_widget(widget: QTextEdit) → None`

Verbindet ein `QTextEdit` als GUI-Log-Anzeige. In PyQt6-Projekten nach `loadUi()` aufrufen.

```python
self.log_manager.connect_widget(self.plainLog)
```

#### `get_logger(name: str) → logging.Logger`

Gibt einen benannten Logger zurück. Alle Logger propagieren automatisch an alle registrierten Handler.

```python
logger = self.log_manager.get_logger("CALC_ENGINE")
logger.warning("Temperatur außerhalb des Bereichs")
```

#### `connect_extra_slot(slot) → None`

Verbindet einen zusätzlichen Slot mit dem GuiLogger-Signal. Muss nach `connect_widget()` aufgerufen werden.

Der Slot muss die Signatur `(message: str, level: int, levelname: str)` haben.

```python
def _on_warning(self, _msg: str, level: int, _name: str) -> None:
    if level >= logging.WARNING:
        self.log_manager.show_errors(parent=self)

self.log_manager.connect_extra_slot(self._on_warning)
```

#### `show_history(parent: QWidget | None = None) → None`

Öffnet den Log-History-Dialog mit allen Einträgen und Filter-Buttons. Wenn er bereits offen ist, wird er in den Vordergrund gebracht.

```python
self.log_manager.show_history(parent=self)
```

#### `show_errors(parent: QWidget | None = None) → None`

Öffnet den Error-Log-Dialog (nur Warnings und Errors). Wenn er bereits offen ist, wird er in den Vordergrund gebracht.

```python
self.log_manager.show_errors(parent=self)
```

### Attribute

| Attribut | Typ | Beschreibung |
|---|---|---|
| `log_records` | `list[tuple[str, int, str]]` | Alle Log-Einträge als `(message, level, levelname)` |

---

## LogColumn — Spalten strukturiert definieren

Statt eines Raw-Format-Strings kann der Formatter über `LogColumn`-Enum und Spaltenbreiten definiert werden.

```python
from pyqt_logging_manager import LogColumn

columns=[
    (LogColumn.TIMESTAMP, 32),   # Zeitstempel, 32 Zeichen
    (LogColumn.LEVEL,     10),   # Log-Level, 10 Zeichen
    (LogColumn.LOGGER,    16),   # Logger-Name, 16 Zeichen
    (LogColumn.MESSAGE,    0),   # Nachricht, keine feste Breite
]
```

**Breite `0`** bedeutet: kein Padding, Feld so breit wie nötig.

### Verfügbare Spaltentypen

| `LogColumn.X` | Inhalt | Beispielwert |
|---|---|---|
| `TIMESTAMP` | Datum und Uhrzeit | `2026-05-05 14:32:01` |
| `LEVEL` | Log-Level | `INFO`, `WARNING`, `ERROR` |
| `LOGGER` | Logger-Name | `MAIN`, `CALC_ENGINE` |
| `MESSAGE` | Die Nachricht | `Berechnung abgeschlossen` |
| `FILE` | Quelldatei (ohne Pfad) | `calc_engine.py` |
| `LINE` | Zeilennummer | `217` |
| `FUNCTION` | Funktionsname | `run_segment` |

---

## Weitere Klassen und Funktionen

### `GuiLogger`

Qt-basierter `logging.Handler`, der Einträge als `pyqtSignal(str, int, str)` weiterleitet. Wird intern von `LoggingManager` genutzt, kann aber auch direkt verwendet werden.

### `WrappingFormatter`

`logging.Formatter` mit automatischem Zeilenumbruch. Folgezeilen werden bündig unter der ersten Nachrichtenzeile eingerückt.

```python
formatter = WrappingFormatter(
    fmt="%(asctime)s\t%(levelname)s\t%(message)s",
    width=100,
)
```

### `LogHistoryDialog`

`QDialog` zum Anzeigen und Filtern von Log-Einträgen. Zwei Modi:
- `mode="all"` — Alle Einträge mit Filter-Buttons (All / Warnings+Errors / Errors Only)
- `mode="errors"` — Nur Warnings und Errors, mit Checkbox zum Ausblenden von Warnings

```python
dialog = LogHistoryDialog(self.log_manager.log_records, mode="all", parent=self)
dialog.show()
```

### `setup_exception_hook`

Installiert einen globalen Handler für nicht abgefangene Exceptions.

```python
from pyqt_logging_manager import setup_exception_hook

setup_exception_hook(
    logger=self.log_manager.get_logger("MAIN"),
    show_dialog=True,
    parent=self,
)
```

### `add_measurement_log_handler` / `remove_measurement_log_handler`

Fügt einen temporären FileHandler für die Dauer einer Messung hinzu und entfernt ihn danach.

```python
from pyqt_logging_manager import add_measurement_log_handler, remove_measurement_log_handler

# Messung starten
handler = add_measurement_log_handler(
    log_dir="messungen/2026-05-05/",
    measurement_name="Versuch_01",
)

# ... Messung läuft ...

# Messung beenden
remove_measurement_log_handler(handler)
```

---

## Beispiele

### Kleines Tool ohne Files

```python
from pyqt_logging_manager import LoggingManager

self.log_manager = LoggingManager("MeinTool")
self.log_manager.connect_widget(self.logWidget)
self.log_manager.get_logger("MAIN").info("Gestartet")
```

### Anwendung mit allen Handlern

```python
import logging
from pyqt_logging_manager import LoggingManager, LogColumn, setup_exception_hook

self.log_manager = LoggingManager(
    system_name="MeinSystem",
    system_version="2.0.0",
    log_dir="logs/",
    error_log=True,
    debug=True,
    columns=[
        (LogColumn.TIMESTAMP, 24),
        (LogColumn.LEVEL,      8),
        (LogColumn.LOGGER,    20),
        (LogColumn.MESSAGE,    0),
    ],
)
self.log_manager.connect_widget(self.plainLog)
self.log_manager.connect_extra_slot(self._auto_open_errors)

setup_exception_hook(
    logger=self.log_manager.get_logger("MAIN"),
    show_dialog=True,
    parent=self,
)
```

### Logger in anderen Modulen

```python
# In calc_engine.py — kein Import von LoggingManager nötig
import logging

class CalcEngine:
    def __init__(self):
        self.logger = logging.getLogger("CALC_ENGINE")

    def run(self):
        self.logger.info("Berechnung startet")
        # ...
        self.logger.debug("Segment 5 abgeschlossen")
```

Alle Einträge propagieren automatisch zum Root-Logger und damit zu allen Handlern des `LoggingManager`.

---

## Lizenz

Intern — DLR, Institut für Technische Thermodynamik.

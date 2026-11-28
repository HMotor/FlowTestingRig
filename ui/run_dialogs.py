"""Dialogs for the test run: New Run, Results and Past runs."""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from run_logic.results import (
    COLUMNS,
    STARTED_FORMAT,
    RunResult,
    header_cells,
    list_run_files,
    load_csv,
    table_cells,
    to_tsv,
)
from run_logic.sequence import (
    AMBIENT_PRESSURE_MAX_MBAR,
    AMBIENT_PRESSURE_MIN_MBAR,
    validate_ambient_pressure,
)


class NewRunDialog(QDialog):
    """Ask for the Blade ID and atmospheric pressure p_a (both required)."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("New run")
        self.setMinimumWidth(460)
        self.blade_id = ""
        self.ambient_pressure_mbar = 0.0

        layout = QVBoxLayout(self)
        form = QFormLayout()
        self._blade_id = QLineEdit()
        self._blade_id.setPlaceholderText("Required")
        self._ambient = QLineEdit()
        self._ambient.setPlaceholderText(
            f"{AMBIENT_PRESSURE_MIN_MBAR:g} to {AMBIENT_PRESSURE_MAX_MBAR:g}"
        )
        form.addRow("Blade ID", self._blade_id)
        form.addRow("Atmospheric pressure p_a [mbar]", self._ambient)
        layout.addLayout(form)

        self._error = QLabel("")
        self._error.setObjectName("dialogError")
        self._error.setWordWrap(True)
        layout.addWidget(self._error)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        start = QPushButton("Start run")
        start.setObjectName("primaryButton")
        start.setDefault(True)
        cancel.clicked.connect(self.reject)
        start.clicked.connect(self._accept_if_valid)
        buttons.addWidget(cancel)
        buttons.addWidget(start)
        layout.addLayout(buttons)

    def _accept_if_valid(self) -> None:
        blade_id = self._blade_id.text().strip()
        if not blade_id:
            self._error.setText("Enter a Blade ID.")
            self._blade_id.setFocus()
            return
        try:
            ambient = float(self._ambient.text().strip())
            validate_ambient_pressure(ambient)
        except ValueError as error:
            message = str(error)
            if "could not convert" in message or not message:
                message = "Enter the atmospheric pressure as a number in mbar."
            self._error.setText(message)
            self._ambient.setFocus()
            return
        self.blade_id = blade_id
        self.ambient_pressure_mbar = ambient
        self.accept()


class ResultsDialog(QDialog):
    """Results table with a Copy to clipboard (tab-separated) button."""

    def __init__(self, result: RunResult, saved_path: Path | None, parent=None) -> None:
        super().__init__(parent)
        self._result = result
        self.setWindowTitle(f"Run results - {result.blade_id}")
        self.resize(1100, 560)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        info_lines = []
        for name, value in header_cells(result):
            info_lines.append(f"{name}: {value}")
        info = QLabel("     ".join(info_lines))
        info.setObjectName("sectionTitle")
        info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(info)

        cells = table_cells(result)
        table = QTableWidget(len(cells), len(COLUMNS))
        table.setObjectName("resultsTable")
        # Same names as the copied/saved columns, split over two lines to fit.
        header_labels = []
        for name in COLUMNS:
            header_labels.append(name.replace(" Sensor Voltage", "\nSensor Voltage"))
        table.setHorizontalHeaderLabels(header_labels)
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self._table = table
        # Ctrl+C copies the selected cells, tab-separated like the button.
        copy_selection = QShortcut(QKeySequence.StandardKey.Copy, table)
        copy_selection.activated.connect(self._copy_selection)
        # Short columns fit their contents; the long-named ones share the rest.
        header = table.horizontalHeader()
        for column, name in enumerate(COLUMNS):
            if "Voltage" in name or "Mass flow" in name:
                header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
            else:
                header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setFixedHeight(64)
        for row, row_cells in enumerate(cells):
            for column, text in enumerate(row_cells):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                table.setItem(row, column, item)
        layout.addWidget(table, 1)

        if saved_path is not None:
            saved = QLabel(f"Saved to {saved_path}")
        else:
            saved = QLabel("Not saved yet (no step logged).")
        saved.setObjectName("settingsStatus")
        saved.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(saved)

        buttons = QHBoxLayout()
        self._copy_status = QLabel("")
        self._copy_status.setObjectName("settingsStatus")
        copy = QPushButton("Copy to clipboard")
        copy.setObjectName("primaryButton")
        copy.clicked.connect(self._copy)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        buttons.addWidget(self._copy_status, 1)
        buttons.addWidget(copy)
        buttons.addWidget(close)
        layout.addLayout(buttons)

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(to_tsv(self._result))
        self._copy_status.setText("Copied - paste into Excel.")

    def _copy_selection(self) -> None:
        """Copy the selected cells as a tab-separated block."""
        selected = self._table.selectedIndexes()
        if not selected:
            return
        rows = sorted({index.row() for index in selected})
        columns = sorted({index.column() for index in selected})
        chosen = {(index.row(), index.column()) for index in selected}
        lines = []
        for row in rows:
            cells = []
            for column in columns:
                item = self._table.item(row, column)
                if (row, column) in chosen and item is not None:
                    cells.append(item.text())
                else:
                    cells.append("")
            lines.append("\t".join(cells))
        QGuiApplication.clipboard().setText("\r\n".join(lines) + "\r\n")
        self._copy_status.setText("Copied selected cells.")


class PastRunsDialog(QDialog):
    """List the run CSVs in the results folder and reopen one."""

    def __init__(self, folder: Path, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Past runs")
        self.resize(720, 520)
        self._folder = folder

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f"Folder: {folder}"))
        self._list = QListWidget()
        self._list.itemDoubleClicked.connect(self._open_item)
        layout.addWidget(self._list, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        open_button = QPushButton("Open")
        open_button.setObjectName("primaryButton")
        open_button.clicked.connect(self._open_selected)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        buttons.addWidget(open_button)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        self._fill_list()

    def _fill_list(self) -> None:
        files = list_run_files(self._folder)
        if not files:
            item = QListWidgetItem("No saved runs in this folder yet.")
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self._list.addItem(item)
            return
        for path in files:
            try:
                result = load_csv(path)
            except (OSError, ValueError):
                continue  # not a run file
            logged = 0
            for row in result.rows:
                if row.mass_flow_slpm is not None or row.temperature_1_c is not None:
                    logged += 1
            text = (
                f"{result.blade_id}     {result.started_at.strftime(STARTED_FORMAT)}"
                f"     p_a {result.ambient_pressure_mbar:g} mbar"
                f"     {logged}/{len(result.rows)} steps logged"
            )
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            self._list.addItem(item)
        self._list.setCurrentRow(0)

    def _open_selected(self) -> None:
        item = self._list.currentItem()
        if item is not None:
            self._open_item(item)

    def _open_item(self, item: QListWidgetItem) -> None:
        path_text = item.data(Qt.ItemDataRole.UserRole)
        if not path_text:
            return
        path = Path(path_text)
        try:
            result = load_csv(path)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Could not open run", str(error))
            return
        ResultsDialog(result, path, self).exec()

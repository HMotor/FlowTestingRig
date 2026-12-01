"""Editable acquisition, pressure-calibration and mass-flow calibration settings."""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyqtgraph as pg
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from calibration.curve import (
    CalibrationPoint,
    export_points_csv,
    fit_linear,
    fit_two_part,
    import_points_csv,
    points_from_settings,
)
from config.settings import default_results_folder, save_settings
from run_logic.parameters import (
    DEFAULT_PARAMETERS,
    DEFAULT_TOLERANCE_BY_PR,
    PARAMETER_FIELDS,
    TOLERANCE_LIMITS_PERCENT,
    RunParameters,
    parameters_from_settings,
)
from ui.styles import style_plot

TASK_FIELDS = (
    ("differential_pressure", "Differential pressure"),
    ("absolute_pressure", "Absolute pressure"),
    ("thermocouple_1", "Thermocouple 1"),
    ("thermocouple_2", "Thermocouple 2"),
    ("mass_flow_meter", "Mass flow meter"),
)


@dataclass(frozen=True)
class CalibrationLabels:
    """Names and units shown by a CalibrationEditor (value = m * signal + c)."""

    value_name: str
    value_unit: str
    value_symbol: str
    signal_name: str
    signal_unit: str
    signal_symbol: str
    csv_header: tuple[str, str]


DIFFERENTIAL_LABELS = CalibrationLabels(
    value_name="Gauge pressure",
    value_unit="mbar",
    value_symbol="p",
    signal_name="Voltage",
    signal_unit="V",
    signal_symbol="V",
    csv_header=("pressure_mbar", "voltage_v"),
)
ABSOLUTE_LABELS = CalibrationLabels(
    value_name="Absolute pressure",
    value_unit="mbar",
    value_symbol="p",
    signal_name="Voltage",
    signal_unit="V",
    signal_symbol="V",
    csv_header=("pressure_mbar", "voltage_v"),
)
MASS_FLOW_LABELS = CalibrationLabels(
    value_name="Screen flow",
    value_unit="SLPM",
    value_symbol="Q_screen",
    signal_name="Signal flow",
    signal_unit="SLPM",
    signal_symbol="Q_signal",
    csv_header=("screen_slpm", "signal_slpm"),
)


class CalibrationEditor(QWidget):
    """Table, fit summary, and plot for one linear calibration.

    `configuration` is the calibration's dictionary inside the settings, so
    every change made here is written straight into the application settings.

    With two_part=True (mass flow) the curve is fit_two_part: the best-fit line
    ignores the first point, and a segment joins the first point to that line.
    """

    def __init__(
        self,
        title: str,
        configuration: dict[str, Any],
        labels: CalibrationLabels,
        two_part: bool = False,
    ) -> None:
        super().__init__()
        self._configuration = configuration
        self._labels = labels
        self._two_part = two_part

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 14, 8, 8)
        layout.setSpacing(12)
        heading = QLabel(title)
        heading.setObjectName("sectionTitle")
        layout.addWidget(heading)

        serial_form = QFormLayout()
        self._sensor_label = QLineEdit(str(configuration.get("sensor_label", "")))
        self._sensor_label.setPlaceholderText("Serial number or sensor label")
        serial_form.addRow("Sensor serial / label", self._sensor_label)
        layout.addLayout(serial_form)

        self._table = QTableWidget(0, 2)
        self._table.setObjectName("calibrationTable")
        self._table.setHorizontalHeaderLabels(
            (
                f"{labels.value_name} [{labels.value_unit}]",
                f"{labels.signal_name} [{labels.signal_unit}]",
            )
        )
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self._table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self._table.setMinimumWidth(360)
        self._table.setMinimumHeight(260)
        self._table.verticalHeader().setDefaultSectionSize(34)

        self._plot = pg.PlotWidget()
        self._plot.setMinimumHeight(260)
        self._plot.setLabel("bottom", labels.signal_name, units=labels.signal_unit)
        self._plot.setLabel("left", labels.value_name, units=labels.value_unit)
        # Keep the plain units (no automatic "k" prefix, e.g. "kSLPM" at 1000).
        self._plot.getAxis("bottom").enableAutoSIPrefix(False)
        self._plot.getAxis("left").enableAutoSIPrefix(False)
        self._plot.showGrid(x=True, y=True, alpha=0.25)
        self._points_plot = self._plot.plot(
            [], [], pen=None, symbol="o", symbolSize=9, symbolBrush="#1769aa"
        )
        self._fit_plot = self._plot.plot([], [], pen=pg.mkPen("#e57c32", width=2))

        columns = QHBoxLayout()
        columns.addWidget(self._table, 1)
        columns.addWidget(self._plot, 1)
        layout.addLayout(columns)

        actions = QHBoxLayout()
        add_button = QPushButton("Add row")
        remove_button = QPushButton("Remove selected")
        import_button = QPushButton("Import CSV")
        export_button = QPushButton("Export CSV")
        add_button.clicked.connect(self._add_row)
        remove_button.clicked.connect(self._remove_rows)
        import_button.clicked.connect(self._import_csv)
        export_button.clicked.connect(self._export_csv)
        for button in (add_button, remove_button, import_button, export_button):
            actions.addWidget(button)
        actions.addStretch(1)
        layout.addLayout(actions)

        self._fit_summary = QLabel()
        self._fit_summary.setObjectName("fitSummary")
        self._fit_summary.setWordWrap(True)
        layout.addWidget(self._fit_summary)

        self._fill_table(points_from_settings(configuration))
        self.refresh_fit()

        self._table.itemChanged.connect(self.refresh_fit)
        self._sensor_label.textChanged.connect(self._update_label)

    def _fill_table(self, points: list[CalibrationPoint]) -> None:
        self._table.blockSignals(True)
        self._table.setRowCount(len(points))
        for row, point in enumerate(points):
            self._table.setItem(row, 0, QTableWidgetItem(f"{point.value:g}"))
            self._table.setItem(row, 1, QTableWidgetItem(f"{point.signal:g}"))
        self._table.blockSignals(False)

    def read_table_points(self) -> list[CalibrationPoint]:
        """Return the table's rows, raising ValueError for blank or bad cells."""
        points: list[CalibrationPoint] = []
        for row in range(self._table.rowCount()):
            value_item = self._table.item(row, 0)
            signal_item = self._table.item(row, 1)
            if value_item is None or signal_item is None:
                raise ValueError(f"Enter both values for calibration row {row + 1}.")
            try:
                value = float(value_item.text())
                signal = float(signal_item.text())
            except ValueError as error:
                raise ValueError(
                    f"Calibration row {row + 1} must contain numeric values."
                ) from error
            points.append(CalibrationPoint(value, signal))
        return points

    def refresh_fit(self) -> bool:
        """Re-fit the table, store the result in the settings, update the plot.

        Returns False (and clears the stored fit) if the table cannot be fitted.
        """
        two_part_curve = None
        try:
            points = self.read_table_points()
            if self._two_part:
                two_part_curve = fit_two_part(points)
                fit = two_part_curve.fit
            else:
                fit = fit_linear(points)
        except ValueError as error:
            self._fit_summary.setText(f"Fit unavailable: {error}")
            self._configuration["slope"] = None
            self._configuration["intercept"] = None
            self._configuration["r_squared"] = None
            self._points_plot.setData([], [])
            self._fit_plot.setData([], [])
            return False

        stored_points = []
        for point in points:
            stored_points.append([point.value, point.signal])
        self._configuration["points"] = stored_points
        self._configuration["slope"] = fit.slope
        self._configuration["intercept"] = fit.intercept
        self._configuration["r_squared"] = fit.r_squared

        labels = self._labels
        if labels.value_unit == labels.signal_unit:
            slope_unit = ""
        else:
            slope_unit = f" {labels.value_unit}/{labels.signal_unit}"
        self._fit_summary.setText(
            f"{labels.value_symbol} = m * {labels.signal_symbol} + c"
            f"     m = {fit.slope:.6f}{slope_unit}"
            f"     c = {fit.intercept:.6f} {labels.value_unit}"
            f"     R-squared = {fit.r_squared:.8f}"
        )
        signals = [point.signal for point in points]
        values = [point.value for point in points]
        self._points_plot.setData(signals, values)
        highest = max(signals)
        highest_value = fit.slope * highest + fit.intercept
        if two_part_curve is not None:
            # First point -> join on the best-fit line -> end of the best-fit line.
            self._fit_plot.setData(
                [two_part_curve.start_signal, two_part_curve.join_signal, highest],
                [two_part_curve.start_value, two_part_curve.join_value, highest_value],
            )
        else:
            lowest = min(signals)
            self._fit_plot.setData(
                [lowest, highest],
                [fit.slope * lowest + fit.intercept, highest_value],
            )
        return True

    def _update_label(self, label: str) -> None:
        self._configuration["sensor_label"] = label.strip()

    def _add_row(self) -> None:
        self._table.blockSignals(True)
        row = self._table.rowCount()
        self._table.insertRow(row)
        self._table.setItem(row, 0, QTableWidgetItem(""))
        self._table.setItem(row, 1, QTableWidgetItem(""))
        self._table.blockSignals(False)
        self._table.setCurrentCell(row, 0)
        self.refresh_fit()

    def _remove_rows(self) -> None:
        rows = set()
        for index in self._table.selectedIndexes():
            rows.add(index.row())
        if not rows and self._table.rowCount() > 0:
            rows.add(self._table.rowCount() - 1)
        for row in sorted(rows, reverse=True):
            self._table.removeRow(row)
        self.refresh_fit()

    def _import_csv(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(
            self, "Import calibration points", "", "CSV files (*.csv);;All files (*)"
        )
        if not filename:
            return
        try:
            points = import_points_csv(Path(filename))
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Import failed", str(error))
            return
        self._fill_table(points)
        self.refresh_fit()

    def _export_csv(self) -> None:
        filename, _ = QFileDialog.getSaveFileName(
            self, "Export calibration points", "", "CSV files (*.csv)"
        )
        if not filename:
            return
        try:
            export_points_csv(
                Path(filename), self.read_table_points(), self._labels.csv_header
            )
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Export failed", str(error))

    def set_dark_mode(self, enabled: bool) -> None:
        style_plot(self._plot, enabled)


class SettingsPage(QWidget):
    """Scrollable settings form with DAQ task inputs and calibration editors."""

    settings_saved = Signal()
    connection_test_requested = Signal(object)

    def __init__(self, settings: dict[str, Any]) -> None:
        super().__init__()
        self._settings = settings
        self._task_inputs: dict[str, tuple[QLineEdit, QLineEdit]] = {}
        self._calibration_editors: list[CalibrationEditor] = []
        self._parameter_inputs: dict[str, QDoubleSpinBox] = {}
        self._tolerance_inputs: dict[str, QDoubleSpinBox] = {}   # keyed by PR

        # The scroll area is transparent and inset slightly from the page frame,
        # so the frame's rounded corners and background show as on the Run page.
        page_layout = QVBoxLayout(self)
        page_layout.setContentsMargins(0, 10, 6, 10)
        scroll = QScrollArea()
        scroll.setObjectName("settingsScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.viewport().setObjectName("settingsViewport")
        page_layout.addWidget(scroll)

        body = QWidget()
        body.setObjectName("settingsBody")
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(30, 16, 24, 20)
        body_layout.setSpacing(22)
        scroll.setWidget(body)

        title = QLabel("Settings")
        title.setObjectName("pageTitle")
        subtitle = QLabel(
            "Configure NI MAX tasks and maintain pressure sensor calibration curves."
        )
        subtitle.setObjectName("placeholderText")
        body_layout.addWidget(title)
        body_layout.addWidget(subtitle)
        body_layout.addWidget(self._build_acquisition_card())
        body_layout.addWidget(self._build_calibration_card())
        body_layout.addWidget(self._build_mass_flow_card())
        body_layout.addWidget(self._build_results_card())
        body_layout.addWidget(self._build_parameters_card())

        footer = QHBoxLayout()
        self._save_status = QLabel("")
        self._save_status.setObjectName("settingsStatus")
        save_button = QPushButton("Save settings")
        save_button.setObjectName("primaryButton")
        save_button.clicked.connect(self._save)
        footer.addWidget(self._save_status, 1)
        footer.addWidget(save_button)
        body_layout.addLayout(footer)

    def _build_acquisition_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("settingsCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(22, 18, 22, 20)
        layout.setSpacing(12)

        heading = QLabel("NI-DAQmx task configuration")
        heading.setObjectName("sectionTitle")
        hint = QLabel(
            "Enter the NI MAX task name and optionally a channel name or "
            "zero-based channel index."
        )
        hint.setObjectName("placeholderText")
        layout.addWidget(heading)
        layout.addWidget(hint)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)
        for column, text in enumerate(("Measurement", "NI MAX task name", "Channel")):
            header = QLabel(text)
            header.setObjectName("settingsGridHeader")
            grid.addWidget(header, 0, column)
        task_settings = self._settings["daq_tasks"]
        row = 1
        for role, label in TASK_FIELDS:
            config = task_settings[role]
            task_name = QLineEdit(str(config.get("task_name", "")))
            task_name.setPlaceholderText("Task name from NI MAX")
            channel = QLineEdit(str(config.get("channel", "")))
            channel.setPlaceholderText("e.g. ai0 or 0")
            row_label = QLabel(label)
            row_label.setObjectName("settingsRowLabel")
            grid.addWidget(row_label, row, 0)
            grid.addWidget(task_name, row, 1)
            grid.addWidget(channel, row, 2)
            self._task_inputs[role] = (task_name, channel)
            row += 1
        grid.setColumnStretch(1, 2)
        grid.setColumnStretch(2, 1)
        layout.addLayout(grid)

        action_row = QHBoxLayout()
        self._test_button = QPushButton("Test connection")
        self._test_button.clicked.connect(self._test_connection)
        self._connection_status = QLabel("Connection test has not been run.")
        self._connection_status.setObjectName("connectionStatus")
        self._connection_status.setWordWrap(True)
        action_row.addWidget(self._test_button, 0, Qt.AlignmentFlag.AlignTop)
        action_row.addWidget(self._connection_status, 1)
        layout.addLayout(action_row)
        return card

    def _build_results_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("settingsCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(10)
        heading = QLabel("Run results")
        heading.setObjectName("sectionTitle")
        layout.addWidget(heading)

        row = QHBoxLayout()
        row.addWidget(QLabel("Results folder"))
        self._results_folder = QLineEdit(str(self._settings.get("results_folder", "")))
        self._results_folder.setPlaceholderText(f"Default: {default_results_folder()}")
        browse = QPushButton("Browse...")
        browse.clicked.connect(self._browse_results_folder)
        row.addWidget(self._results_folder, 1)
        row.addWidget(browse)
        layout.addLayout(row)
        return card

    def _browse_results_folder(self) -> None:
        start = self._results_folder.text().strip() or str(default_results_folder())
        folder = QFileDialog.getExistingDirectory(self, "Results folder", start)
        if folder:
            self._results_folder.setText(folder)

    def _build_parameters_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("settingsCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(22, 18, 22, 20)
        layout.setSpacing(12)
        heading = QLabel("Run parameters")
        heading.setObjectName("sectionTitle")
        hint = QLabel(
            "The numbers that control logging, tube-swap detection and the displays. "
            "They take effect when you press Save settings, including on a run in "
            "progress (any recording under way restarts)."
        )
        hint.setObjectName("placeholderText")
        hint.setWordWrap(True)
        layout.addWidget(heading)
        layout.addWidget(hint)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)
        for column, text in enumerate(("Parameter", "Value", "Default", "What it does")):
            header = QLabel(text)
            header.setObjectName("settingsGridHeader")
            grid.addWidget(header, 0, column)
        current = parameters_from_settings(self._settings)
        row = 1
        # Logging tolerance: one row per target PR.
        lowest, highest = TOLERANCE_LIMITS_PERCENT
        for index, (pr, default_fraction) in enumerate(DEFAULT_TOLERANCE_BY_PR.items()):
            name = QLabel(f"Logging tolerance, PR {pr}")
            name.setObjectName("settingsRowLabel")
            spin = QDoubleSpinBox()
            spin.setDecimals(3)
            spin.setRange(lowest, highest)
            spin.setSingleStep(0.005)
            spin.setSuffix(" %")
            spin.setKeyboardTracking(False)
            spin.setMinimumWidth(150)
            spin.setValue(current.tolerance_by_pr[pr] * 100)
            default = QLabel(f"{default_fraction * 100:g} %")
            default.setObjectName("placeholderText")
            help_text = QLabel(
                "How close to the target voltage counts as on target, for steps at this PR."
                if index == 0
                else ""
            )
            help_text.setObjectName("placeholderText")
            help_text.setWordWrap(True)
            grid.addWidget(name, row, 0)
            grid.addWidget(spin, row, 1)
            grid.addWidget(default, row, 2)
            grid.addWidget(help_text, row, 3)
            self._tolerance_inputs[pr] = spin
            row += 1
        for row, field in enumerate(PARAMETER_FIELDS, start=row):
            name = QLabel(field.label)
            name.setObjectName("settingsRowLabel")
            spin = QDoubleSpinBox()
            spin.setDecimals(field.decimals)
            spin.setRange(field.minimum, field.maximum)
            spin.setSingleStep(field.step)
            spin.setSuffix(f" {field.unit}")
            spin.setKeyboardTracking(False)
            spin.setMinimumWidth(150)
            spin.setValue(getattr(current, field.key) * field.scale)
            default_value = getattr(DEFAULT_PARAMETERS, field.key) * field.scale
            default = QLabel(f"{default_value:g} {field.unit}")
            default.setObjectName("placeholderText")
            help_text = QLabel(field.help)
            help_text.setObjectName("placeholderText")
            help_text.setWordWrap(True)
            grid.addWidget(name, row, 0)
            grid.addWidget(spin, row, 1)
            grid.addWidget(default, row, 2)
            grid.addWidget(help_text, row, 3)
            self._parameter_inputs[field.key] = spin
        grid.setColumnStretch(3, 1)
        layout.addLayout(grid)

        restore = QPushButton("Restore defaults")
        restore.setToolTip("Put every run parameter back to its default (then press Save settings)")
        restore.clicked.connect(self._restore_parameter_defaults)
        restore_row = QHBoxLayout()
        restore_row.addWidget(restore)
        restore_row.addStretch(1)
        layout.addLayout(restore_row)
        return card

    def _restore_parameter_defaults(self) -> None:
        for pr, fraction in DEFAULT_TOLERANCE_BY_PR.items():
            self._tolerance_inputs[pr].setValue(fraction * 100)
        for field in PARAMETER_FIELDS:
            value = getattr(DEFAULT_PARAMETERS, field.key) * field.scale
            self._parameter_inputs[field.key].setValue(value)
        self._save_status.setText("Run parameters reset to defaults - press Save settings to keep them.")

    def _read_parameter_inputs(self) -> dict[str, float]:
        values = {
            "tolerance_by_pr": {
                pr: spin.value() / 100 for pr, spin in self._tolerance_inputs.items()
            }
        }
        for field in PARAMETER_FIELDS:
            values[field.key] = self._parameter_inputs[field.key].value() / field.scale
        return RunParameters(**values).to_settings()

    def _build_mass_flow_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("settingsCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(10)
        heading = QLabel("Mass flow calibration")
        heading.setObjectName("sectionTitle")
        hint = QLabel(
            "Converts signal SLPM (flow meter voltage x 200) to screen SLPM. "
        )
        hint.setObjectName("placeholderText")
        hint.setWordWrap(True)
        layout.addWidget(heading)
        layout.addWidget(hint)

        editor = CalibrationEditor(
            "Signal SLPM to screen SLPM",
            self._settings["calibrations"]["mass_flow"],
            MASS_FLOW_LABELS,
            two_part=True,
        )
        self._calibration_editors.append(editor)
        layout.addWidget(editor)
        return card

    def _build_calibration_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("settingsCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(10)
        heading = QLabel("Pressure calibration")
        heading.setObjectName("sectionTitle")
        layout.addWidget(heading)

        tabs = QTabWidget()
        calibrations = self._settings["calibrations"]
        for key, title, labels in (
            ("differential", "Differential sensor", DIFFERENTIAL_LABELS),
            ("absolute", "Absolute sensor", ABSOLUTE_LABELS),
        ):
            editor = CalibrationEditor(title, calibrations[key], labels)
            self._calibration_editors.append(editor)
            tabs.addTab(editor, title)
        layout.addWidget(tabs)
        return card

    def _read_task_inputs(self) -> dict[str, dict[str, str]]:
        tasks: dict[str, dict[str, str]] = {}
        for role, (task_name, channel) in self._task_inputs.items():
            tasks[role] = {
                "task_name": task_name.text().strip(),
                "channel": channel.text().strip(),
            }
        return tasks

    def _test_connection(self) -> None:
        self._test_button.setEnabled(False)
        self._connection_status.setText(
            "Testing configured channels (live acquisition paused)..."
        )
        self.connection_test_requested.emit(self._read_task_inputs())

    def show_connection_results(self, results: Mapping[str, str]) -> None:
        lines = [f"NI devices: {results.get('devices', 'unknown')}"]
        for role, label in TASK_FIELDS:
            lines.append(f"{label}: {results.get(role, 'not tested')}")
        self._connection_status.setText("\n".join(lines))
        self._test_button.setEnabled(True)

    def show_connection_error(self, message: str) -> None:
        self._connection_status.setText(f"Connection test failed: {message}")
        self._test_button.setEnabled(True)

    def _save(self) -> None:
        for editor in self._calibration_editors:
            if not editor.refresh_fit():
                self._save_status.setText(
                    "Could not save settings: fix the calibration table first."
                )
                return
        self._settings["daq_tasks"] = self._read_task_inputs()
        self._settings["results_folder"] = self._results_folder.text().strip()
        self._settings["run_parameters"] = self._read_parameter_inputs()
        try:
            saved_path = save_settings(self._settings)
        except OSError as error:
            self._save_status.setText(f"Could not save settings: {error}")
            return
        self._save_status.setText(f"Saved to {saved_path}")
        self.settings_saved.emit()

    def set_dark_mode(self, enabled: bool) -> None:
        for editor in self._calibration_editors:
            editor.set_dark_mode(enabled)

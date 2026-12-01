"""Run page panel: New Run, step list, distance-to-target indicator, results."""

from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from config.settings import results_folder, save_settings
from processing.live_data import ProcessedSample
from run_logic.results import result_from_session, save_csv
from run_logic.parameters import RunParameters, parameters_from_settings
from run_logic.sequence import SENSOR_NAMES, plan_run
from run_logic.session import (
    CURRENT,
    GATE_DETECTED,
    GATE_OVERRIDDEN,
    GATE_WAITING,
    LOGGED,
    RunSession,
)
from ui.fine_adjuster import FineAdjusterWindow
from ui.run_dialogs import NewRunDialog, PastRunsDialog, ResultsDialog

GREEN = "#2ea043"
AMBER = "#d29922"
NEUTRAL = "#7d8a9a"
ROW_LOGGED = QColor(46, 160, 67, 90)     # translucent: works in both themes
ROW_CURRENT = QColor(104, 167, 255, 70)
WARNING_TEXT = QColor("#e5534b")
INDICATOR_FILL_ALPHA = 0.35  # opacity of the indicator's green/amber fill

STEP_COLUMNS = ("Step", "Target PR", "Sensor", "Target V", "Status")
STEP_TABLE_MIN_HEIGHT = 365  # px; grows further if the rows need more


class RunPanel(QFrame):
    """Everything for one test run on the Run page."""

    sensor_requested = Signal(str)        # step needs this sensor shown
    ambient_pressure_set = Signal(float)  # run's p_a, for the live PR readouts

    def __init__(self, settings: dict[str, Any]) -> None:
        super().__init__()
        self.setObjectName("runPanel")
        self._settings = settings
        self._session: RunSession | None = None
        self._saved_path: Path | None = None
        self._table_rows: list[tuple[str, int]] = []  # ("step"|"gate", index)
        self._shown_index = -1
        self._adjuster: FineAdjusterWindow | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 16)
        layout.setSpacing(12)

        header = QHBoxLayout()
        title = QLabel("Test run")
        title.setObjectName("sectionTitle")
        self._run_info = QLabel("No run in progress.")
        self._run_info.setObjectName("placeholderText")
        new_run = QPushButton("New Run")
        new_run.setObjectName("primaryButton")
        new_run.clicked.connect(self._new_run)
        self._results_button = QPushButton("Results")
        self._results_button.clicked.connect(self._show_results)
        self._results_button.setEnabled(False)
        past_runs = QPushButton("Past runs")
        past_runs.clicked.connect(self._show_past_runs)
        header.addWidget(title)
        header.addSpacing(16)
        header.addWidget(self._run_info, 1)
        header.addWidget(new_run)
        header.addWidget(self._results_button)
        header.addWidget(past_runs)
        layout.addLayout(header)

        body = QHBoxLayout()
        body.setSpacing(16)
        self._table = QTableWidget(0, len(STEP_COLUMNS))
        self._table.setObjectName("stepTable")
        self._table.setHorizontalHeaderLabels(STEP_COLUMNS)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(30)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self._table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self._table.setMinimumHeight(STEP_TABLE_MIN_HEIGHT)
        body.addWidget(self._table, 3)
        body.addWidget(self._build_indicator(), 2)
        layout.addLayout(body)

        self.apply_parameters()   # tooltips, then the idle display

    # ----- layout --------------------------------------------------------
    def _build_indicator(self) -> QFrame:
        self._indicator = QFrame()
        self._indicator.setObjectName("distanceIndicator")
        layout = QVBoxLayout(self._indicator)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(6)

        self._step_title = QLabel()
        self._step_title.setObjectName("indicatorTitle")
        self._step_title.setWordWrap(True)
        layout.addWidget(self._step_title)

        values = QHBoxLayout()
        live_box = QVBoxLayout()
        self._live_caption = QLabel("Live")
        self._live_caption.setObjectName("readoutLabel")
        self._live_value = QLabel("--")
        self._live_value.setObjectName("indicatorValue")
        live_box.addWidget(self._live_caption)
        live_box.addWidget(self._live_value)
        target_box = QVBoxLayout()
        self._target_caption = QLabel("Target")
        self._target_caption.setObjectName("readoutLabel")
        self._target_value = QLabel("--")
        self._target_value.setObjectName("indicatorValue")
        target_box.addWidget(self._target_caption)
        target_box.addWidget(self._target_value)
        values.addLayout(live_box, 1)
        values.addLayout(target_box, 1)
        layout.addLayout(values)

        self._difference = QLabel("")
        self._difference.setObjectName("indicatorDelta")
        self._difference.setWordWrap(True)
        layout.addWidget(self._difference)

        self._hint = QLabel("")
        self._hint.setObjectName("indicatorHint")
        self._hint.setWordWrap(True)
        layout.addWidget(self._hint)

        self._hold_bar = QProgressBar()
        self._hold_bar.setRange(0, 1000)
        self._hold_bar.setTextVisible(False)
        self._hold_bar.setFixedHeight(10)
        layout.addWidget(self._hold_bar)

        # Automatic or manual logging, and the manual "Log point" button.
        log_row = QHBoxLayout()
        self._auto_log_box = QCheckBox("Log automatically")
        self._auto_log_box.setChecked(bool(self._settings.get("auto_log", True)))
        self._auto_log_box.toggled.connect(self._auto_log_toggled)
        log_row.addWidget(self._auto_log_box)
        log_row.addStretch(1)
        self._log_button = QPushButton("Log point")
        self._log_button.setObjectName("primaryButton")
        self._log_button.clicked.connect(self.log_point)
        # Keep the button's space when it is hidden, so ticking the box never
        # moves the row up or down.
        policy = self._log_button.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self._log_button.setSizePolicy(policy)
        log_row.addWidget(self._log_button)

        self._override_button = QPushButton("Manual override: tube has been swapped")
        self._override_button.clicked.connect(self._override_gate)
        layout.addWidget(self._override_button)
        # The logging row sits halfway between the bar and the Fine adjuster button.
        layout.addStretch(1)
        layout.addLayout(log_row)
        layout.addStretch(1)

        self._adjuster_button = QPushButton("Fine adjuster")
        self._adjuster_button.setObjectName("primaryButton")
        self._adjuster_button.setToolTip("Open the wide gauge for hitting the target exactly")
        self._adjuster_button.clicked.connect(self._open_adjuster)
        layout.addWidget(self._adjuster_button)
        return self._indicator

    def _set_indicator_colour(self, colour: str) -> None:
        """Border plus a translucent fill of the same colour (none when neutral)."""
        if colour == NEUTRAL:
            fill = ""
        else:
            rgb = QColor(colour)
            fill = (
                f" background: rgba({rgb.red()}, {rgb.green()}, {rgb.blue()}, "
                f"{INDICATOR_FILL_ALPHA});"
            )
        self._indicator.setStyleSheet(
            f"QFrame#distanceIndicator {{ border: 3px solid {colour}; "
            f"border-radius: 12px;{fill} }}"
        )

    # ----- run lifecycle -------------------------------------------------
    def _new_run(self) -> None:
        session = self._session
        if session is not None and not session.is_complete:
            answer = QMessageBox.question(
                self,
                "Start a new run?",
                "The current run is not finished. Start a new run anyway?\n"
                "(Steps logged so far are already saved.)",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return

        dialog = NewRunDialog(self)
        if dialog.exec() != NewRunDialog.DialogCode.Accepted:
            return
        try:
            steps = plan_run(dialog.ambient_pressure_mbar, self._settings["calibrations"])
        except (KeyError, ValueError) as error:
            QMessageBox.critical(self, "Cannot start run", f"Could not work out the targets: {error}")
            return

        warnings = []
        for step in steps:
            if not step.in_calibration_range:
                lowest, highest = step.calibration_range_v
                warnings.append(
                    f"Step {step.number} (PR {step.pressure_ratio:g}, "
                    f"{SENSOR_NAMES[step.sensor].lower()} sensor): target "
                    f"{step.target_voltage_v:.3f} V is outside the calibration range "
                    f"{lowest:.3f} to {highest:.3f} V."
                )
        if warnings:
            QMessageBox.warning(self, "Targets outside calibration range", "\n\n".join(warnings))

        self._session = RunSession(
            dialog.blade_id,
            dialog.ambient_pressure_mbar,
            steps,
            datetime.now(),
            auto_log=self._auto_log_box.isChecked(),
            parameters=parameters_from_settings(self._settings),
        )
        self._saved_path = None
        self._shown_index = -1
        self._results_button.setEnabled(True)
        self._run_info.setText(
            f"Blade {dialog.blade_id}     p_a {dialog.ambient_pressure_mbar:g} mbar"
        )
        self.ambient_pressure_set.emit(dialog.ambient_pressure_mbar)
        self._build_step_table()
        self._refresh()

    def update_sample(self, sample: ProcessedSample) -> None:
        session = self._session
        if session is None or session.is_complete:
            return
        logged = session.process(sample)
        if logged:
            self._save()
        self._refresh()
        if logged and session.is_complete:
            self._show_results()

    def _save(self) -> None:
        if self._session is None:
            return
        try:
            self._saved_path = save_csv(
                result_from_session(self._session), results_folder(self._settings)
            )
        except OSError as error:
            QMessageBox.warning(self, "Run not saved", f"Could not save the run CSV: {error}")

    def _params(self) -> RunParameters:
        """The current run's parameters, or the saved ones when there is no run."""
        if self._session is not None:
            return self._session.parameters
        return parameters_from_settings(self._settings)

    def apply_parameters(self) -> None:
        """Settings were saved: use the new run parameters (also mid-run)."""
        if self._session is not None:
            self._session.set_parameters(parameters_from_settings(self._settings))
        params = self._params()
        self._auto_log_box.setToolTip(
            f"Ticked: a step is logged after {params.settle_seconds:g} s + "
            f"{params.hold_seconds:g} s within the step's logging tolerance "
            "of the target (set per PR in Settings).\n"
            f"Unticked: press Log point to record {params.hold_seconds:g} s straight away."
        )
        self._log_button.setToolTip(f"Record {params.hold_seconds:g} s now and log this step")
        if self._session is not None:
            self._build_step_table()   # gate rows show the swap voltage
        self._refresh()

    def _auto_log_toggled(self, enabled: bool) -> None:
        self._settings["auto_log"] = enabled
        try:
            save_settings(self._settings)
        except OSError:
            pass  # only the remembered tick is lost
        if self._session is not None:
            self._session.set_auto_log(enabled)
        self._refresh()

    def log_point(self) -> None:
        """Manual mode: record the current step now (also used by the Fine adjuster)."""
        if self._session is not None and self._session.start_manual_log():
            self._refresh()

    def _override_gate(self) -> None:
        if self._session is not None:
            self._session.override_gate()
            self._refresh()

    def _show_results(self) -> None:
        if self._session is None:
            return
        ResultsDialog(result_from_session(self._session), self._saved_path, self).exec()

    def _show_past_runs(self) -> None:
        PastRunsDialog(results_folder(self._settings), self).exec()

    # ----- display -------------------------------------------------------
    def _build_step_table(self) -> None:
        session = self._session
        self._table_rows = []
        for index in range(len(session.steps)):
            if index in session.gates:
                self._table_rows.append(("gate", index))
            self._table_rows.append(("step", index))
        self._table.clearSpans()
        self._table.setRowCount(len(self._table_rows))
        for row, (kind, index) in enumerate(self._table_rows):
            for column in range(len(STEP_COLUMNS)):
                item = QTableWidgetItem("")
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self._table.setItem(row, column, item)
            if kind == "gate":
                self._table.setSpan(row, 0, 1, 4)
                gate = session.gates[index]
                self._table.item(row, 0).setText(
                    f"Swap tube to the {SENSOR_NAMES[gate.sensor].lower()} sensor"
                )
                self._table.item(row, 0).setToolTip(
                    f"Detected when the {SENSOR_NAMES[gate.sensor].lower()} sensor's "
                    f"voltage changes by {self._params().swap_jump_v:g} V"
                )
            else:
                step = session.steps[index]
                self._table.item(row, 0).setText(str(step.number))
                self._table.item(row, 1).setText(f"{step.pressure_ratio:g}")
                self._table.item(row, 2).setText(SENSOR_NAMES[step.sensor])
                target_item = self._table.item(row, 3)
                target_item.setText(f"{step.target_voltage_v:.3f} V")
                if not step.in_calibration_range:
                    target_item.setText(f"{step.target_voltage_v:.3f} V  ⚠")
                    target_item.setForeground(QBrush(WARNING_TEXT))
                    lowest, highest = step.calibration_range_v
                    target_item.setToolTip(
                        f"Outside the calibration range {lowest:.3f} to {highest:.3f} V"
                    )

        # Tall enough to show every row without scrolling.
        needed = self._table.horizontalHeader().sizeHint().height()
        for row in range(self._table.rowCount()):
            needed += self._table.rowHeight(row)
        needed += 2 * self._table.frameWidth() + 4
        self._table.setMinimumHeight(max(STEP_TABLE_MIN_HEIGHT, needed))

    def _show_idle(self) -> None:
        self._table.setRowCount(0)
        self._step_title.setText("No run in progress")
        self._live_caption.setText("Live")
        self._target_caption.setText("Target")
        self._live_value.setText("--")
        self._target_value.setText("--")
        self._difference.setText("")
        self._hint.setText("Press New Run to start.")
        self._hold_bar.setValue(0)
        self._override_button.setVisible(False)
        self._adjuster_button.setEnabled(False)  # needs a run (Blade ID and p_a)
        self._update_log_button()
        self._set_indicator_colour(NEUTRAL)

    def _open_adjuster(self) -> None:
        if self._session is None:
            return
        if self._adjuster is None:
            self._adjuster = FineAdjusterWindow(self.window())
            self._adjuster.log_point_requested.connect(self.log_point)
        self._adjuster.set_session(self._session)
        self._adjuster.open_window()

    def _update_log_button(self) -> None:
        session = self._session
        manual = not self._auto_log_box.isChecked()
        self._log_button.setVisible(manual)
        if session is not None and session.is_manual_recording:
            self._log_button.setText("Recording…")   # seconds are shown in the hint
            self._log_button.setEnabled(False)
        else:
            self._log_button.setText("Log point")
            self._log_button.setEnabled(session is not None and session.can_log_manually)

    def _refresh(self) -> None:
        session = self._session
        if session is None:
            self._show_idle()
            return
        self._adjuster_button.setEnabled(True)
        if self._adjuster is not None:
            self._adjuster.set_session(session)
        self._refresh_table()
        self._update_log_button()

        # Show the sensor the next voltage reading comes from.
        if session.current_index != self._shown_index:
            self._shown_index = session.current_index
            step = session.current_step
            if step is not None:
                self.sensor_requested.emit(step.sensor)

        if session.is_complete:
            self._step_title.setText(f"Run complete: all {len(session.steps)} steps logged")
            self._live_caption.setText("Live")
            self._target_caption.setText("Target")
            self._live_value.setText("--")
            self._target_value.setText("--")
            self._difference.setText("")
            self._hint.setText("Press Results to see and copy the table.")
            self._hold_bar.setValue(0)
            self._override_button.setVisible(False)
            self._set_indicator_colour(GREEN)
            return

        step = session.current_step
        sensor_name = SENSOR_NAMES[step.sensor]
        gate = session.waiting_gate
        if gate is not None:
            self._live_caption.setText("Change")
            self._target_caption.setText("Needed")
        else:
            self._live_caption.setText("Live")
            self._target_caption.setText(
                f"Target  (±{session.tolerance_fraction * 100:g} %)"
            )
        if gate is not None:
            self._step_title.setText(
                f"Swap the tube to the {SENSOR_NAMES[gate.sensor].lower()} sensor "
                f"(before step {step.number}, PR {step.pressure_ratio:g})"
            )
            self._live_value.setText(f"{gate.change_v:.2f} V")
            self._target_value.setText(f"{self._params().swap_jump_v:.2f} V")
            self._difference.setText(
                f"{sensor_name} sensor change since the last step"
            )
            self._hint.setText(
                "The next step starts when this sensor's voltage has changed by "
                f"{self._params().swap_jump_v:g} V, or use the manual override."
            )
            self._hold_bar.setValue(round(min(1.0, gate.change_v / self._params().swap_jump_v) * 1000))
            self._override_button.setVisible(True)
            self._set_indicator_colour(AMBER)
            return

        self._override_button.setVisible(False)
        self._step_title.setText(
            f"Step {step.number} of {len(session.steps)}:  PR {step.pressure_ratio:g}"
            f"   ({sensor_name} sensor)"
        )
        self._target_value.setText(f"{step.target_voltage_v:.4f} V")
        deviation = session.deviation_fraction()
        if deviation is None:
            self._live_value.setText("--")
            self._difference.setText("Waiting for live data...")
            self._hint.setText("")
            self._hold_bar.setValue(0)
            self._set_indicator_colour(NEUTRAL)
            return

        difference_v = session.live_voltage_v - step.target_voltage_v
        self._live_value.setText(f"{session.live_voltage_v:.4f} V")
        self._difference.setText(f"Difference {difference_v:+.4f} V   ({deviation * 100:+.2f} %)")
        on_target = abs(deviation) <= session.tolerance_fraction
        if session.is_manual_recording:
            self._hint.setText(
                f"Recording - hold steady  {session.hold_seconds:.1f} / "
                f"{self._params().hold_seconds:g} s"
            )
            self._hold_bar.setValue(round(min(1.0, session.hold_seconds / self._params().hold_seconds) * 1000))
            self._set_indicator_colour(GREEN if on_target else AMBER)
            return
        if not session.auto_log and on_target:
            self._hint.setText("On target - press Log point when ready")
            self._hold_bar.setValue(0)
            self._set_indicator_colour(GREEN)
            return
        if on_target:
            if session.is_settling:
                self._hint.setText(
                    f"On target - hold it steady  {session.settle_seconds:.1f} / "
                    f"{self._params().settle_seconds:g} s before recording"
                )
                self._hold_bar.setValue(0)
            else:
                self._hint.setText(
                    f"Recording - hold steady  {session.hold_seconds:.1f} / "
                    f"{self._params().hold_seconds:g} s"
                )
                self._hold_bar.setValue(round(min(1.0, session.hold_seconds / self._params().hold_seconds) * 1000))
            self._set_indicator_colour(GREEN)
            return
        if difference_v < 0:
            self._hint.setText("Increase flow  ▲")
        else:
            self._hint.setText("Decrease flow  ▼")
        self._hold_bar.setValue(0)
        if abs(deviation) <= self._params().near_target_fraction:
            self._set_indicator_colour(AMBER)
        else:
            self._set_indicator_colour(NEUTRAL)

    def _refresh_table(self) -> None:
        session = self._session
        for row, (kind, index) in enumerate(self._table_rows):
            status_item = self._table.item(row, 4)
            if kind == "gate":
                gate = session.gates[index]
                if gate.status == GATE_DETECTED:
                    text, colour = "detected", ROW_LOGGED
                elif gate.status == GATE_OVERRIDDEN:
                    text, colour = "overridden", ROW_LOGGED
                elif gate.status == GATE_WAITING:
                    text, colour = "waiting", ROW_CURRENT
                else:
                    text, colour = "pending", None
            else:
                status = session.step_status(index)
                if status == LOGGED:
                    text, colour = "logged", ROW_LOGGED
                elif status == CURRENT and session.waiting_gate is None:
                    text, colour = "current", ROW_CURRENT
                else:
                    text, colour = "pending", None
            status_item.setText(text)
            for column in range(len(STEP_COLUMNS)):
                item = self._table.item(row, column)
                if colour is None:
                    item.setBackground(QBrush())
                else:
                    item.setBackground(QBrush(colour))

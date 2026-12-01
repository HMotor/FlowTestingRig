"""Live readout and rolling voltage plot of the processed live data."""

import math
from collections import deque
from datetime import timedelta
from typing import Any

import pyqtgraph as pg
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from calibration.curve import calibration_coefficients
from calibration.pressure import absolute_pressure_ratio, differential_pressure_ratio
from processing.live_data import ProcessedSample
from ui.run_panel import RunPanel
from ui.styles import style_plot

PLOT_HISTORY_SECONDS = 30
NOT_CONNECTED_TEXT = "Not detected"


class RunPage(QWidget):
    """Display real-time readings and calculated pressure ratios."""

    start_requested = Signal()
    stop_requested = Signal()
    ambient_pressure_committed = Signal(float)

    def __init__(self, settings: dict[str, Any]) -> None:
        super().__init__()
        self._settings = settings
        self._samples: deque[ProcessedSample] = deque(maxlen=5000)
        self._readout_values: dict[str, QLabel] = {}
        self._last_sample: ProcessedSample | None = None

        # Scrollable like the Settings page, so nothing is squashed on small
        # windows; the run panel sits at the top where it is always visible.
        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 10, 6, 10)
        scroll = QScrollArea()
        scroll.setObjectName("runScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.viewport().setObjectName("runViewport")
        outer_layout.addWidget(scroll)
        body = QWidget()
        body.setObjectName("runBody")
        scroll.setWidget(body)

        page_layout = QVBoxLayout(body)
        page_layout.setContentsMargins(30, 16, 24, 20)
        page_layout.setSpacing(18)

        title = QLabel("Run")
        title.setObjectName("pageTitle")
        subtitle = QLabel("Live readings from the flow-testing rig.")
        subtitle.setObjectName("placeholderText")
        page_layout.addWidget(title)
        page_layout.addWidget(subtitle)

        controls = QHBoxLayout()
        controls.addWidget(QLabel("Last ambient pressure p_a"))
        self._ambient_pressure = QDoubleSpinBox()
        self._ambient_pressure.setObjectName("ambientPressure")
        self._ambient_pressure.setDecimals(2)
        self._ambient_pressure.setRange(1.0, 200000.0)
        self._ambient_pressure.setValue(
            float(settings.get("ambient_pressure_mbar", 1013.25))
        )
        self._ambient_pressure.setSuffix(" mbar")
        self._ambient_pressure.valueChanged.connect(self._ambient_pressure_changed)
        self._ambient_pressure.editingFinished.connect(
            self._ambient_pressure_committed
        )
        controls.addWidget(self._ambient_pressure)
        controls.addStretch(1)

        self._start_button = QPushButton("Live data")
        self._start_button.setObjectName("primaryButton")
        self._start_button.clicked.connect(self.start_requested)
        self._stop_button = QPushButton("Stop")
        self._stop_button.clicked.connect(self.stop_requested)
        self._stop_button.setEnabled(False)
        controls.addWidget(self._start_button)
        controls.addWidget(self._stop_button)
        page_layout.addLayout(controls)

        self._run_panel = RunPanel(settings)
        self._run_panel.sensor_requested.connect(self._show_sensor)
        self._run_panel.ambient_pressure_set.connect(self._set_ambient_pressure)
        page_layout.addWidget(self._run_panel)

        readings_frame = QFrame()
        readings_frame.setObjectName("readoutsPanel")
        readings_grid = QGridLayout(readings_frame)
        readings_grid.setContentsMargins(18, 18, 18, 18)
        readings_grid.setSpacing(12)
        readouts = (
            ("diff_voltage", "Differential voltage", "V"),
            ("abs_voltage", "Absolute voltage", "V"),
            ("temperature_1", "Temperature T1", "°C"),
            ("temperature_2", "Temperature T2", "°C"),
            ("mass_flow", "Mass flow", "SLPM"),
            ("differential_pr", "Differential sensor PR", ""),
            ("absolute_pr", "Absolute sensor PR", ""),
        )
        for index, (key, label_text, unit) in enumerate(readouts):
            card = QFrame()
            card.setObjectName("readoutCard")
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(16, 12, 16, 12)
            card_layout.setSpacing(4)
            label = QLabel(label_text)
            label.setObjectName("readoutLabel")
            value = QLabel("--")
            value.setObjectName("readoutValue")
            value.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            unit_label = QLabel(unit)
            unit_label.setObjectName("readoutUnit")
            card_layout.addWidget(label)
            card_layout.addWidget(value)
            card_layout.addWidget(unit_label)
            card_layout.addStretch(1)   # keep labels aligned when a value is smaller
            readings_grid.addWidget(card, index // 4, index % 4)
            self._readout_values[key] = value
        page_layout.addWidget(readings_frame)

        # Active sensor selector, just above the plot it controls.
        sensor_row = QHBoxLayout()
        sensor_row.addWidget(QLabel("Active sensor"))
        self._active_sensor = QComboBox()
        self._active_sensor.setObjectName("activePressureSensor")
        self._active_sensor.addItem("Differential", "differential")
        self._active_sensor.addItem("Absolute", "absolute")
        active_sensor = settings.get("active_pressure_sensor", "differential")
        active_index = self._active_sensor.findData(active_sensor)
        self._active_sensor.setCurrentIndex(max(active_index, 0))
        self._active_sensor.currentIndexChanged.connect(self._active_sensor_changed)
        sensor_row.addWidget(self._active_sensor)
        sensor_row.addStretch(1)
        page_layout.addLayout(sensor_row)

        plot_frame = QFrame()
        plot_frame.setObjectName("plotPanel")
        plot_layout = QVBoxLayout(plot_frame)
        plot_layout.setContentsMargins(18, 14, 18, 14)
        plot_heading = QLabel("Active sensor voltage - last 30 seconds")
        plot_heading.setObjectName("sectionTitle")
        plot_layout.addWidget(plot_heading)
        self._plot = pg.PlotWidget()
        self._plot.setObjectName("liveVoltagePlot")
        self._plot.setMinimumHeight(190)
        self._plot.setLabel("bottom", "Time", units="s")
        self._plot.setLabel("left", "Voltage", units="V")
        self._plot.setXRange(-PLOT_HISTORY_SECONDS, 0, padding=0)
        self._plot.showGrid(x=True, y=True, alpha=0.25)
        self._voltage_curve = self._plot.plot(
            [], [], pen=pg.mkPen("#1769aa", width=2)
        )
        plot_layout.addWidget(self._plot)
        page_layout.addWidget(plot_frame, 1)

    def set_running(self, running: bool) -> None:
        self._start_button.setEnabled(not running)
        self._stop_button.setEnabled(running)

    def set_busy(self, busy: bool) -> None:
        self._start_button.setEnabled(not busy)
        self._stop_button.setEnabled(not busy)

    def update_sample(self, sample: ProcessedSample) -> None:
        """Show one processed sample (smoothing is done before it gets here)."""
        self._last_sample = sample
        self._samples.append(sample)
        self._readout_values["diff_voltage"].setText(
            f"{sample.differential_voltage_v:.4f}"
        )
        self._readout_values["abs_voltage"].setText(
            f"{sample.absolute_voltage_v:.4f}"
        )
        for key, value in (
            ("temperature_1", sample.temperature_1_c),
            ("temperature_2", sample.temperature_2_c),
        ):
            if value is None:
                self._set_readout(key, NOT_CONNECTED_TEXT, connected=False)
            else:
                self._set_readout(key, f"{value:.2f}")
        if sample.mass_flow_slpm is None:
            self._set_readout("mass_flow", NOT_CONNECTED_TEXT, connected=False)
        elif math.isfinite(sample.mass_flow_slpm):
            mass_flow = round(sample.mass_flow_slpm, 1)
            if mass_flow == 0:
                mass_flow = 0.0  # avoid showing "-0.0" from noise around zero flow
            self._set_readout("mass_flow", f"{mass_flow:.1f}")
        else:
            self._set_readout("mass_flow", "--")  # invalid calibration
        self._update_pressure_ratios()
        self._update_plot(sample)
        self._run_panel.update_sample(sample)

    def apply_parameters(self) -> None:
        """Settings were saved: pass the new run parameters to the run panel."""
        self._run_panel.apply_parameters()

    def _set_readout(self, key: str, text: str, connected: bool = True) -> None:
        """Set a readout; 'Not connected' is drawn smaller and muted (styles.py)."""
        label = self._readout_values[key]
        label.setText(text)
        if label.property("notConnected") != (not connected):
            label.setProperty("notConnected", not connected)
            label.style().unpolish(label)
            label.style().polish(label)

    def _show_sensor(self, sensor: str) -> None:
        """Switch the active-sensor selector (and plot) to the run's sensor."""
        index = self._active_sensor.findData(sensor)
        if index >= 0:
            self._active_sensor.setCurrentIndex(index)

    def _set_ambient_pressure(self, value: float) -> None:
        """Use the run's p_a for the live pressure-ratio readouts, and keep it."""
        self._ambient_pressure.setValue(value)
        self.ambient_pressure_committed.emit(value)

    def _ambient_pressure_changed(self, value: float) -> None:
        self._settings["ambient_pressure_mbar"] = value
        self._update_pressure_ratios()

    def _ambient_pressure_committed(self) -> None:
        self.ambient_pressure_committed.emit(self._ambient_pressure.value())

    def _active_sensor_changed(self, index: int) -> None:
        self._settings["active_pressure_sensor"] = self._active_sensor.itemData(index)
        if self._last_sample is not None:
            self._update_plot(self._last_sample)

    def _update_pressure_ratios(self) -> None:
        """Show both pressure ratios from the latest processed voltages."""
        sample = self._last_sample
        if sample is None:
            return
        calibrations = self._settings["calibrations"]
        ambient = self._ambient_pressure.value()
        try:
            diff_slope, diff_intercept = calibration_coefficients(
                calibrations["differential"]
            )
            abs_slope, abs_intercept = calibration_coefficients(calibrations["absolute"])
            differential_pr = differential_pressure_ratio(
                sample.differential_voltage_v,
                ambient,
                diff_slope,
                diff_intercept,
            )
            absolute_pr = absolute_pressure_ratio(
                sample.absolute_voltage_v,
                ambient,
                abs_slope,
                abs_intercept,
            )
        except ValueError:
            self._readout_values["differential_pr"].setText("--")
            self._readout_values["absolute_pr"].setText("--")
            return
        self._readout_values["differential_pr"].setText(f"{differential_pr:.4f}")
        self._readout_values["absolute_pr"].setText(f"{absolute_pr:.4f}")

    def _update_plot(self, newest_sample: ProcessedSample) -> None:
        cutoff = newest_sample.timestamp - timedelta(seconds=PLOT_HISTORY_SECONDS)
        while self._samples and self._samples[0].timestamp < cutoff:
            self._samples.popleft()
        use_differential = self._active_sensor.currentData() == "differential"
        times = []
        voltages = []
        for sample in self._samples:
            times.append((sample.timestamp - newest_sample.timestamp).total_seconds())
            if use_differential:
                voltages.append(sample.differential_voltage_v)
            else:
                voltages.append(sample.absolute_voltage_v)
        self._voltage_curve.setData(times, voltages)

    def set_dark_mode(self, enabled: bool) -> None:
        style_plot(self._plot, enabled)


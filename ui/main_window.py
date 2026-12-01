"""Main application window, acquisition lifecycle, and page navigation."""

from collections import deque
from collections.abc import Callable, Mapping
from copy import deepcopy
from datetime import datetime
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from acquisition.data_source import SensorSample
from acquisition.nidaqmx_source import NidaqmxDataSource
from acquisition.worker import AcquisitionWorker, ConnectionTestWorker
from config.app_config import APP_NAME, APP_VERSION, WINDOW_MINIMUM_SIZE, WINDOW_SIZE
from config.settings import DEFAULT_SETTINGS, save_settings
from run_logic.parameters import parameters_from_settings
from processing.live_data import LiveDataProcessor
from ui.pages import ExplanationsPage
from ui.run_page import RunPage
from ui.settings_page import SettingsPage
from ui.styles import application_stylesheet


class MainWindow(QMainWindow):
    """Window shell with sidebar navigation and live acquisition."""

    def __init__(
        self, data_source: NidaqmxDataSource, settings: dict[str, Any] | None = None
    ) -> None:
        super().__init__()
        self._data_source = data_source
        self._settings = settings if settings is not None else deepcopy(DEFAULT_SETTINGS)
        self._processor = LiveDataProcessor(self._settings)
        self._worker: AcquisitionWorker | None = None
        self._connection_worker: ConnectionTestWorker | None = None
        self._source_closed = False
        self._previous_sample_time: datetime | None = None
        self._sample_intervals: deque[float] = deque(maxlen=30)
        self._last_error = ""
        self._source_badge: QLabel | None = None
        self._run_page: RunPage | None = None
        self._settings_page: SettingsPage | None = None

        self.setWindowTitle(f"{APP_NAME}  v{APP_VERSION}")
        self.resize(*WINDOW_SIZE)
        self.setMinimumSize(*WINDOW_MINIMUM_SIZE)

        root = QWidget()
        root.setObjectName("appRoot")
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        sidebar = self._build_sidebar()
        content = self._build_content()
        root_layout.addWidget(sidebar)
        root_layout.addWidget(content, 1)

        self.setCentralWidget(root)
        self._build_status_bar()
        self.set_dark_mode(bool(self._settings.get("dark_mode", False)))
        self._active_task_settings = deepcopy(self._settings.get("daq_tasks", {}))
        self._run_page.start_requested.connect(self._start_from_settings)
        self._run_page.stop_requested.connect(self._stop_acquisition)
        self._run_page.ambient_pressure_committed.connect(
            self._save_ambient_pressure
        )
        self._settings_page.settings_saved.connect(self._on_settings_saved)
        self._settings_page.connection_test_requested.connect(
            self._start_connection_test
        )
        self._start_acquisition()

    def _build_sidebar(self) -> QFrame:
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(248)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(22, 26, 22, 22)
        layout.setSpacing(10)

        brand = QLabel("FLOW RIG")
        brand.setObjectName("brandTitle")
        subtitle = QLabel("PRESSURE TEST SYSTEM")
        subtitle.setObjectName("brandSubtitle")
        layout.addWidget(brand)
        layout.addWidget(subtitle)
        layout.addSpacing(36)

        section = QLabel("WORKSPACE")
        section.setObjectName("sectionLabel")
        layout.addWidget(section)

        self._page_stack = QStackedWidget()
        self._page_stack.setObjectName("pageStack")
        self._navigation_buttons: list[QPushButton] = []
        for index, title in enumerate(("Run", "Settings", "Explanations")):
            button = QPushButton(title)
            button.setObjectName("navButton")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(self._page_handler(index))
            self._navigation_buttons.append(button)
            layout.addWidget(button)
            if title == "Run":
                self._run_page = RunPage(self._settings)
                page = self._run_page
            elif title == "Settings":
                self._settings_page = SettingsPage(self._settings)
                page = self._settings_page
            else:
                self._explanations_page = ExplanationsPage(parameters_from_settings(self._settings))
                page = self._explanations_page
            self._page_stack.addWidget(page)

        layout.addStretch(1)
        theme_toggle = QCheckBox("Dark mode")
        theme_toggle.setObjectName("themeToggle")
        theme_toggle.setChecked(bool(self._settings.get("dark_mode", False)))
        theme_toggle.toggled.connect(self._handle_dark_mode)
        layout.addWidget(theme_toggle)

        self._show_page(0)
        return sidebar

    def _build_content(self) -> QFrame:
        content = QFrame()
        content.setObjectName("contentPanel")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(30, 26, 30, 30)
        layout.setSpacing(20)

        header = QHBoxLayout()
        title = QLabel("Flow testing rig")
        title.setObjectName("appTitle")
        self._source_badge = QLabel(self._data_source.name)
        self._source_badge.setObjectName("sourceBadge")
        self._source_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self._source_badge)

        layout.addLayout(header)
        layout.addWidget(self._page_stack, 1)
        return content

    def _build_status_bar(self) -> None:
        status_bar = self.statusBar()
        self._connection_status = QLabel("Connection: starting")
        self._connection_status.setObjectName("connectionStatusBar")
        self._sample_rate_status = QLabel("Sample rate: -- S/s")
        self._sample_rate_status.setObjectName("sampleRateStatusBar")
        self._last_error_status = QLabel("Last error: none")
        self._last_error_status.setObjectName("lastErrorStatusBar")
        status_bar.addWidget(self._connection_status)
        status_bar.addPermanentWidget(self._sample_rate_status)
        status_bar.addPermanentWidget(self._last_error_status, 1)

    def _start_acquisition(self) -> None:
        if self._source_closed:
            self._data_source = NidaqmxDataSource(self._active_task_settings)
            self._source_closed = False
            self._source_badge.setText(self._data_source.name)
        self._processor.reset()
        self._previous_sample_time = None
        self._sample_intervals.clear()
        self._last_error = ""
        self._set_last_error("")
        self._connection_status.setText("Connection: connecting")
        self._sample_rate_status.setText("Sample rate: -- S/s")
        worker = AcquisitionWorker(self._data_source)
        worker.sample_received.connect(self._on_sample_received)
        worker.error_occurred.connect(self._on_acquisition_error)
        worker.finished.connect(lambda: self._on_acquisition_finished(worker))
        self._worker = worker
        self._run_page.set_running(True)
        worker.start()

    def _start_from_settings(self) -> None:
        if self._worker is not None or self._connection_worker is not None:
            return
        self._active_task_settings = deepcopy(self._settings.get("daq_tasks", {}))
        self._start_acquisition()

    def _stop_acquisition(self) -> None:
        worker = self._worker
        self._worker = None
        if worker is not None and worker.isRunning():
            worker.requestInterruption()
            worker.wait()
        self._close_data_source()
        self._run_page.set_running(False)
        self._connection_status.setText("Connection: stopped")

    def _close_data_source(self) -> None:
        if self._source_closed:
            return
        self._source_closed = True
        try:
            self._data_source.close()
        except Exception as error:
            self._set_last_error(str(error))

    def _on_sample_received(self, sample: SensorSample) -> None:
        # Raw sample -> processed live data (flow calibration, then EMA).
        processed = self._processor.process(sample)
        self._run_page.update_sample(processed)
        if self._previous_sample_time is not None:
            interval = (sample.timestamp - self._previous_sample_time).total_seconds()
            if interval > 0:
                self._sample_intervals.append(interval)
                average_interval = sum(self._sample_intervals) / len(
                    self._sample_intervals
                )
                self._sample_rate_status.setText(
                    f"Sample rate: {1.0 / average_interval:.1f} S/s"
                )
        self._previous_sample_time = sample.timestamp
        missing = [
            name
            for name, value in (
                ("T1", sample.temperature_1_c),
                ("T2", sample.temperature_2_c),
                ("Mass flow", sample.mass_flow_voltage_v),
            )
            if value is None
        ]
        status = f"Connection: OK ({self._data_source.name})"
        if missing:
            status += f"  -  not connected: {', '.join(missing)}"
        self._connection_status.setText(status)
        reasons = dict(getattr(self._data_source, "not_connected", {}))
        self._connection_status.setToolTip(
            "\n".join(f"{role}: {reason}" for role, reason in reasons.items())
        )
        if self._last_error:
            self._last_error = ""
            self._set_last_error("")

    def _on_acquisition_error(self, message: str) -> None:
        self._connection_status.setText("Connection: error")
        self._last_error = message
        self._set_last_error(message)

    def _on_acquisition_finished(self, worker: AcquisitionWorker) -> None:
        if self._worker is not worker:
            return
        self._worker = None
        self._close_data_source()
        self._run_page.set_running(False)
        if not self._last_error:
            self._connection_status.setText("Connection: stopped")

    def _start_connection_test(self, tasks: Mapping[str, Mapping[str, str]]) -> None:
        if self._connection_worker is not None:
            return
        # The NI tasks reserve the hardware, so live acquisition must release it.
        self._stop_acquisition()
        self._run_page.set_busy(True)
        self._connection_status.setText("Connection: testing")
        worker = ConnectionTestWorker(tasks)
        worker.results_ready.connect(self._settings_page.show_connection_results)
        worker.error_occurred.connect(self._settings_page.show_connection_error)
        worker.error_occurred.connect(self._set_last_error)
        worker.finished.connect(lambda: self._on_connection_test_finished(worker))
        self._connection_worker = worker
        worker.start()

    def _on_connection_test_finished(
        self, worker: ConnectionTestWorker
    ) -> None:
        if self._connection_worker is not worker:
            return
        self._connection_worker = None
        self._run_page.set_busy(False)
        self._active_task_settings = deepcopy(self._settings.get("daq_tasks", {}))
        try:
            self._start_acquisition()
        except Exception as error:
            self._on_acquisition_error(str(error))

    def _on_settings_saved(self) -> None:
        self._run_page.apply_parameters()
        self._explanations_page.set_parameters(parameters_from_settings(self._settings))
        task_settings = self._settings.get("daq_tasks", {})
        if task_settings == self._active_task_settings:
            return
        self._stop_acquisition()
        self._active_task_settings = deepcopy(task_settings)
        try:
            self._start_acquisition()
        except Exception as error:
            self._on_acquisition_error(str(error))

    def _save_ambient_pressure(self, value: float) -> None:
        self._settings["ambient_pressure_mbar"] = value
        try:
            save_settings(self._settings)
        except OSError as error:
            self._set_last_error(f"Could not save ambient pressure: {error}")

    def _set_last_error(self, message: str) -> None:
        self._last_error_status.setText(f"Last error: {message or 'none'}")
        self._last_error_status.setToolTip(message)

    def _handle_dark_mode(self, enabled: bool) -> None:
        self.set_dark_mode(enabled)
        self._settings["dark_mode"] = enabled
        try:
            save_settings(self._settings)
        except OSError as error:
            QMessageBox.warning(self, "Settings could not be saved", str(error))

    def _show_page(self, index: int) -> None:
        self._page_stack.setCurrentIndex(index)
        for button_index, button in enumerate(self._navigation_buttons):
            button.setChecked(button_index == index)

    def _page_handler(self, index: int) -> Callable[[], None]:
        def show_page() -> None:
            self._show_page(index)

        return show_page

    def set_dark_mode(self, enabled: bool) -> None:
        """Apply the selected theme to the entire window."""
        self.setStyleSheet(application_stylesheet(enabled))
        self._run_page.set_dark_mode(enabled)
        self._settings_page.set_dark_mode(enabled)
        self._explanations_page.set_dark_mode(enabled)

    def shutdown(self) -> None:
        worker = self._worker
        self._worker = None
        if worker is not None and worker.isRunning():
            worker.requestInterruption()
            worker.wait()

        connection_worker = self._connection_worker
        self._connection_worker = None
        if connection_worker is not None and connection_worker.isRunning():
            connection_worker.wait()
        self._close_data_source()

    def closeEvent(self, event: QCloseEvent) -> None:
        self.shutdown()
        event.accept()

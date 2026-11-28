"""Qt worker threads for continuous acquisition and connection tests."""

import time
from typing import Mapping

from PySide6.QtCore import QThread, Signal

from acquisition.data_source import SensorSample
from acquisition.nidaqmx_source import (
    NidaqmxDataSource,
    describe_error,
    run_connection_test,
)


class AcquisitionWorker(QThread):
    """Poll a data source away from the GUI thread."""

    sample_received = Signal(object)
    error_occurred = Signal(str)

    def __init__(
        self, data_source: NidaqmxDataSource, sample_interval_seconds: float = 0.1
    ) -> None:
        super().__init__()
        self._data_source = data_source
        self._sample_interval_seconds = sample_interval_seconds

    def run(self) -> None:
        while not self.isInterruptionRequested():
            started_at = time.monotonic()
            try:
                sample: SensorSample = self._data_source.read_sample()
            except Exception as error:
                self.error_occurred.emit(describe_error(error))
                return

            self.sample_received.emit(sample)
            remaining = self._sample_interval_seconds - (
                time.monotonic() - started_at
            )
            if remaining > 0:
                self.msleep(round(remaining * 1000))


class ConnectionTestWorker(QThread):
    """Perform the Settings connection check without blocking the interface."""

    results_ready = Signal(object)
    error_occurred = Signal(str)

    def __init__(self, tasks: Mapping[str, Mapping[str, str]]) -> None:
        super().__init__()
        self._tasks = {
            role: dict(configuration) for role, configuration in tasks.items()
        }

    def run(self) -> None:
        try:
            self.results_ready.emit(run_connection_test(self._tasks))
        except Exception as error:
            self.error_occurred.emit(describe_error(error))

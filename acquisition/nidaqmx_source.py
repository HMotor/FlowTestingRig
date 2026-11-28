"""Live sensor data from the tasks saved in NI MAX (see PressureTest.py).

Two kinds of task exist on the rig:

* Hardware-timed, continuous tasks (DiffPressure_5005 at 1 kS/s and
  AbsPressure_Module9_01 at 200 S/s). Every poll reads everything that has
  arrived in the buffer since the previous poll and averages it.
* On-demand tasks (Temperatures on the PXIe-4353). Each read blocks for about
  0.12 s, so these are read continuously in a background thread and the most
  recent value is used. That keeps the pressure readings at the full poll rate.
"""

import threading
from collections.abc import Mapping
from datetime import datetime, timezone

import numpy as np
import nidaqmx
from nidaqmx.constants import READ_ALL_AVAILABLE, SampleTimingType
from nidaqmx.system import System
from nidaqmx.system.storage import PersistedTask

from acquisition.data_source import SensorSample

REQUIRED_ROLES = (
    "differential_pressure",
    "absolute_pressure",
    "thermocouple_1",
    "thermocouple_2",
    "mass_flow_meter",
)

FIRST_READ_TIMEOUT_S = 30.0      # generous, the 4353 temperature card is slow
ON_DEMAND_READ_TIMEOUT_S = 10.0
TEST_SAMPLES_PER_CHANNEL = 10    # buffered tasks, as in PressureTest.py


def describe_error(error: BaseException) -> str:
    """Return a one-line description, shortening NI-DAQmx's long messages."""
    message = str(error).strip()
    if not isinstance(error, nidaqmx.DaqError):
        return message
    lines = message.splitlines()
    if lines:
        return f"DAQmx error {error.error_code}: {lines[0]}"
    return f"DAQmx error {error.error_code}"


def _as_channel_rows(raw_reading: object, channel_count: int) -> np.ndarray:
    """Turn a task.read() result into a (channels, samples) array."""
    data = np.array(raw_reading, dtype=float)
    if data.ndim == 0:
        data = data.reshape(1, 1)
    elif data.ndim == 1:
        # One channel -> list of samples; several channels -> one sample each.
        data = data.reshape(1, -1) if channel_count == 1 else data.reshape(-1, 1)
    if data.shape[0] != channel_count:
        raise ValueError(
            f"Expected {channel_count} channel readings, got {data.shape[0]}."
        )
    return data


def _is_buffered(task: object) -> bool:
    try:
        return task.timing.samp_timing_type != SampleTimingType.ON_DEMAND
    except nidaqmx.DaqError:
        return False


def resolve_channel_index(
    task_name: str, channel_names: list[str], channel: str
) -> int:
    """Find a channel by full name, short name, or zero-based index."""
    channel = channel.strip()
    if channel and channel in channel_names:
        return channel_names.index(channel)
    if channel:
        short_names = [
            name.replace("\\", "/").rsplit("/", 1)[-1] for name in channel_names
        ]
        matching_indexes = [
            index for index, name in enumerate(short_names) if name == channel
        ]
        if len(matching_indexes) == 1:
            return matching_indexes[0]
        if len(matching_indexes) > 1:
            raise ValueError(
                f"Channel name {channel!r} is ambiguous in task {task_name!r}; "
                "use the full channel name or a zero-based index."
            )
    available = ", ".join(channel_names) or "none"
    if not channel and len(channel_names) == 1:
        return 0
    if not channel:
        raise ValueError(
            f"Task {task_name!r} has several channels ({available}); "
            "enter a channel name or zero-based index."
        )
    try:
        channel_index = int(channel)
    except ValueError as error:
        raise ValueError(
            f"Channel {channel!r} is not in task {task_name!r} "
            f"(channels: {available})."
        ) from error
    if channel_index < 0 or channel_index >= len(channel_names):
        raise ValueError(
            f"Channel index {channel_index} is out of range for task "
            f"{task_name!r} (channels: {available})."
        )
    return channel_index


def _group_roles_by_task(
    tasks: Mapping[str, Mapping[str, str]],
) -> dict[str, list[str]]:
    roles_by_task: dict[str, list[str]] = {}
    for role in REQUIRED_ROLES:
        task_name = str(tasks.get(role, {}).get("task_name", "")).strip()
        if not task_name:
            raise ValueError(f"No NI MAX task configured for {role}.")
        roles_by_task.setdefault(task_name, []).append(role)
    return roles_by_task


class _TaskReader:
    """Keep the latest per-channel values of one running NI task."""

    def __init__(self, task_name: str, task: object) -> None:
        self.task_name = task_name
        self.task = task
        self.channel_names = list(task.channel_names)
        self.buffered = _is_buffered(task)
        self._latest: np.ndarray | None = None
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._stop = threading.Event()
        self._error: BaseException | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self.task.start()
        if not self.buffered:
            self._thread = threading.Thread(
                target=self._read_on_demand_forever,
                name=f"NI reader {self.task_name}",
                daemon=True,
            )
            self._thread.start()

    def _read_on_demand_forever(self) -> None:
        count = len(self.channel_names)
        while not self._stop.is_set():
            try:
                raw = self.task.read(
                    number_of_samples_per_channel=1,
                    timeout=ON_DEMAND_READ_TIMEOUT_S,
                )
                values = _as_channel_rows(raw, count)[:, -1]
            except Exception as error:
                if not self._stop.is_set():
                    self._error = error
                self._ready.set()
                return
            with self._lock:
                self._latest = values
            self._ready.set()

    def values(self) -> np.ndarray:
        """Return the newest value of every channel in the task."""
        if self.buffered:
            return self._poll_buffer()
        if not self._ready.wait(FIRST_READ_TIMEOUT_S):
            raise TimeoutError(f"No data from task {self.task_name!r}.")
        if self._error is not None:
            raise RuntimeError(
                f"Task {self.task_name!r}: {describe_error(self._error)}"
            )
        with self._lock:
            return self._latest.copy()

    def _poll_buffer(self) -> np.ndarray:
        count = len(self.channel_names)
        rows = _as_channel_rows(
            self.task.read(number_of_samples_per_channel=READ_ALL_AVAILABLE, timeout=0),
            count,
        )
        if rows.shape[1] == 0 and self._latest is None:
            rows = _as_channel_rows(
                self.task.read(
                    number_of_samples_per_channel=1, timeout=FIRST_READ_TIMEOUT_S
                ),
                count,
            )
        if rows.shape[1]:
            self._latest = rows.mean(axis=1)
        return self._latest.copy()

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(ON_DEMAND_READ_TIMEOUT_S + 1)
        self.task.close()


class NidaqmxDataSource:
    """Read the configured channels from the persisted NI MAX tasks."""

    def __init__(self, tasks: Mapping[str, Mapping[str, str]]) -> None:
        self._task_configuration = {
            role: dict(configuration) for role, configuration in tasks.items()
        }
        self._readers: dict[str, _TaskReader] = {}
        self._channel_of_role: dict[str, tuple[str, int]] = {}

    @property
    def name(self) -> str:
        return "NI-DAQmx"

    def read_sample(self) -> SensorSample:
        """Combine the latest reading of every configured channel."""
        self._ensure_tasks_started()
        values = {name: reader.values() for name, reader in self._readers.items()}

        def channel_value(role: str) -> float:
            task_name, index = self._channel_of_role[role]
            return float(values[task_name][index])

        return SensorSample(
            timestamp=datetime.now(timezone.utc),
            differential_voltage_v=channel_value("differential_pressure"),
            absolute_voltage_v=channel_value("absolute_pressure"),
            temperature_1_c=channel_value("thermocouple_1"),
            temperature_2_c=channel_value("thermocouple_2"),
            mass_flow_voltage_v=channel_value("mass_flow_meter"),
        )

    def _ensure_tasks_started(self) -> None:
        if self._readers:
            return
        roles_by_task = _group_roles_by_task(self._task_configuration)
        try:
            for task_name, roles in roles_by_task.items():
                reader = _TaskReader(task_name, PersistedTask(task_name).load())
                self._readers[task_name] = reader
                for role in roles:
                    channel = str(self._task_configuration[role].get("channel", ""))
                    self._channel_of_role[role] = (
                        task_name,
                        resolve_channel_index(
                            task_name, reader.channel_names, channel
                        ),
                    )
                reader.start()
        except Exception:
            try:
                self.close()
            except Exception:
                pass
            raise

    def close(self) -> None:
        """Stop reader threads and release every NI task."""
        readers = tuple(self._readers.values())
        self._readers.clear()
        self._channel_of_role.clear()
        first_error: Exception | None = None
        for reader in readers:
            try:
                reader.close()
            except Exception as error:
                if first_error is None:
                    first_error = error
        if first_error is not None:
            raise RuntimeError(
                f"Could not close NI-DAQmx task: {describe_error(first_error)}"
            ) from first_error


def list_devices() -> list[str]:
    """Return 'name (product type)' for each NI device the driver can see."""
    return [
        f"{device.name} ({device.product_type})"
        for device in System.local().devices
    ]


def run_connection_test(
    tasks: Mapping[str, Mapping[str, str]],
) -> dict[str, str]:
    """Load each NI MAX task once, read a few samples, and report per input.

    The result is keyed by role; the extra key "devices" lists the NI devices.
    """
    results: dict[str, str] = {}
    try:
        devices = list_devices()
        results["devices"] = ", ".join(devices) if devices else "none found - check NI MAX"
    except Exception as error:
        results["devices"] = f"could not list devices: {describe_error(error)}"

    roles_by_task: dict[str, list[str]] = {}
    for role in REQUIRED_ROLES:
        task_name = str(tasks.get(role, {}).get("task_name", "")).strip()
        if task_name:
            roles_by_task.setdefault(task_name, []).append(role)
        else:
            results[role] = "Failed: no NI MAX task name configured."

    for task_name, roles in roles_by_task.items():
        try:
            task = PersistedTask(task_name).load()
        except Exception as error:
            for role in roles:
                results[role] = f"Failed: could not load task {task_name!r}: {describe_error(error)}"
            continue
        try:
            channel_names = list(task.channel_names)
            indexes: dict[str, int] = {}
            for role in roles:
                channel = str(tasks[role].get("channel", ""))
                try:
                    indexes[role] = resolve_channel_index(task_name, channel_names, channel)
                except ValueError as error:
                    results[role] = f"Failed: {error}"
            if not indexes:
                continue
            buffered = _is_buffered(task)
            task.start()
            raw = task.read(
                number_of_samples_per_channel=TEST_SAMPLES_PER_CHANNEL if buffered else 1,
                timeout=FIRST_READ_TIMEOUT_S,
            )
            task.stop()
            means = _as_channel_rows(raw, len(channel_names)).mean(axis=1)
            for role, index in indexes.items():
                results[role] = (
                    f"OK - {task_name} / {channel_names[index]} = {means[index]:.5g}"
                )
        except Exception as error:
            for role in roles:
                results.setdefault(role, f"Failed: {describe_error(error)}")
        finally:
            try:
                task.close()
            except Exception as error:
                for role in roles:
                    results.setdefault(role, f"Failed to close task: {describe_error(error)}")
    return results

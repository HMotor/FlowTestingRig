"""One test run: steps, point capture and sensor-swap gates.

Feed every processed live sample to RunSession.process(). It works through
the planned steps in order:

* Capture: once the active sensor's (EMA-smoothed) voltage comes within
  its PR's logging tolerance of the target, it must first stay there for
  settle_seconds (nothing is recorded yet), then for a further
  hold_seconds while samples are recorded. Leaving the band at any
  point restarts both. The recorded sample whose voltage is closest to the
  target is logged (both voltages, T1, T2, mass flow).
* Manual logging: with auto_log off, nothing is captured automatically.
  start_manual_log() records for hold_seconds straight away, with no
  settle time and no tolerance check, then logs the recorded sample closest
  to the target in the same way.
* Swap gates: where the next step uses the other pressure sensor, the tube has
  to be moved by hand. That step is held back until the newly connected
  sensor's voltage has changed by swap_jump_v from its value when the
  previous step was logged, or until the gate is overridden by hand.

The numbers come from RunParameters (run_logic.parameters), set on the
Settings page. The CAPTURE_* constants below are only their defaults
(the logging tolerance is per PR: see RunParameters.tolerance_for).
"""

from dataclasses import dataclass
from datetime import datetime

from processing.live_data import ProcessedSample
from run_logic.parameters import DEFAULT_PARAMETERS, RunParameters
from run_logic.sequence import ABSOLUTE, DIFFERENTIAL, PlannedStep

# Defaults only; a session uses its own RunParameters.
CAPTURE_SETTLE_SECONDS = DEFAULT_PARAMETERS.settle_seconds
CAPTURE_HOLD_SECONDS = DEFAULT_PARAMETERS.hold_seconds
SENSOR_SWAP_JUMP_V = DEFAULT_PARAMETERS.swap_jump_v
MAX_SAMPLE_GAP_SECONDS = DEFAULT_PARAMETERS.max_sample_gap_seconds

PENDING = "pending"
CURRENT = "current"
LOGGED = "logged"

GATE_PENDING = "pending"         # earlier steps not finished yet
GATE_WAITING = "waiting"         # waiting for the swap to be detected
GATE_DETECTED = "detected"       # voltage jump seen
GATE_OVERRIDDEN = "overridden"   # passed by hand


@dataclass(frozen=True)
class LoggedPoint:
    timestamp: datetime
    differential_voltage_v: float
    absolute_voltage_v: float
    temperature_1_c: float | None   # None: not connected
    temperature_2_c: float | None
    mass_flow_slpm: float | None


@dataclass
class SwapGate:
    before_step_index: int   # 0-based index of the step this gate holds back
    sensor: str              # the sensor the tube is moved to
    status: str = GATE_PENDING
    baseline_v: float | None = None
    change_v: float = 0.0

    @property
    def passed(self) -> bool:
        return self.status == GATE_DETECTED or self.status == GATE_OVERRIDDEN


def sensor_voltage(sample: ProcessedSample, sensor: str) -> float:
    if sensor == DIFFERENTIAL:
        return sample.differential_voltage_v
    if sensor == ABSOLUTE:
        return sample.absolute_voltage_v
    raise ValueError(f"Unknown sensor {sensor!r}.")


class RunSession:
    def __init__(
        self,
        blade_id: str,
        ambient_pressure_mbar: float,
        steps: list[PlannedStep],
        started_at: datetime,
        auto_log: bool = True,
        parameters: RunParameters = DEFAULT_PARAMETERS,
    ) -> None:
        self.blade_id = blade_id
        self.parameters = parameters
        self.auto_log = auto_log    # False: steps are only logged by start_manual_log()
        self.ambient_pressure_mbar = ambient_pressure_mbar
        self.steps = list(steps)
        self.started_at = started_at
        self.points: list[LoggedPoint | None] = [None] * len(self.steps)
        self.current_index = 0

        # A gate in front of every step whose sensor differs from the previous one.
        self.gates: dict[int, SwapGate] = {}
        for index in range(1, len(self.steps)):
            if self.steps[index].sensor != self.steps[index - 1].sensor:
                self.gates[index] = SwapGate(index, self.steps[index].sensor)

        # Live state for the display.
        self.live_voltage_v: float | None = None
        self.settle_seconds = 0.0   # time in the band so far, before recording
        self.hold_seconds = 0.0     # time recorded so far
        self._settle_start: datetime | None = None
        self._hold_samples: list[ProcessedSample] = []
        self._previous_time: datetime | None = None
        self._manual_recording = False

    # ----- state queries -------------------------------------------------
    @property
    def is_complete(self) -> bool:
        return self.current_index >= len(self.steps)

    @property
    def current_step(self) -> PlannedStep | None:
        if self.is_complete:
            return None
        return self.steps[self.current_index]

    @property
    def waiting_gate(self) -> SwapGate | None:
        """The gate holding back the current step, if it has not been passed."""
        gate = self.gates.get(self.current_index)
        if gate is None or gate.passed:
            return None
        return gate

    @property
    def tolerance_fraction(self) -> float:
        """Logging tolerance for the current step's PR (fraction of target)."""
        step = self.current_step
        if step is None:
            return self.parameters.tolerance_for(0.0)
        return self.parameters.tolerance_for(step.pressure_ratio)

    @property
    def is_manual_recording(self) -> bool:
        return self._manual_recording

    @property
    def can_log_manually(self) -> bool:
        """Log point is usable: manual mode, a step to log, no swap pending."""
        return (
            not self.auto_log
            and not self._manual_recording
            and self.current_step is not None
            and self.waiting_gate is None
            and self.live_voltage_v is not None
        )

    @property
    def is_settling(self) -> bool:
        """In the band, but still in the settle time before recording."""
        return self._settle_start is not None and not self._hold_samples

    def step_status(self, index: int) -> str:
        if self.points[index] is not None:
            return LOGGED
        if index == self.current_index:
            return CURRENT
        return PENDING

    def logged_count(self) -> int:
        count = 0
        for point in self.points:
            if point is not None:
                count += 1
        return count

    def deviation_fraction(self) -> float | None:
        """(live - target) / target for the current step, or None."""
        step = self.current_step
        if step is None or self.live_voltage_v is None:
            return None
        return (self.live_voltage_v - step.target_voltage_v) / abs(step.target_voltage_v)

    # ----- actions -------------------------------------------------------
    def override_gate(self) -> None:
        gate = self.waiting_gate
        if gate is not None:
            gate.status = GATE_OVERRIDDEN
            self._reset_hold()

    def set_parameters(self, parameters: RunParameters) -> None:
        """Use new run parameters from now on (restarts any capture)."""
        self.parameters = parameters
        self._manual_recording = False
        self._reset_hold()

    def set_auto_log(self, enabled: bool) -> None:
        """Switch between automatic and manual logging (cancels any capture)."""
        self.auto_log = enabled
        self._manual_recording = False
        self._reset_hold()

    def start_manual_log(self) -> bool:
        """Start recording the current step now. Returns False if not possible."""
        if not self.can_log_manually:
            return False
        self._reset_hold()
        self._manual_recording = True
        return True

    def process(self, sample: ProcessedSample) -> bool:
        """Use one processed sample. Returns True if a step was logged."""
        gap = False
        if self._previous_time is not None:
            seconds = (sample.timestamp - self._previous_time).total_seconds()
            gap = seconds > self.parameters.max_sample_gap_seconds
        self._previous_time = sample.timestamp

        step = self.current_step
        if step is None:
            return False
        self.live_voltage_v = sensor_voltage(sample, step.sensor)

        gate = self.waiting_gate
        if gate is not None:
            self._update_gate(gate, sample)
            if not gate.passed:
                self._reset_hold()
                return False

        if self._manual_recording:
            if gap:
                self._reset_hold()   # data dropped out: restart the recording
            return self._record(sample)
        if not self.auto_log:
            return False

        deviation = abs(self.live_voltage_v - step.target_voltage_v)
        if deviation > self.tolerance_fraction * abs(step.target_voltage_v):
            self._reset_hold()
            return False

        if gap:
            self._reset_hold()
        if self._settle_start is None:
            self._settle_start = sample.timestamp
        settled = (sample.timestamp - self._settle_start).total_seconds()
        if settled < self.parameters.settle_seconds:
            self.settle_seconds = settled
            return False
        self.settle_seconds = self.parameters.settle_seconds
        return self._record(sample)

    # ----- internals -----------------------------------------------------
    def _record(self, sample: ProcessedSample) -> bool:
        """Add a sample to the recording; log the step once it is long enough."""
        self._hold_samples.append(sample)
        first_time = self._hold_samples[0].timestamp
        self.hold_seconds = (sample.timestamp - first_time).total_seconds()
        if self.hold_seconds < self.parameters.hold_seconds:
            return False
        self._log_current_step(sample)
        return True

    def _update_gate(self, gate: SwapGate, sample: ProcessedSample) -> None:
        voltage = sensor_voltage(sample, gate.sensor)
        if gate.baseline_v is None:
            gate.baseline_v = voltage
        gate.status = GATE_WAITING
        gate.change_v = abs(voltage - gate.baseline_v)
        if gate.change_v >= self.parameters.swap_jump_v:
            gate.status = GATE_DETECTED

    def _log_current_step(self, latest_sample: ProcessedSample) -> None:
        step = self.steps[self.current_index]
        best = self._hold_samples[0]
        best_error = abs(sensor_voltage(best, step.sensor) - step.target_voltage_v)
        for candidate in self._hold_samples:
            error = abs(sensor_voltage(candidate, step.sensor) - step.target_voltage_v)
            if error < best_error:
                best = candidate
                best_error = error
        self.points[self.current_index] = LoggedPoint(
            timestamp=best.timestamp,
            differential_voltage_v=best.differential_voltage_v,
            absolute_voltage_v=best.absolute_voltage_v,
            temperature_1_c=best.temperature_1_c,
            temperature_2_c=best.temperature_2_c,
            mass_flow_slpm=best.mass_flow_slpm,
        )
        self.current_index += 1
        self._manual_recording = False
        self._reset_hold()

        # If the next step needs a tube swap, start watching for it now, with
        # the newly connected sensor's current voltage as the baseline.
        gate = self.gates.get(self.current_index)
        if gate is not None:
            gate.status = GATE_WAITING
            gate.baseline_v = sensor_voltage(latest_sample, gate.sensor)
            gate.change_v = 0.0

    def _reset_hold(self) -> None:
        self._settle_start = None
        self.settle_seconds = 0.0
        self._hold_samples = []
        self.hold_seconds = 0.0

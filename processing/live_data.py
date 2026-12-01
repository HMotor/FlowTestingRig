"""Turn raw DAQ samples into the processed live data the app works with.

Every raw sample goes through these steps, in order:

1. Mass flow: voltage -> signal SLPM (voltage x the meter scale, 200 by default)
               -> screen SLPM (two-part mass-flow calibration from the
                  settings, see calibration.curve.fit_two_part).
2. Exponential moving average (EMA) of the screen SLPM and of both pressure
   sensor voltages, with time constant EMA_TAU_SECONDS.

Temperatures are passed through unchanged.
"""

import math
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from acquisition.data_source import SensorSample
from calibration.curve import fit_two_part, points_from_settings
from calibration.pressure import mass_flow_slpm
from run_logic.parameters import parameters_from_settings

# Time constant tau [s] of the EMA. Larger = smoother but slower to follow.
EMA_TAU_SECONDS = 1.5


@dataclass(frozen=True)
class ProcessedSample:
    """One processed live reading."""

    timestamp: datetime
    differential_voltage_v: float  # EMA
    absolute_voltage_v: float      # EMA
    temperature_1_c: float | None  # None: not connected
    temperature_2_c: float | None  # None: not connected
    mass_flow_slpm: float | None   # screen SLPM, EMA; NaN if no valid calibration,
                                   # None if the flow meter is not connected


class LiveDataProcessor:
    """Apply the mass-flow calibration and the EMA to each raw sample.

    Call reset() whenever acquisition (re)starts, so the EMA does not carry
    over values from an earlier run.
    """

    def __init__(self, settings: dict[str, Any]) -> None:
        # The settings dictionary is shared with the Settings page, so edits to
        # the mass-flow calibration take effect on the next sample.
        self._settings = settings
        self.reset()

    def reset(self) -> None:
        self._previous_time: datetime | None = None
        self._ema_mass_flow: float | None = None
        self._ema_differential_v: float | None = None
        self._ema_absolute_v: float | None = None

    def process(self, sample: SensorSample) -> ProcessedSample:
        if sample.mass_flow_voltage_v is None:
            screen_mass_flow = None
        else:
            screen_mass_flow = self._screen_mass_flow(sample.mass_flow_voltage_v)

        if self._previous_time is None:
            alpha = 1.0  # first sample: the EMA starts at the sample itself
        else:
            dt = (sample.timestamp - self._previous_time).total_seconds()
            if dt < 0:
                dt = 0.0
            alpha = 1.0 - math.exp(-dt / EMA_TAU_SECONDS)
        self._previous_time = sample.timestamp

        self._ema_differential_v = _ema_step(
            self._ema_differential_v, sample.differential_voltage_v, alpha
        )
        self._ema_absolute_v = _ema_step(
            self._ema_absolute_v, sample.absolute_voltage_v, alpha
        )
        if screen_mass_flow is not None and math.isfinite(screen_mass_flow):
            self._ema_mass_flow = _ema_step(self._ema_mass_flow, screen_mass_flow, alpha)
            mass_flow = self._ema_mass_flow
        else:
            # Not connected (None) or no usable calibration (NaN): report that
            # and restart this EMA once a value is available again.
            self._ema_mass_flow = None
            mass_flow = screen_mass_flow

        return ProcessedSample(
            timestamp=sample.timestamp,
            differential_voltage_v=self._ema_differential_v,
            absolute_voltage_v=self._ema_absolute_v,
            temperature_1_c=sample.temperature_1_c,
            temperature_2_c=sample.temperature_2_c,
            mass_flow_slpm=mass_flow,
        )

    def _screen_mass_flow(self, voltage_v: float) -> float:
        """Voltage -> signal SLPM -> screen SLPM. NaN if not possible."""
        try:
            scale = parameters_from_settings(self._settings).mass_flow_slpm_per_v
            signal_slpm = mass_flow_slpm(voltage_v, scale)
            calibration = fit_two_part(
                points_from_settings(self._settings["calibrations"]["mass_flow"])
            )
        except ValueError:
            return math.nan
        return calibration.apply(signal_slpm)


def _ema_step(previous: float | None, new_value: float, alpha: float) -> float:
    """One EMA update: previous + alpha * (new - previous)."""
    if previous is None:
        return new_value
    return previous + alpha * (new_value - previous)

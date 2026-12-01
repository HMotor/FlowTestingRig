"""The record produced by every acquisition poll."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class SensorSample:
    """One simultaneous reading from the rig's analogue channels.

    The two pressure voltages are always present. The other inputs are None
    when their channel is not connected (see acquisition.nidaqmx_source).
    """

    timestamp: datetime
    differential_voltage_v: float
    absolute_voltage_v: float
    temperature_1_c: float | None
    temperature_2_c: float | None
    mass_flow_voltage_v: float | None

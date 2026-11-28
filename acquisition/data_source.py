"""The record produced by every acquisition poll."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class SensorSample:
    """One simultaneous reading from the rig's analogue channels."""

    timestamp: datetime
    differential_voltage_v: float
    absolute_voltage_v: float
    temperature_1_c: float
    temperature_2_c: float
    mass_flow_voltage_v: float

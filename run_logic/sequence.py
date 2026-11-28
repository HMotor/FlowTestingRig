"""The fixed test sequence and its target voltages.

Each target pressure ratio PR is turned into the voltage the active sensor
will read at that PR, by inverting the sensor's calibration p = m * V + c:

* differential sensor (reads gauge pressure p0 - p_a):
      V = (p_a * (PR - 1) - c_d) / m_d
* absolute sensor (reads box pressure p0):
      V = (p_a * PR - c_a) / m_a
"""

from dataclasses import dataclass
from typing import Any

from calibration.curve import calibration_coefficients, points_from_settings

DIFFERENTIAL = "differential"
ABSOLUTE = "absolute"
SENSOR_NAMES = {DIFFERENTIAL: "Differential", ABSOLUTE: "Absolute"}

# Sensible atmospheric pressure range for the New Run dialog [mbar].
AMBIENT_PRESSURE_MIN_MBAR = 800.0
AMBIENT_PRESSURE_MAX_MBAR = 1100.0

# The run, in order: (target PR, sensor connected to the box).
RUN_SEQUENCE = (
    (1.1, DIFFERENTIAL),
    (1.2, DIFFERENTIAL),
    (1.4, DIFFERENTIAL),
    (1.6, DIFFERENTIAL),
    (1.68, ABSOLUTE),
    (1.8, ABSOLUTE),
    (1.4, DIFFERENTIAL),
)


@dataclass(frozen=True)
class PlannedStep:
    number: int              # 1-based step number
    pressure_ratio: float
    sensor: str              # DIFFERENTIAL or ABSOLUTE
    target_voltage_v: float
    in_calibration_range: bool
    calibration_range_v: tuple[float, float]


def validate_ambient_pressure(ambient_pressure_mbar: float) -> None:
    """Raise ValueError unless p_a is a sensible atmospheric pressure."""
    if not (AMBIENT_PRESSURE_MIN_MBAR <= ambient_pressure_mbar <= AMBIENT_PRESSURE_MAX_MBAR):
        raise ValueError(
            f"Atmospheric pressure must be between {AMBIENT_PRESSURE_MIN_MBAR:g} "
            f"and {AMBIENT_PRESSURE_MAX_MBAR:g} mbar."
        )


def target_voltage(
    pressure_ratio: float,
    sensor: str,
    ambient_pressure_mbar: float,
    slope: float,
    intercept: float,
) -> float:
    """Voltage the given sensor reads when the box is at pressure_ratio."""
    if slope == 0:
        raise ValueError("Calibration slope must not be zero.")
    if sensor == DIFFERENTIAL:
        pressure_mbar = ambient_pressure_mbar * (pressure_ratio - 1.0)
    elif sensor == ABSOLUTE:
        pressure_mbar = ambient_pressure_mbar * pressure_ratio
    else:
        raise ValueError(f"Unknown sensor {sensor!r}.")
    return (pressure_mbar - intercept) / slope


def calibration_voltage_range(configuration: dict[str, Any]) -> tuple[float, float]:
    """Lowest and highest voltage among a sensor's calibration points."""
    voltages = [point.signal for point in points_from_settings(configuration)]
    if not voltages:
        raise ValueError("The calibration has no points.")
    return min(voltages), max(voltages)


def plan_run(
    ambient_pressure_mbar: float, calibrations: dict[str, Any]
) -> list[PlannedStep]:
    """Work out every step's target voltage from p_a and the calibrations."""
    validate_ambient_pressure(ambient_pressure_mbar)
    steps: list[PlannedStep] = []
    number = 1
    for pressure_ratio, sensor in RUN_SEQUENCE:
        configuration = calibrations[sensor]
        slope, intercept = calibration_coefficients(configuration)
        voltage = target_voltage(
            pressure_ratio, sensor, ambient_pressure_mbar, slope, intercept
        )
        lowest, highest = calibration_voltage_range(configuration)
        steps.append(
            PlannedStep(
                number=number,
                pressure_ratio=pressure_ratio,
                sensor=sensor,
                target_voltage_v=voltage,
                in_calibration_range=lowest <= voltage <= highest,
                calibration_range_v=(lowest, highest),
            )
        )
        number += 1
    return steps

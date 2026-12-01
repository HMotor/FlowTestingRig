"""Pressure and pressure-ratio conversions for calibrated sensors."""

import math

MASS_FLOW_SLPM_PER_VOLT = 200.0


def mass_flow_slpm(voltage_v: float, slpm_per_volt: float = MASS_FLOW_SLPM_PER_VOLT) -> float:
    """Convert the mass-flow meter's analogue voltage to signal SLPM.

    (The live data then converts signal SLPM to screen SLPM with the mass-flow
    calibration in the settings.)
    """
    if not math.isfinite(voltage_v):
        raise ValueError("Mass-flow voltage must be a finite number.")
    return voltage_v * slpm_per_volt


def differential_pressure_mbar(
    voltage_v: float, slope: float, intercept: float
) -> float:
    """Return gauge pressure (box pressure minus ambient) in mbar."""
    return slope * voltage_v + intercept


def absolute_pressure_mbar(voltage_v: float, slope: float, intercept: float) -> float:
    """Return absolute box pressure in mbar."""
    return slope * voltage_v + intercept


def differential_pressure_ratio(
    voltage_v: float,
    ambient_pressure_mbar: float,
    slope: float,
    intercept: float,
) -> float:
    """Calculate box-to-ambient pressure ratio from a differential sensor."""
    _validate_ambient_pressure(ambient_pressure_mbar)
    box_pressure = ambient_pressure_mbar + differential_pressure_mbar(
        voltage_v, slope, intercept
    )
    return box_pressure / ambient_pressure_mbar


def absolute_pressure_ratio(
    voltage_v: float,
    ambient_pressure_mbar: float,
    slope: float,
    intercept: float,
) -> float:
    """Calculate box-to-ambient pressure ratio from an absolute sensor."""
    _validate_ambient_pressure(ambient_pressure_mbar)
    box_pressure = absolute_pressure_mbar(voltage_v, slope, intercept)
    return box_pressure / ambient_pressure_mbar


def _validate_ambient_pressure(pressure_mbar: float) -> None:
    if not math.isfinite(pressure_mbar) or pressure_mbar <= 0:
        raise ValueError("Ambient pressure must be a finite value greater than zero.")

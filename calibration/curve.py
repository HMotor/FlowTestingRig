"""Calibration points and least-squares fitting (value = m * signal + c).

Used for both calibrations in the app:
* pressure sensors: value = pressure [mbar], signal = sensor voltage [V]
  -> one best-fit line through all points (fit_linear).
* mass flow:        value = screen SLPM,     signal = signal SLPM (V x 200)
  -> two parts (fit_two_part): best-fit line through every point except the
     first, plus a straight segment joining the first point to that line.
"""

import csv
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable


@dataclass(frozen=True)
class CalibrationPoint:
    value: float   # calibrated output (y)
    signal: float  # measured input (x)


@dataclass(frozen=True)
class CalibrationFit:
    slope: float
    intercept: float
    r_squared: float


def fit_linear(points: Iterable[CalibrationPoint]) -> CalibrationFit:
    """Fit value = slope * signal + intercept using least squares."""
    points = tuple(points)
    if len(points) < 2:
        raise ValueError("At least two calibration points are required.")
    for point in points:
        if not math.isfinite(point.value) or not math.isfinite(point.signal):
            raise ValueError("Calibration values must be finite numbers.")

    count = len(points)
    mean_signal = sum(point.signal for point in points) / count
    mean_value = sum(point.value for point in points) / count
    signal_variation = sum((point.signal - mean_signal) ** 2 for point in points)
    if signal_variation == 0:
        raise ValueError("Calibration inputs must not all be identical.")

    covariance = sum(
        (point.signal - mean_signal) * (point.value - mean_value) for point in points
    )
    slope = covariance / signal_variation
    intercept = mean_value - slope * mean_signal

    total_variation = sum((point.value - mean_value) ** 2 for point in points)
    if total_variation == 0:
        raise ValueError("Calibration outputs must not all be identical.")
    residual_variation = sum(
        (point.value - (slope * point.signal + intercept)) ** 2 for point in points
    )
    r_squared = 1 - residual_variation / total_variation
    return CalibrationFit(slope, intercept, r_squared)


@dataclass(frozen=True)
class TwoPartCalibration:
    """A straight segment from the first point, then the best-fit line.

    The best-fit line is fitted on every point except the first. The segment
    runs from the first point to the best-fit line at the second point's
    signal (the join), so the two parts meet without a step.
    """

    start_signal: float
    start_value: float
    join_signal: float
    join_value: float
    fit: CalibrationFit  # fitted on all points except the first

    def apply(self, signal: float) -> float:
        if signal >= self.join_signal:
            return self.fit.slope * signal + self.fit.intercept
        # Below the join (including below the first point): the segment's line.
        segment_slope = (self.join_value - self.start_value) / (
            self.join_signal - self.start_signal
        )
        return self.start_value + segment_slope * (signal - self.start_signal)


def fit_two_part(points: Iterable[CalibrationPoint]) -> TwoPartCalibration:
    """Fit the best-fit line on points 2..n and join point 1 to it.

    Points are used in the order given (table order).
    """
    points = tuple(points)
    if len(points) < 3:
        raise ValueError("At least three calibration points are required.")
    first = points[0]
    second = points[1]
    if not math.isfinite(first.value) or not math.isfinite(first.signal):
        raise ValueError("Calibration values must be finite numbers.")
    fit = fit_linear(points[1:])
    if second.signal <= first.signal:
        raise ValueError(
            "The second point's input must be larger than the first point's input."
        )
    join_value = fit.slope * second.signal + fit.intercept
    return TwoPartCalibration(
        start_signal=first.signal,
        start_value=first.value,
        join_signal=second.signal,
        join_value=join_value,
        fit=fit,
    )


def points_from_settings(configuration: dict[str, Any]) -> list[CalibrationPoint]:
    """Read the [value, signal] pairs stored in a calibration's settings."""
    points = []
    for value, signal in configuration["points"]:
        points.append(CalibrationPoint(float(value), float(signal)))
    return points


def calibration_coefficients(configuration: dict[str, Any]) -> tuple[float, float]:
    """Return (slope, intercept) for a calibration stored in the settings.

    Uses the stored fit if there is one, otherwise fits the stored points and
    stores the result. Raises ValueError if the points cannot be fitted.
    """
    slope = configuration.get("slope")
    intercept = configuration.get("intercept")
    if slope is None or intercept is None:
        fit = fit_linear(points_from_settings(configuration))
        configuration["slope"] = fit.slope
        configuration["intercept"] = fit.intercept
        configuration["r_squared"] = fit.r_squared
        slope = fit.slope
        intercept = fit.intercept
    return float(slope), float(intercept)


def _is_number(text: str) -> bool:
    try:
        float(text)
    except ValueError:
        return False
    return True


def import_points_csv(path: Path) -> list[CalibrationPoint]:
    """Read value,signal rows. A first row that is not numeric is a header."""
    with path.open("r", newline="", encoding="utf-8-sig") as csv_file:
        rows = []
        for row in csv.reader(csv_file):
            if row and any(cell.strip() for cell in row):
                rows.append(row)
    first_line = 1
    if rows and not all(_is_number(cell.strip()) for cell in rows[0][:2]):
        rows = rows[1:]
        first_line = 2
    points: list[CalibrationPoint] = []
    for line_number, row in enumerate(rows, start=first_line):
        if len(row) != 2:
            raise ValueError(f"Expected two columns on CSV line {line_number}.")
        try:
            points.append(CalibrationPoint(float(row[0]), float(row[1])))
        except ValueError as error:
            raise ValueError(f"Invalid numeric value on CSV line {line_number}.") from error
    if not points:
        raise ValueError("The CSV file contains no calibration points.")
    return points


def export_points_csv(
    path: Path,
    points: Iterable[CalibrationPoint],
    header: tuple[str, str] = ("value", "signal"),
) -> None:
    """Write calibration points as value,signal rows under the given header."""
    with path.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(header)
        for point in points:
            writer.writerow((point.value, point.signal))

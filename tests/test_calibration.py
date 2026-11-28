"""Tests for the supplied sensor calibration curves and settings persistence."""

import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from calibration.curve import (
    CalibrationPoint,
    export_points_csv,
    fit_linear,
    fit_two_part,
    import_points_csv,
    points_from_settings,
)
from calibration.pressure import (
    mass_flow_slpm,
    absolute_pressure_mbar,
    absolute_pressure_ratio,
    differential_pressure_mbar,
    differential_pressure_ratio,
)
from config.settings import DEFAULT_SETTINGS, load_settings, save_settings


class DefaultCalibrationTests(unittest.TestCase):
    def test_differential_sensor_fit(self) -> None:
        points = [
            CalibrationPoint(float(pressure), float(voltage))
            for pressure, voltage in DEFAULT_SETTINGS["calibrations"]["differential"][
                "points"
            ]
        ]
        fit = fit_linear(points)
        self.assertAlmostEqual(fit.slope, 69.8666, places=4)
        self.assertAlmostEqual(fit.intercept, -70.2041, places=4)

    def test_absolute_sensor_fit(self) -> None:
        points = [
            CalibrationPoint(float(pressure), float(voltage))
            for pressure, voltage in DEFAULT_SETTINGS["calibrations"]["absolute"][
                "points"
            ]
        ]
        fit = fit_linear(points)
        self.assertAlmostEqual(fit.slope, 199.4252, places=4)
        self.assertAlmostEqual(fit.intercept, 5.7606, places=4)

    def test_settings_save_and_load(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            settings = load_settings(path)
            settings["daq_tasks"]["mass_flow_meter"]["task_name"] = "FlowTask"
            save_settings(settings, path)

            restored = load_settings(path)

        self.assertEqual(
            restored["daq_tasks"]["mass_flow_meter"]["task_name"], "FlowTask"
        )
        self.assertEqual(
            restored["calibrations"]["differential"]["sensor_label"], "S/N 5005"
        )

    def test_default_mass_flow_calibration_is_identity(self) -> None:
        curve = fit_two_part(
            points_from_settings(DEFAULT_SETTINGS["calibrations"]["mass_flow"])
        )
        for signal in (0.0, 100.0, 250.0, 900.0):
            self.assertAlmostEqual(curve.apply(signal), signal)

    def test_two_part_fit_ignores_first_point_and_joins_it(self) -> None:
        # Points 2..4 lie exactly on value = signal - 0.4; point 1 is (0, 0).
        points = [
            CalibrationPoint(0.0, 0.0),
            CalibrationPoint(9.6, 10.0),
            CalibrationPoint(19.6, 20.0),
            CalibrationPoint(29.6, 30.0),
        ]
        curve = fit_two_part(points)
        self.assertAlmostEqual(curve.fit.slope, 1.0)
        self.assertAlmostEqual(curve.fit.intercept, -0.4)
        self.assertAlmostEqual(curve.fit.r_squared, 1.0)
        # Segment: (0, 0) -> join (10, 9.6); no step at the join.
        self.assertAlmostEqual(curve.join_signal, 10.0)
        self.assertAlmostEqual(curve.join_value, 9.6)
        self.assertAlmostEqual(curve.apply(0.0), 0.0)
        self.assertAlmostEqual(curve.apply(5.0), 4.8)
        self.assertAlmostEqual(curve.apply(10.0), 9.6)
        self.assertAlmostEqual(curve.apply(9.999999), 9.6, places=5)
        self.assertAlmostEqual(curve.apply(25.0), 24.6)

    def test_two_part_fit_needs_three_points_in_rising_order(self) -> None:
        with self.assertRaises(ValueError):
            fit_two_part([CalibrationPoint(0, 0), CalibrationPoint(1, 1)])
        with self.assertRaises(ValueError):
            fit_two_part(
                [CalibrationPoint(5, 5), CalibrationPoint(0, 0), CalibrationPoint(9, 9)]
            )

    def test_saved_settings_without_mass_flow_get_the_default(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            old = deepcopy(DEFAULT_SETTINGS)
            del old["calibrations"]["mass_flow"]
            save_settings(old, path)
            restored = load_settings(path)
        self.assertEqual(
            restored["calibrations"]["mass_flow"],
            DEFAULT_SETTINGS["calibrations"]["mass_flow"],
        )

    def test_calibration_csv_round_trip(self) -> None:
        points = [CalibrationPoint(12.5, 0.75), CalibrationPoint(25.0, 1.5)]
        with tempfile.TemporaryDirectory() as directory:
            for header in (("pressure_mbar", "voltage_v"), ("screen_slpm", "signal_slpm")):
                path = Path(directory) / "curve.csv"
                export_points_csv(path, points, header)
                self.assertEqual(import_points_csv(path), points)

    def test_pressure_conversions_for_both_sensors(self) -> None:
        differential_pressure = differential_pressure_mbar(2.0, 10.0, -5.0)
        self.assertAlmostEqual(differential_pressure, 15.0)
        self.assertAlmostEqual(
            differential_pressure_ratio(2.0, 1000.0, 10.0, -5.0), 1.015
        )
        self.assertAlmostEqual(absolute_pressure_mbar(2.0, 1000.0, 5.0), 2005.0)
        self.assertAlmostEqual(
            absolute_pressure_ratio(2.0, 1000.0, 1000.0, 5.0), 2.005
        )
        self.assertAlmostEqual(mass_flow_slpm(1.5), 300.0)

    def test_pressure_ratio_rejects_nonpositive_ambient_pressure(self) -> None:
        with self.assertRaises(ValueError):
            differential_pressure_ratio(1.0, 0.0, 1.0, 0.0)


if __name__ == "__main__":
    unittest.main()

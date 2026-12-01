"""Tests for the live-data processing: mass-flow calibration, then EMA."""

import math
import unittest
from copy import deepcopy
from datetime import datetime, timedelta, timezone

from acquisition.data_source import SensorSample
from config.settings import DEFAULT_SETTINGS
from processing.live_data import EMA_TAU_SECONDS, LiveDataProcessor

START = datetime(2026, 1, 1, tzinfo=timezone.utc)


def raw_sample(
    seconds: float, flow_v: float | None, diff_v: float = 1.0, temp_c: float | None = 21.0
) -> SensorSample:
    return SensorSample(
        timestamp=START + timedelta(seconds=seconds),
        differential_voltage_v=diff_v,
        absolute_voltage_v=5.0,
        temperature_1_c=temp_c,
        temperature_2_c=22.0,
        mass_flow_voltage_v=flow_v,
    )


def settings_with_flow_calibration(points: list[list[float]]) -> dict:
    settings = deepcopy(DEFAULT_SETTINGS)
    settings["calibrations"]["mass_flow"]["points"] = points
    return settings


class LiveDataProcessorTests(unittest.TestCase):
    def test_default_flow_calibration_is_one_to_one(self) -> None:
        processor = LiveDataProcessor(deepcopy(DEFAULT_SETTINGS))
        processed = processor.process(raw_sample(0.0, 0.5))
        self.assertAlmostEqual(processed.mass_flow_slpm, 100.0)  # 0.5 V x 200

    def test_flow_calibration_is_applied_before_the_ema(self) -> None:
        # Best-fit part: screen = 2 * signal + 10 (joined from (0, 0) at signal 50)
        settings = settings_with_flow_calibration([[0, 0], [110, 50], [2010, 1000]])
        processor = LiveDataProcessor(settings)
        first = processor.process(raw_sample(0.0, 0.5))  # signal 100 SLPM
        self.assertAlmostEqual(first.mass_flow_slpm, 210.0)

        second = processor.process(raw_sample(0.1, 1.0))  # signal 200 -> screen 410
        alpha = 1 - math.exp(-0.1 / EMA_TAU_SECONDS)
        self.assertAlmostEqual(second.mass_flow_slpm, 210.0 + alpha * (410.0 - 210.0))

    def test_ema_smooths_pressure_voltages_and_passes_temperatures(self) -> None:
        processor = LiveDataProcessor(deepcopy(DEFAULT_SETTINGS))
        processor.process(raw_sample(0.0, 0.0, diff_v=1.0))
        processed = processor.process(raw_sample(EMA_TAU_SECONDS, 0.0, diff_v=2.0))
        # After one time constant the EMA has covered 1 - 1/e of the step.
        self.assertAlmostEqual(processed.differential_voltage_v, 2.0 - math.exp(-1))
        self.assertEqual(processed.temperature_1_c, 21.0)
        self.assertEqual(processed.temperature_2_c, 22.0)

    def test_reset_restarts_the_ema(self) -> None:
        processor = LiveDataProcessor(deepcopy(DEFAULT_SETTINGS))
        processor.process(raw_sample(0.0, 1.0))
        processor.reset()
        processed = processor.process(raw_sample(0.1, 0.25))
        self.assertAlmostEqual(processed.mass_flow_slpm, 50.0)

    def test_low_flow_uses_the_segment_from_the_first_point(self) -> None:
        # Best fit through points 2..3: screen = signal + 4; join at signal 10 -> 14.
        settings = settings_with_flow_calibration([[0, 0], [14, 10], [104, 100]])
        processor = LiveDataProcessor(settings)
        processed = processor.process(raw_sample(0.0, 0.025))  # signal 5 SLPM
        self.assertAlmostEqual(processed.mass_flow_slpm, 7.0)  # halfway to the join

    def test_invalid_flow_calibration_gives_nan(self) -> None:
        settings = settings_with_flow_calibration([[0, 0], [1, 1]])  # needs 3 points
        processor = LiveDataProcessor(settings)
        processed = processor.process(raw_sample(0.0, 0.5))
        self.assertTrue(math.isnan(processed.mass_flow_slpm))
        self.assertAlmostEqual(processed.differential_voltage_v, 1.0)


    def test_flow_meter_not_connected(self) -> None:
        processor = LiveDataProcessor(deepcopy(DEFAULT_SETTINGS))
        processed = processor.process(raw_sample(0.0, None, temp_c=None))
        self.assertIsNone(processed.mass_flow_slpm)
        self.assertIsNone(processed.temperature_1_c)
        self.assertEqual(processed.differential_voltage_v, 1.0)
        # Reconnected: the flow EMA starts fresh from the new value.
        processed = processor.process(raw_sample(0.1, 0.5))
        self.assertAlmostEqual(processed.mass_flow_slpm, 100.0)

if __name__ == "__main__":
    unittest.main()

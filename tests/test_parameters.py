"""Tests for the run parameters set on the Settings page."""

import json
import tempfile
import unittest
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path

from acquisition.data_source import SensorSample
from config.settings import DEFAULT_SETTINGS, load_settings, save_settings
from processing.live_data import LiveDataProcessor, ProcessedSample
from run_logic.parameters import (
    DEFAULT_PARAMETERS,
    DEFAULT_TOLERANCE_BY_PR,
    FALLBACK_TOLERANCE_FRACTION,
    PARAMETER_FIELDS,
    RunParameters,
    parameters_from_settings,
)
from run_logic.sequence import plan_run
from run_logic.session import RunSession

START = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)


class ParameterSettingsTests(unittest.TestCase):
    def test_defaults_are_the_original_values(self) -> None:
        params = parameters_from_settings(deepcopy(DEFAULT_SETTINGS))
        self.assertEqual(params, DEFAULT_PARAMETERS)
        self.assertEqual(
            params.tolerance_by_pr,
            {"1.1": 0.0012, "1.2": 0.0011, "1.4": 0.0010, "1.6": 0.0009,
             "1.68": 0.00085, "1.8": 0.0008},
        )
        self.assertEqual(params.settle_seconds, 1.0)
        self.assertEqual(params.hold_seconds, 3.0)
        self.assertEqual(params.max_sample_gap_seconds, 1.0)
        self.assertEqual(params.swap_jump_v, 1.0)
        self.assertEqual(params.near_target_fraction, 0.1)
        self.assertEqual(params.mass_flow_slpm_per_v, 200.0)

    def test_every_parameter_has_a_settings_field(self) -> None:
        keys = {field.key for field in PARAMETER_FIELDS} | {"tolerance_by_pr"}
        self.assertEqual(keys, set(DEFAULT_PARAMETERS.to_settings()))
        for field in PARAMETER_FIELDS:
            shown_default = getattr(DEFAULT_PARAMETERS, field.key) * field.scale
            self.assertTrue(field.minimum <= shown_default <= field.maximum, field.key)

    def test_missing_or_invalid_values_fall_back_to_defaults(self) -> None:
        settings = {
            "run_parameters": {
                "hold_seconds": 5,              # whole number is fine
                "settle_seconds": "two",        # not a number
                "tolerance_by_pr": {"1.1": -1.0, "1.8": 0.0009},   # 1.1 out of range
                "swap_jump_v": float("nan"),
            }
        }
        params = parameters_from_settings(settings)
        self.assertEqual(params.hold_seconds, 5.0)
        self.assertEqual(params.settle_seconds, DEFAULT_PARAMETERS.settle_seconds)
        self.assertEqual(params.tolerance_by_pr["1.1"], DEFAULT_TOLERANCE_BY_PR["1.1"])
        self.assertEqual(params.tolerance_by_pr["1.8"], 0.0009)
        self.assertEqual(params.tolerance_by_pr["1.4"], DEFAULT_TOLERANCE_BY_PR["1.4"])
        self.assertEqual(params.swap_jump_v, DEFAULT_PARAMETERS.swap_jump_v)
        self.assertEqual(params.near_target_fraction, DEFAULT_PARAMETERS.near_target_fraction)

    def test_saved_parameters_round_trip(self) -> None:
        settings = deepcopy(DEFAULT_SETTINGS)
        settings["run_parameters"]["hold_seconds"] = 4.5
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            save_settings(settings, path)
            restored = load_settings(path)
        self.assertEqual(parameters_from_settings(restored).hold_seconds, 4.5)

    def test_old_settings_file_gets_default_parameters(self) -> None:
        old = deepcopy(DEFAULT_SETTINGS)
        del old["run_parameters"]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            path.write_text(json.dumps(old), encoding="utf-8")
            restored = load_settings(path)
        self.assertEqual(parameters_from_settings(restored), DEFAULT_PARAMETERS)


class SessionUsesParametersTests(unittest.TestCase):
    def make_session(self, params: RunParameters) -> RunSession:
        steps = plan_run(1013.25, deepcopy(DEFAULT_SETTINGS["calibrations"]))
        return RunSession("B", 1013.25, steps, START, parameters=params)

    def feed(self, session: RunSession, voltage: float, seconds: float, clock: list) -> bool:
        logged = False
        for _ in range(round(seconds / 0.1)):
            clock[0] += 0.1
            sample = ProcessedSample(
                START + timedelta(seconds=clock[0]), voltage, 5.0, 21.0, 22.0, 100.0
            )
            logged = session.process(sample) or logged
        return logged

    def test_custom_tolerance_and_times(self) -> None:
        params = RunParameters(
            tolerance_by_pr={"1.1": 0.01}, settle_seconds=0.0, hold_seconds=1.0
        )
        session = self.make_session(params)
        target = session.current_step.target_voltage_v
        clock = [0.0]
        # 0.5 % off: outside the default 0.1 % band but inside this 1 % band.
        self.assertFalse(self.feed(session, target * 1.005, 0.9, clock))
        self.assertTrue(self.feed(session, target * 1.005, 0.4, clock))
        self.assertEqual(session.current_index, 1)

    def test_each_pr_uses_its_own_tolerance(self) -> None:
        params = RunParameters(settle_seconds=0.0, hold_seconds=1.0)
        self.assertEqual(params.tolerance_for(1.68), 0.00085)
        self.assertEqual(params.tolerance_for(1.4), 0.0010)
        self.assertEqual(params.tolerance_for(2.5), FALLBACK_TOLERANCE_FRACTION)
        clock = [0.0]
        # Step 1 is PR 1.1 (0.12 %): 0.11 % off is on target and logs.
        session = self.make_session(params)
        self.assertAlmostEqual(session.tolerance_fraction, 0.0012)
        target = session.current_step.target_voltage_v
        self.assertTrue(self.feed(session, target * 1.0011, 1.3, clock))
        # Step 2 is PR 1.2 (0.11 %): 0.115 % off is outside and never logs.
        self.assertAlmostEqual(session.tolerance_fraction, 0.0011)
        target = session.current_step.target_voltage_v
        self.assertFalse(self.feed(session, target * 1.00115, 3.0, clock))
        self.assertTrue(self.feed(session, target * 1.0010, 1.3, clock))

    def test_changing_parameters_mid_run_restarts_recording(self) -> None:
        session = self.make_session(DEFAULT_PARAMETERS)
        target = session.current_step.target_voltage_v
        clock = [0.0]
        self.feed(session, target, 2.0, clock)
        self.assertGreater(session.hold_seconds, 0.0)
        session.set_parameters(RunParameters(hold_seconds=5.0))
        self.assertEqual(session.hold_seconds, 0.0)
        self.assertEqual(session.parameters.hold_seconds, 5.0)

    def test_swap_detection_voltage(self) -> None:
        session = self.make_session(RunParameters(swap_jump_v=3.0))
        session.current_index = 4            # the first absolute step, behind a gate
        gate = session.gates[4]
        gate.status = "waiting"
        gate.baseline_v = 5.0
        clock = [0.0]
        for _ in range(3):
            clock[0] += 0.1
            session.process(ProcessedSample(
                START + timedelta(seconds=clock[0]), 1.0, 7.0, 21.0, 22.0, 100.0
            ))
        self.assertFalse(gate.passed)        # 2 V change: not enough for 3 V
        clock[0] += 0.1
        session.process(ProcessedSample(
            START + timedelta(seconds=clock[0]), 1.0, 8.5, 21.0, 22.0, 100.0
        ))
        self.assertTrue(gate.passed)


class MassFlowScaleTests(unittest.TestCase):
    def test_scale_comes_from_the_settings(self) -> None:
        settings = deepcopy(DEFAULT_SETTINGS)
        settings["run_parameters"]["mass_flow_slpm_per_v"] = 100.0
        processor = LiveDataProcessor(settings)
        sample = SensorSample(START, 1.0, 5.0, 21.0, 22.0, 0.5)
        self.assertAlmostEqual(processor.process(sample).mass_flow_slpm, 50.0)


if __name__ == "__main__":
    unittest.main()

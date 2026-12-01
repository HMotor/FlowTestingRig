"""Tests for the test run: targets, capture, swap gates and results files."""

import math
import tempfile
import unittest
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path

from config.settings import DEFAULT_SETTINGS
from processing.live_data import ProcessedSample
from run_logic.results import (
    load_csv,
    result_from_session,
    run_filename,
    save_csv,
    to_tsv,
)
from run_logic.parameters import DEFAULT_TOLERANCE_BY_PR
from run_logic.sequence import ABSOLUTE, DIFFERENTIAL, plan_run, validate_ambient_pressure
from run_logic.session import (
    CAPTURE_HOLD_SECONDS,
    CAPTURE_SETTLE_SECONDS,
    GATE_DETECTED,
    GATE_OVERRIDDEN,
    GATE_WAITING,
    LOGGED,
    RunSession,
)

P_A = 1013.25
START = datetime(2026, 11, 28, 10, 0, 0, tzinfo=timezone.utc)
# Offsets as fractions of the strictest PR tolerance, so they hold for every step.
CAPTURE_TOLERANCE_FRACTION = min(DEFAULT_TOLERANCE_BY_PR.values())
INSIDE = 0.4 * CAPTURE_TOLERANCE_FRACTION
EDGE = 0.8 * CAPTURE_TOLERANCE_FRACTION


def planned_steps():
    return plan_run(P_A, deepcopy(DEFAULT_SETTINGS["calibrations"]))


class Feeder:
    """Builds 10 Hz processed samples with a running clock."""

    def __init__(self, session: RunSession) -> None:
        self.session = session
        self.seconds = 0.0
        self.diff_v = 1.0    # disconnected differential sensor (0 gauge)
        self.abs_v = 5.06    # disconnected absolute sensor (ambient)

    def feed(self, seconds: float, flow: float | None = 100.0) -> bool:
        logged = False
        steps = round(seconds / 0.1)
        for _ in range(steps):
            self.seconds += 0.1
            sample = ProcessedSample(
                timestamp=START + timedelta(seconds=self.seconds),
                differential_voltage_v=self.diff_v,
                absolute_voltage_v=self.abs_v,
                temperature_1_c=21.5,
                temperature_2_c=22.5,
                mass_flow_slpm=flow,
            )
            if self.session.process(sample):
                logged = True
        return logged

    def hold_on_target(self, flow: float | None = 100.0) -> bool:
        step = self.session.current_step
        if step.sensor == DIFFERENTIAL:
            self.diff_v = step.target_voltage_v * (1 + INSIDE)
        else:
            self.abs_v = step.target_voltage_v * (1 - INSIDE)
        return self.feed(CAPTURE_SETTLE_SECONDS + CAPTURE_HOLD_SECONDS + 0.3, flow)


class TargetVoltageTests(unittest.TestCase):
    def test_targets_at_standard_atmosphere(self) -> None:
        steps = planned_steps()
        expected = [2.455, 3.905, 6.806, 9.706, 8.507, 9.117, 6.806]
        sensors = [DIFFERENTIAL] * 4 + [ABSOLUTE] * 2 + [DIFFERENTIAL]
        self.assertEqual([step.pressure_ratio for step in steps], [1.1, 1.2, 1.4, 1.6, 1.68, 1.8, 1.4])
        for step, voltage, sensor in zip(steps, expected, sensors):
            self.assertAlmostEqual(step.target_voltage_v, voltage, places=3)
            self.assertEqual(step.sensor, sensor)
            self.assertTrue(step.in_calibration_range)

    def test_out_of_calibration_range_is_flagged(self) -> None:
        calibrations = deepcopy(DEFAULT_SETTINGS["calibrations"])
        # Differential calibration only up to 300 mbar (5.26 V): PR 1.4 and 1.6 fall outside.
        calibrations["differential"]["points"] = calibrations["differential"]["points"][:6]
        steps = plan_run(P_A, calibrations)
        flags = [step.in_calibration_range for step in steps]
        self.assertEqual(flags, [True, True, False, False, True, True, False])

    def test_ambient_pressure_range(self) -> None:
        validate_ambient_pressure(1013.25)
        for bad in (0.0, 500.0, 1200.0, math.nan):
            with self.assertRaises(ValueError):
                validate_ambient_pressure(bad)


class CaptureTests(unittest.TestCase):
    def test_step_logs_only_after_holding_within_tolerance(self) -> None:
        session = RunSession("B1", P_A, planned_steps(), START)
        feeder = Feeder(session)
        target = session.current_step.target_voltage_v

        feeder.diff_v = target * (1 + 2 * CAPTURE_TOLERANCE_FRACTION)  # outside: never logs
        self.assertFalse(feeder.feed(5.0))
        feeder.diff_v = target * (1 + EDGE)  # inside, but not long enough
        self.assertFalse(feeder.feed(CAPTURE_HOLD_SECONDS - 0.5))
        feeder.diff_v = target * (1 + 4 * CAPTURE_TOLERANCE_FRACTION)  # drifts out: hold restarts
        self.assertFalse(feeder.feed(0.5))
        self.assertTrue(feeder.hold_on_target(flow=123.4))

        self.assertEqual(session.step_status(0), LOGGED)
        self.assertEqual(session.current_index, 1)
        point = session.points[0]
        self.assertAlmostEqual(point.differential_voltage_v, target * (1 + INSIDE))
        self.assertAlmostEqual(point.mass_flow_slpm, 123.4)
        self.assertAlmostEqual(point.temperature_1_c, 21.5)

    def test_settle_time_comes_before_recording(self) -> None:
        session = RunSession("B1", P_A, planned_steps(), START)
        feeder = Feeder(session)
        target = session.current_step.target_voltage_v
        feeder.diff_v = target * (1 + INSIDE)

        feeder.feed(CAPTURE_SETTLE_SECONDS - 0.3)
        self.assertTrue(session.is_settling)
        self.assertEqual(session.hold_seconds, 0.0)
        feeder.feed(0.5)
        self.assertFalse(session.is_settling)   # recording now
        # Settle + hold together is needed: just short of it does not log.
        self.assertFalse(feeder.feed(CAPTURE_HOLD_SECONDS - 0.5))
        self.assertTrue(feeder.feed(0.5))

    def test_leaving_the_band_restarts_settle_and_recording(self) -> None:
        session = RunSession("B1", P_A, planned_steps(), START)
        feeder = Feeder(session)
        target = session.current_step.target_voltage_v
        outside = target * (1 + 2 * CAPTURE_TOLERANCE_FRACTION)

        feeder.diff_v = target * (1 + INSIDE)
        feeder.feed(CAPTURE_SETTLE_SECONDS - 0.3)   # out during the settle time
        feeder.diff_v = outside
        feeder.feed(0.1)
        self.assertFalse(session.is_settling)
        self.assertEqual(session.settle_seconds, 0.0)

        feeder.diff_v = target * (1 + INSIDE)
        feeder.feed(CAPTURE_SETTLE_SECONDS + 1.0)   # out during recording
        self.assertGreater(session.hold_seconds, 0.0)
        feeder.diff_v = outside
        feeder.feed(0.1)
        self.assertEqual(session.hold_seconds, 0.0)

        feeder.diff_v = target * (1 + INSIDE)
        self.assertFalse(feeder.feed(CAPTURE_SETTLE_SECONDS + CAPTURE_HOLD_SECONDS - 0.4))
        self.assertTrue(feeder.feed(0.6))

    def test_logs_the_sample_closest_to_target(self) -> None:
        session = RunSession("B1", P_A, planned_steps(), START)
        feeder = Feeder(session)
        target = session.current_step.target_voltage_v
        # Closest of all, but in the settle time, so not recorded.
        feeder.diff_v = target
        feeder.feed(0.1, flow=11.0)
        feeder.diff_v = target * (1 + EDGE)
        feeder.feed(CAPTURE_SETTLE_SECONDS + 0.5, flow=50.0)
        feeder.diff_v = target * (1 + 0.02 * CAPTURE_TOLERANCE_FRACTION)  # closest recorded
        feeder.feed(0.1, flow=77.0)
        feeder.diff_v = target * (1 - EDGE)
        self.assertTrue(feeder.feed(CAPTURE_HOLD_SECONDS, flow=60.0))
        self.assertAlmostEqual(session.points[0].mass_flow_slpm, 77.0)


class ManualLogTests(unittest.TestCase):
    """Auto-log off: steps are logged only with the Log point button."""

    def manual_session(self) -> tuple[RunSession, Feeder]:
        session = RunSession("B1", P_A, planned_steps(), START, auto_log=False)
        return session, Feeder(session)

    def test_nothing_is_logged_automatically(self) -> None:
        session, feeder = self.manual_session()
        self.assertFalse(feeder.hold_on_target())
        self.assertFalse(feeder.feed(10.0))
        self.assertEqual(session.current_index, 0)
        self.assertTrue(session.can_log_manually)

    def test_log_point_records_hold_time_without_settle_or_tolerance(self) -> None:
        session, feeder = self.manual_session()
        target = session.current_step.target_voltage_v
        feeder.diff_v = target * 1.05            # 5 % off: well outside the band
        feeder.feed(0.5)
        self.assertTrue(session.start_manual_log())
        self.assertTrue(session.is_manual_recording)
        self.assertFalse(session.can_log_manually)
        self.assertFalse(feeder.feed(CAPTURE_HOLD_SECONDS - 0.2, flow=40.0))
        feeder.diff_v = target * 1.01            # closest reading in the recording
        self.assertFalse(feeder.feed(0.1, flow=55.0))
        feeder.diff_v = target * 1.05
        self.assertTrue(feeder.feed(0.3, flow=40.0))   # about 3 s, no settle time
        self.assertEqual(session.current_index, 1)
        self.assertFalse(session.is_manual_recording)
        self.assertAlmostEqual(session.points[0].mass_flow_slpm, 55.0)

    def test_log_point_needs_manual_mode_and_live_data(self) -> None:
        session = RunSession("B1", P_A, planned_steps(), START)   # auto
        Feeder(session).feed(0.2)
        self.assertFalse(session.start_manual_log())
        session, _feeder = self.manual_session()
        self.assertFalse(session.start_manual_log())   # no live data yet

    def test_log_point_waits_for_tube_swap(self) -> None:
        session, feeder = self.manual_session()
        for _ in range(4):
            feeder.feed(0.2)
            self.assertTrue(session.start_manual_log())
            self.assertTrue(feeder.feed(CAPTURE_HOLD_SECONDS + 0.2))
        self.assertIsNotNone(session.waiting_gate)
        self.assertFalse(session.start_manual_log())
        session.override_gate()
        self.assertTrue(session.start_manual_log())

    def test_switching_mode_cancels_a_recording(self) -> None:
        session, feeder = self.manual_session()
        feeder.feed(0.2)
        session.start_manual_log()
        feeder.feed(1.0)
        session.set_auto_log(True)
        self.assertFalse(session.is_manual_recording)
        self.assertEqual(session.hold_seconds, 0.0)
        # Back in auto mode the normal settle + hold applies.
        self.assertTrue(feeder.hold_on_target())


class SwapGateTests(unittest.TestCase):
    def run_first_four_steps(self) -> tuple[RunSession, Feeder]:
        session = RunSession("B1", P_A, planned_steps(), START)
        feeder = Feeder(session)
        for _ in range(4):
            self.assertTrue(feeder.hold_on_target())
        return session, feeder

    def test_absolute_steps_wait_for_one_volt_jump(self) -> None:
        session, feeder = self.run_first_four_steps()
        gate = session.waiting_gate
        self.assertIsNotNone(gate)
        self.assertEqual(gate.sensor, ABSOLUTE)
        self.assertEqual(gate.status, GATE_WAITING)

        # Absolute sensor still at ambient, even if its voltage is "on target": no capture.
        feeder.abs_v = 5.5   # 0.44 V change: not enough
        self.assertFalse(feeder.feed(5.0))
        self.assertEqual(session.current_index, 4)
        self.assertEqual(gate.status, GATE_WAITING)

        feeder.abs_v = 8.2   # tube moved: > 1 V change
        feeder.feed(0.2)
        self.assertEqual(gate.status, GATE_DETECTED)
        self.assertIsNone(session.waiting_gate)
        self.assertTrue(feeder.hold_on_target())   # PR 1.68
        self.assertTrue(feeder.hold_on_target())   # PR 1.8

        # Back to the differential sensor for the repeat 1.4.
        gate = session.waiting_gate
        self.assertEqual(gate.sensor, DIFFERENTIAL)
        feeder.diff_v = 4.0  # from ~9.7 V at PR 1.6 ... any >= 1 V change
        feeder.feed(0.2)
        self.assertEqual(gate.status, GATE_DETECTED)
        self.assertTrue(feeder.hold_on_target())
        self.assertTrue(session.is_complete)

    def test_manual_override(self) -> None:
        session, feeder = self.run_first_four_steps()
        gate = session.waiting_gate
        session.override_gate()
        self.assertEqual(gate.status, GATE_OVERRIDDEN)
        self.assertIsNone(session.waiting_gate)
        self.assertTrue(feeder.hold_on_target())
        self.assertEqual(session.current_index, 5)


class ResultsTests(unittest.TestCase):
    def finished_session(self) -> RunSession:
        session = RunSession("Blade 7/A", P_A, planned_steps(), datetime(2026, 11, 28, 14, 5, 9))
        feeder = Feeder(session)
        for step_index in range(7):
            if session.waiting_gate is not None:
                session.override_gate()
            feeder.hold_on_target(flow=100.0 + step_index)
        self.assertTrue(session.is_complete)
        return session

    def test_columns_only_for_the_active_sensor(self) -> None:
        result = result_from_session(self.finished_session())
        for row in result.rows:
            if row.pressure_ratio in (1.68, 1.8):
                self.assertIsNotNone(row.absolute_voltage_v)
                self.assertIsNone(row.differential_voltage_v)
            else:
                self.assertIsNone(row.absolute_voltage_v)
                self.assertIsNotNone(row.differential_voltage_v)

    def test_tsv_for_excel(self) -> None:
        tsv = to_tsv(result_from_session(self.finished_session()))
        lines = tsv.split("\r\n")
        self.assertEqual(lines[0], "Blade ID\tBlade 7/A")
        self.assertEqual(lines[1], "p_a [mbar]\t1013.25")
        self.assertTrue(
            lines[4].startswith("Step\tTarget PR\tp_a [mbar]\tAbsolute Pressure Sensor Voltage")
        )
        first = lines[5].split("\t")
        self.assertEqual(first[:4], ["1", "1.1", "1013.25", ""])
        target = planned_steps()[0].target_voltage_v
        self.assertEqual(first[4], f"{target * (1 + INSIDE):.3f}")
        self.assertEqual(first[5], "21.50")   # T1 unchanged at 2 dp
        self.assertEqual(first[7], "100.0")
        fifth = lines[9].split("\t")
        self.assertEqual(fifth[1], "1.68")
        self.assertEqual(fifth[2], "1013.25")
        self.assertEqual(fifth[4], "")

    def test_loads_csv_without_pa_column(self) -> None:
        """Files saved before the p_a column was added still open."""
        text = (
            "Blade ID,OLD\r\np_a [mbar],1000\r\nStarted,2026-11-28 10:00:00\r\n\r\n"
            "Step,Target PR,Absolute Pressure Sensor Voltage [V],"
            "Differential Pressure Sensor Voltage [V],T1 [°C],T2 [°C],Mass flow [SLPM]\r\n"
            "1,1.1,,2.4500,21.00,22.00,100.00\r\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "old.csv"
            path.write_text(text, encoding="utf-8-sig")
            loaded = load_csv(path)
        self.assertEqual(loaded.rows[0].differential_voltage_v, 2.45)
        self.assertEqual(loaded.rows[0].mass_flow_slpm, 100.0)
        self.assertIsNone(loaded.rows[0].absolute_voltage_v)

    def test_filename_and_csv_round_trip(self) -> None:
        result = result_from_session(self.finished_session())
        self.assertEqual(
            run_filename(result.blade_id, result.started_at),
            "Blade 7-A_2026-11-28_14-05-09.csv",
        )
        with tempfile.TemporaryDirectory() as directory:
            path = save_csv(result, Path(directory) / "runs")
            self.assertEqual(path.name, "Blade 7-A_2026-11-28_14-05-09.csv")
            loaded = load_csv(path)
        self.assertEqual(loaded.blade_id, result.blade_id)
        self.assertEqual(loaded.ambient_pressure_mbar, P_A)
        self.assertEqual(loaded.started_at, result.started_at)
        self.assertEqual(len(loaded.rows), 7)
        for original, reloaded in zip(result.rows, loaded.rows):
            self.assertEqual(original.step, reloaded.step)
            self.assertEqual(original.pressure_ratio, reloaded.pressure_ratio)
            self.assertEqual(original.absolute_voltage_v is None, reloaded.absolute_voltage_v is None)
            self.assertAlmostEqual(original.mass_flow_slpm, reloaded.mass_flow_slpm, places=2)

    def test_partial_run_saves_empty_rows(self) -> None:
        session = RunSession("B2", P_A, planned_steps(), datetime(2026, 11, 28, 9, 0, 0))
        Feeder(session).hold_on_target()
        result = result_from_session(session)
        with tempfile.TemporaryDirectory() as directory:
            loaded = load_csv(save_csv(result, Path(directory)))
        self.assertIsNotNone(loaded.rows[0].mass_flow_slpm)
        self.assertIsNone(loaded.rows[1].mass_flow_slpm)
        self.assertIsNone(loaded.rows[1].temperature_1_c)


    def test_run_without_flow_meter_writes_dashes(self) -> None:
        """No flow meter: the run still logs and saves, with '-' for mass flow."""
        session = RunSession("NoFlow", P_A, planned_steps(), datetime(2026, 12, 1, 9, 0, 0))
        feeder = Feeder(session)
        self.assertTrue(feeder.hold_on_target(flow=None))   # step 1 logged
        result = result_from_session(session)
        lines = to_tsv(result).split('\r\n')
        first = lines[5].split('\t')
        second = lines[6].split('\t')
        self.assertNotEqual(first[4], "")        # differential voltage logged
        self.assertEqual(first[5], "21.50")      # T1 still recorded
        self.assertEqual(first[7], "-")          # mass flow not connected
        self.assertEqual(second[4:], ["", "", "", ""])   # step 2 not logged: blank
        with tempfile.TemporaryDirectory() as directory:
            loaded = load_csv(save_csv(result, Path(directory)))
        self.assertTrue(loaded.rows[0].logged)
        self.assertIsNone(loaded.rows[0].mass_flow_slpm)
        self.assertFalse(loaded.rows[1].logged)

if __name__ == "__main__":
    unittest.main()

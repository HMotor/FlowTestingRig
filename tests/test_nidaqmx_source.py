"""Hardware-free tests for NI task/channel routing (NI tasks replaced by mocks)."""

import unittest
from unittest.mock import Mock, patch

from nidaqmx.constants import SampleTimingType

from acquisition.nidaqmx_source import NidaqmxDataSource, run_connection_test

CONFIGURATION = {
    "differential_pressure": {"task_name": "DiffPressure_5005", "channel": "Voltage"},
    "absolute_pressure": {"task_name": "AbsPressure_Module9_01", "channel": "Voltage"},
    "thermocouple_1": {"task_name": "Temperatures", "channel": "Temperature_0"},
    "thermocouple_2": {"task_name": "Temperatures", "channel": "Temperature_1"},
    "mass_flow_meter": {"task_name": "DiffPressure_5005", "channel": "Voltage_0"},
}


def make_tasks() -> dict[str, Mock]:
    """Mock tasks shaped like the rig's NI MAX tasks."""
    buffered = Mock(samp_timing_type=SampleTimingType.SAMPLE_CLOCK)
    on_demand = Mock(samp_timing_type=SampleTimingType.ON_DEMAND)
    return {
        "DiffPressure_5005": Mock(
            channel_names=["Voltage", "Voltage_0"],
            timing=buffered,
            read=Mock(return_value=[[1.0, 1.2], [0.4, 0.6]]),
        ),
        "AbsPressure_Module9_01": Mock(
            channel_names=["Voltage"],
            timing=buffered,
            read=Mock(return_value=[5.0, 5.2]),
        ),
        "Temperatures": Mock(
            channel_names=["Temperature_0", "Temperature_1"],
            timing=on_demand,
            read=Mock(return_value=[[23.1], [24.2]]),
        ),
    }


def patched_persisted_task(tasks: dict[str, Mock]):
    persisted_task = patch("acquisition.nidaqmx_source.PersistedTask").start()
    persisted_task.side_effect = lambda name: Mock(load=Mock(return_value=tasks[name]))
    return persisted_task


class NidaqmxSourceTests(unittest.TestCase):
    def tearDown(self) -> None:
        patch.stopall()

    def test_reads_each_task_once_and_maps_channels(self) -> None:
        tasks = make_tasks()
        persisted_task = patched_persisted_task(tasks)
        source = NidaqmxDataSource(CONFIGURATION)
        sample = source.read_sample()
        source.close()

        # Buffered tasks report the mean of the samples read in the poll.
        self.assertAlmostEqual(sample.differential_voltage_v, 1.1)
        self.assertAlmostEqual(sample.mass_flow_voltage_v, 0.5)
        self.assertAlmostEqual(sample.absolute_voltage_v, 5.1)
        # On-demand tasks report the latest value from the reader thread.
        self.assertAlmostEqual(sample.temperature_1_c, 23.1)
        self.assertAlmostEqual(sample.temperature_2_c, 24.2)
        self.assertIsNotNone(sample.timestamp.tzinfo)
        self.assertEqual(persisted_task.call_count, 3)
        for task in tasks.values():
            task.start.assert_called_once()
            task.close.assert_called_once()

    def test_missing_task_name_fails_before_reading(self) -> None:
        source = NidaqmxDataSource({})
        with self.assertRaisesRegex(ValueError, "No NI MAX task configured"):
            source.read_sample()

    def test_connection_test_reports_every_role(self) -> None:
        tasks = make_tasks()
        patched_persisted_task(tasks)
        patch(
            "acquisition.nidaqmx_source.list_devices", return_value=["PXI1Slot2 (PXIe-6368)"]
        ).start()
        configuration = dict(CONFIGURATION)
        configuration["absolute_pressure"] = {
            "task_name": "AbsPressure_Module9_01",
            "channel": "Nope",
        }

        results = run_connection_test(configuration)

        self.assertEqual(results["devices"], "PXI1Slot2 (PXIe-6368)")
        self.assertIn("Voltage = 1.1", results["differential_pressure"])
        self.assertIn("Voltage_0 = 0.5", results["mass_flow_meter"])
        self.assertIn("Temperature_1 = 24.2", results["thermocouple_2"])
        self.assertTrue(results["absolute_pressure"].startswith("Failed"))
        for task in tasks.values():
            task.close.assert_called_once()


class OptionalInputTests(unittest.TestCase):
    """T1, T2 and mass flow may be missing; the pressures may not."""

    def tearDown(self) -> None:
        patch.stopall()

    def test_missing_flow_channel_still_reads_pressures(self) -> None:
        tasks = make_tasks()
        # The differential task has no Voltage_0 channel at all.
        tasks["DiffPressure_5005"].channel_names = ["Voltage"]
        tasks["DiffPressure_5005"].read = Mock(return_value=[1.0, 1.2])
        patched_persisted_task(tasks)
        source = NidaqmxDataSource(CONFIGURATION)
        sample = source.read_sample()
        source.close()

        self.assertAlmostEqual(sample.differential_voltage_v, 1.1)
        self.assertAlmostEqual(sample.absolute_voltage_v, 5.1)
        self.assertAlmostEqual(sample.temperature_1_c, 23.1)
        self.assertIsNone(sample.mass_flow_voltage_v)
        self.assertIn("Voltage_0", source.not_connected["mass_flow_meter"])

    def test_optional_task_that_will_not_load(self) -> None:
        tasks = make_tasks()
        del tasks["Temperatures"]
        persisted_task = patch("acquisition.nidaqmx_source.PersistedTask").start()

        def load(name):
            if name not in tasks:
                raise RuntimeError("task not found in NI MAX")
            return Mock(load=Mock(return_value=tasks[name]))

        persisted_task.side_effect = load
        source = NidaqmxDataSource(CONFIGURATION)
        sample = source.read_sample()
        source.close()

        self.assertIsNone(sample.temperature_1_c)
        self.assertIsNone(sample.temperature_2_c)
        self.assertAlmostEqual(sample.mass_flow_voltage_v, 0.5)
        self.assertIn("Temperatures", source.not_connected["thermocouple_1"])

    def test_optional_task_failing_while_running_is_dropped(self) -> None:
        tasks = make_tasks()
        tasks["Temperatures"].read = Mock(side_effect=RuntimeError("card removed"))
        patched_persisted_task(tasks)
        source = NidaqmxDataSource(CONFIGURATION)
        first = source.read_sample()
        second = source.read_sample()
        source.close()

        for sample in (first, second):
            self.assertIsNone(sample.temperature_1_c)
            self.assertAlmostEqual(sample.differential_voltage_v, 1.1)
        self.assertIn("card removed", source.not_connected["thermocouple_2"])
        tasks["Temperatures"].close.assert_called_once()

    def test_blank_flow_task_name_is_not_connected(self) -> None:
        tasks = make_tasks()
        patched_persisted_task(tasks)
        configuration = dict(CONFIGURATION)
        configuration["mass_flow_meter"] = {"task_name": "", "channel": ""}
        source = NidaqmxDataSource(configuration)
        sample = source.read_sample()
        source.close()
        self.assertIsNone(sample.mass_flow_voltage_v)
        self.assertAlmostEqual(sample.differential_voltage_v, 1.1)

    def test_missing_pressure_channel_still_stops(self) -> None:
        tasks = make_tasks()
        patched_persisted_task(tasks)
        configuration = dict(CONFIGURATION)
        configuration["absolute_pressure"] = {
            "task_name": "AbsPressure_Module9_01",
            "channel": "Nope",
        }
        source = NidaqmxDataSource(configuration)
        with self.assertRaisesRegex(ValueError, "Nope"):
            source.read_sample()
        # Tasks opened before the failure are released; later ones never opened.
        tasks["DiffPressure_5005"].close.assert_called_once()
        tasks["AbsPressure_Module9_01"].close.assert_called_once()
        tasks["Temperatures"].start.assert_not_called()

    def test_connection_test_marks_optional_inputs(self) -> None:
        tasks = make_tasks()
        tasks["DiffPressure_5005"].channel_names = ["Voltage"]
        tasks["DiffPressure_5005"].read = Mock(return_value=[1.0, 1.2])
        patched_persisted_task(tasks)
        patch("acquisition.nidaqmx_source.list_devices", return_value=[]).start()
        results = run_connection_test(CONFIGURATION)
        self.assertTrue(results["mass_flow_meter"].startswith("Not connected (optional)"))
        self.assertIn("Voltage = 1.1", results["differential_pressure"])


if __name__ == "__main__":
    unittest.main()

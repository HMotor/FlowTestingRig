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


if __name__ == "__main__":
    unittest.main()

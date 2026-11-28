
"""
PressureTest.py - connection test for the PXI DAQ system.

1. Lists the NI devices Python can see.
2. Loads each NI MAX task (AbsPressure, DiffPressure, Temperatures),
   reads a batch of samples, and prints mean / min / max per channel.

Close any NI MAX test panels or running tasks first - a card can only be
used by one task at a time.
"""

import time

import numpy as np
import nidaqmx
from nidaqmx.system import System
from nidaqmx.system.storage import PersistedTask

# Task names exactly as they appear in NI MAX
TASK_NAMES = ["AbsPressure_Module9_01", "DiffPressure_5005", "Temperatures"]

SAMPLES_TO_READ = 10   # per channel
READ_TIMEOUT_S = 30    # generous, the 4353 temperature card is slow


def list_devices():
    print("=" * 60)
    print("NI devices found")
    print("=" * 60)
    devices = list(System.local().devices)
    if not devices:
        print("  (none found - check NI MAX)")
    for dev in devices:
        print(f"  {dev.name:<12} {dev.product_type}")
    print()


def test_task(task_name):
    print("=" * 60)
    print(f"Task: {task_name}")
    print("=" * 60)
    try:
        task = PersistedTask(task_name).load()
    except Exception as e:
        print(f"  Could not load task: {e}\n")
        return

    try:
        channels = task.channel_names
        print(f"  Channels: {', '.join(channels)}")
        try:
            print(f"  Sample rate: {task.timing.samp_clk_rate:g} S/s")
        except Exception:
            pass

        task.start()
        t0 = time.perf_counter()
        data = task.read(number_of_samples_per_channel=SAMPLES_TO_READ,
                         timeout=READ_TIMEOUT_S)
        elapsed = time.perf_counter() - t0
        task.stop()

        # One channel -> flat list; several -> list of lists. Make it 2D.
        data = np.atleast_2d(np.array(data, dtype=float))

        print(f"  Read {data.shape[1]} samples per channel in {elapsed:.2f} s\n")
        print(f"  {'Channel':<30}{'Mean':>14}{'Min':>14}{'Max':>14}")
        for name, row in zip(channels, data):
            print(f"  {name:<30}{row.mean():>14.5g}{row.min():>14.5g}{row.max():>14.5g}")
    except nidaqmx.DaqError as e:
        print(f"  DAQmx error {e.error_code}: {e}")
    except Exception as e:
        print(f"  Error: {e}")
    finally:
        task.close()
    print()


if __name__ == "__main__":
    list_devices()
    for name in TASK_NAMES:
        test_task(name)
    print("Done.")

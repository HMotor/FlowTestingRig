"""Load and save persistent application settings."""

import json
import os
from copy import deepcopy
from pathlib import Path
from typing import Any

from PySide6.QtCore import QStandardPaths

from run_logic.parameters import DEFAULT_PARAMETERS

DEFAULT_SETTINGS: dict[str, Any] = {
    "dark_mode": False,
    "ambient_pressure_mbar": 1013.25,
    "active_pressure_sensor": "differential",
    # Run steps: True = logged automatically on target, False = "Log point" button.
    "auto_log": True,
    # Capture, swap and display numbers (Settings > Run parameters).
    "run_parameters": DEFAULT_PARAMETERS.to_settings(),
    # Folder for run CSVs; empty means the default (see results_folder()).
    "results_folder": "",
    "daq_tasks": {
        "differential_pressure": {
            "task_name": "DiffPressure_5005",
            "channel": "Voltage",
        },
        "absolute_pressure": {
            "task_name": "AbsPressure_Module9_01",
            "channel": "Voltage",
        },
        "thermocouple_1": {
            "task_name": "Temperatures",
            "channel": "Temperature_0",
        },
        "thermocouple_2": {
            "task_name": "Temperatures",
            "channel": "Temperature_1",
        },
        "mass_flow_meter": {
            "task_name": "DiffPressure_5005",
            "channel": "Voltage_0",
        },
    },
    "calibrations": {
        "differential": {
            "sensor_label": "S/N 5005",
            "points": [
                [0, 1.0015],
                [66.5, 1.95575],
                [124, 2.7797],
                [156.6, 3.2476],
                [201.3, 3.8864],
                [296.9, 5.2566],
                [385.1, 6.5196],
                [458.6, 7.5708],
                [627, 9.9744],
            ],
            "slope": None,
            "intercept": None,
            "r_squared": None,
        },
        "absolute": {
            "sensor_label": "S/N 1012, channel 2",
            "points": [
                [199.7, 0.983],
                [396.5, 1.964],
                [597.7, 2.967],
                [730.7, 3.631],
                [889.9, 4.427],
                [1022.7, 5.0935],
                [1244.7, 6.204],
                [1427.7, 7.129],
                [1600.7, 7.999],
                [1810.2, 9.049],
                [1933.7, 9.667],
                [1999.1, 10.006],
            ],
            "slope": None,
            "intercept": None,
            "r_squared": None,
        },
        # Points are [screen SLPM, signal SLPM]. Placeholder 1:1 line until the
        # real curve is entered.
        "mass_flow": {
            "sensor_label": "",
            "points": [
                [0, 0],
                [250, 250],
                [500, 500],
                [750, 750],
                [1000, 1000],
            ],
            "slope": None,
            "intercept": None,
            "r_squared": None,
        },
    },
}

def settings_file_path() -> Path:
    """Return the application-specific JSON path in the user's app-data folder."""
    location = QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.AppDataLocation
    )
    if not location:
        raise OSError("The operating system did not provide an app-data location.")
    return Path(location) / "settings.json"


def default_results_folder() -> Path:
    """Documents\\Flow Rig Runs."""
    documents = QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.DocumentsLocation
    )
    if not documents:
        documents = str(Path.home())
    return Path(documents) / "Flow Rig Runs"


def results_folder(settings: dict[str, Any]) -> Path:
    """The folder run CSVs are saved to."""
    folder = str(settings.get("results_folder", "")).strip()
    if folder:
        return Path(folder)
    return default_results_folder()


def _merge_settings(defaults: dict[str, Any], saved: dict[str, Any]) -> dict[str, Any]:
    merged = deepcopy(defaults)
    for key, value in saved.items():
        if key not in merged:
            continue
        default_value = merged[key]
        if isinstance(default_value, dict):
            if not isinstance(value, dict):
                raise ValueError(f"Settings section {key!r} must be a JSON object.")
            merged[key] = _merge_settings(default_value, value)
        elif default_value is None:
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, (int, float))
            ):
                raise ValueError(f"Setting {key!r} must be a number or null.")
            merged[key] = value
        elif (
            isinstance(default_value, float)
            and isinstance(value, int)
            and not isinstance(value, bool)
        ):
            merged[key] = float(value)   # e.g. 3 written by hand for 3.0
        elif not isinstance(value, type(default_value)):
            raise ValueError(f"Setting {key!r} has an invalid value type.")
        else:
            merged[key] = value
    return merged


def load_settings(path: Path | None = None) -> dict[str, Any]:
    """Load saved settings, filling newly introduced keys with defaults."""
    target = path or settings_file_path()
    if not target.exists():
        return deepcopy(DEFAULT_SETTINGS)
    with target.open("r", encoding="utf-8") as settings_file:
        saved = json.load(settings_file)
    if not isinstance(saved, dict):
        raise ValueError(f"Settings file must contain a JSON object: {target}")
    return _merge_settings(DEFAULT_SETTINGS, saved)


def save_settings(settings: dict[str, Any], path: Path | None = None) -> Path:
    """Persist settings as readable JSON and return the resulting file path."""
    target = path or settings_file_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".tmp")
    try:
        with temporary.open("w", encoding="utf-8", newline="\n") as settings_file:
            json.dump(settings, settings_file, indent=2, ensure_ascii=False)
            settings_file.write("\n")
        os.replace(temporary, target)
    finally:
        if temporary.exists():
            temporary.unlink()
    return target

"""Default application settings."""

import sys
from pathlib import Path

APP_NAME = "Flow Testing Rig"
APP_ORGANIZATION = "FlowRig"
APP_VERSION = "1.0.0"   # bump for every build you hand out
WINDOW_SIZE = (1400, 900)
WINDOW_MINIMUM_SIZE = (1000, 680)

# Windows groups taskbar buttons by this ID; setting our own makes the taskbar
# show the app's icon instead of Python's.
APP_USER_MODEL_ID = f"{APP_ORGANIZATION}.FlowTestingRig"


def resource_path(relative: str) -> Path:
    """Path to a bundled file such as assets/flow_checker.ico.

    Works both when run from source and when packaged with PyInstaller, which
    unpacks bundled files into sys._MEIPASS.
    """
    base = getattr(sys, "_MEIPASS", None)
    if base is None:
        base = Path(__file__).resolve().parent.parent   # the project folder
    return Path(base) / relative


ICON_PATH = resource_path("assets/flow_checker.ico")

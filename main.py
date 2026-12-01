"""Application entry point for the flow-testing rig."""
# To build,use: .\.venv\Scripts\pyinstaller.exe --name FlowRig --windowed --icon assets\flow_checker.ico --add-data "assets;assets" --recursive-copy-metadata nidaqmx --noconfirm main.py
import sys

from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import QApplication

from acquisition.nidaqmx_source import NidaqmxDataSource
from config.app_config import (
    APP_NAME,
    APP_ORGANIZATION,
    APP_USER_MODEL_ID,
    APP_VERSION,
    ICON_PATH,
)
from config.settings import load_settings
from ui.main_window import MainWindow


def set_windows_taskbar_id() -> None:
    """Let the taskbar show our icon rather than python.exe's."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except (AttributeError, OSError):
        pass   # cosmetic only


def main() -> int:
    set_windows_taskbar_id()
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_ORGANIZATION)
    app.setApplicationVersion(APP_VERSION)
    # One icon for every window: title bars, the Fine adjuster, dialogs, taskbar.
    if ICON_PATH.is_file():
        app.setWindowIcon(QIcon(str(ICON_PATH)))
    app.setFont(QFont("Segoe UI", 14))

    settings = load_settings()
    data_source = NidaqmxDataSource(settings.get("daq_tasks", {}))
    window = MainWindow(data_source, settings)
    app.aboutToQuit.connect(window.shutdown)
    window.show()

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

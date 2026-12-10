"""Smoke test of the built app: `briefcase run --test` runs this module in place of the app."""

import sys
import tempfile
import time
import traceback
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
LICENSES = (
    "LICENSE",
    "amcrest_downloader_gui/THIRD_PARTY_NOTICES.txt",
    "amcrest_downloader_gui/GPL-3.0.txt",
    "amcrest_downloader_gui/LGPL-3.0.txt",
)


def _check_licenses() -> None:
    missing = [name for name in LICENSES if not (APP / name).is_file()]
    if missing:
        raise RuntimeError(f"Missing from the app: {', '.join(missing)}")


def _check_window() -> None:
    from PySide6.QtCore import QSettings
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    from amcrest_downloader.gui.app import icon_path
    from amcrest_downloader.gui.window import Window

    app = QApplication(sys.argv)
    if not QIcon(str(icon_path())).availableSizes():
        raise RuntimeError(f"Could not load {icon_path().name}")
    with tempfile.TemporaryDirectory() as temp_dir:
        settings = QSettings(str(Path(temp_dir) / "settings.ini"), QSettings.Format.IniFormat)
        window = Window(settings)
        try:
            window.show()
            app.processEvents()
            if not window.isVisible():
                raise RuntimeError("The window did not show")
        finally:
            # Qt aborts if the window's worker thread is still running at exit.
            window.close()


def main() -> int:
    try:
        _check_licenses()
        _check_window()
        status = 0
    except Exception:
        traceback.print_exc()
        status = 1
    # Briefcase reads the result from this line.
    print(f">>>>>>>>>> EXIT {status} <<<<<<<<<<", flush=True)
    # On macOS, Briefcase looks for the process and reads its log only while it runs.
    time.sleep(2)
    return status


if __name__ == "__main__":
    sys.exit(main())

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


def _check_versions() -> None:
    """The Python support package sets these, so a new one can leave the notices stale."""
    import sqlite3
    import ssl

    from compression import zstd

    bundled = (
        f"OpenSSL {ssl.OPENSSL_VERSION.split()[1]}",
        f"SQLite {sqlite3.sqlite_version}",
        f"Zstandard {zstd.zstd_version}",
    )
    notices = (APP / "amcrest_downloader_gui" / "THIRD_PARTY_NOTICES.txt").read_text("utf-8")
    unnamed = [name for name in bundled if name not in notices]
    if unnamed:
        raise RuntimeError(f"Not in the notices: {', '.join(unnamed)}")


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
    # PySide6 reports an exception in a Qt callback here and carries on.
    callback_errors = []

    def record(*error) -> None:
        callback_errors.append(error)
        sys.__excepthook__(*error)

    sys.excepthook = record
    try:
        _check_licenses()
        _check_versions()
        _check_window()
        status = int(bool(callback_errors))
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

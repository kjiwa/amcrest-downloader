import ctypes
import importlib.util
import sys

MISSING_EXTRA = "The desktop app needs the gui extra: pipx install 'amcrest-downloader[gui]'"


def main() -> int:
    if importlib.util.find_spec("PySide6") is None:
        _report_missing_extra()
        return 1
    return _run()


def _report_missing_extra() -> None:
    # A Windows gui-script has no console, so sys.stderr is None.
    if sys.stderr is None:
        error_icon = 0x10
        ctypes.windll.user32.MessageBoxW(None, MISSING_EXTRA, "Amcrest Downloader", error_icon)
    else:
        print(MISSING_EXTRA, file=sys.stderr)


def _run() -> int:
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication

    from amcrest_downloader.gui.window import Window

    app = QApplication(sys.argv)
    app.setOrganizationName("amcrest-downloader")
    app.setApplicationName("amcrest-downloader")
    window = Window(QSettings())
    window.show()
    return app.exec()

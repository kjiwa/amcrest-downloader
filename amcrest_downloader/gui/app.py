import importlib.util
import sys

MISSING_EXTRA = "The desktop app needs the gui extra: pipx install 'amcrest-downloader[gui]'"


def main() -> int:
    if importlib.util.find_spec("PySide6") is None:
        print(MISSING_EXTRA, file=sys.stderr)
        return 1
    return _run()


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

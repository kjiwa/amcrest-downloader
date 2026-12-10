"""Write assets/gui.png: the desktop app after a download from the mock camera."""

import contextlib
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QDateTime, QSettings, QTimeZone
from PySide6.QtGui import QImage, QPalette
from PySide6.QtWidgets import QApplication

from amcrest_downloader.gui.cameras import Camera, write_cameras
from amcrest_downloader.gui.window import Window

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "assets" / "gui.png"
TIMEOUT_SECONDS = 30


@contextlib.contextmanager
def _mock_camera() -> Iterator[int]:
    command = [sys.executable, str(ROOT / "demo" / "mock_camera.py"), "0"]
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as process:
        try:
            port = process.stdout.readline().strip()
            if not port:
                raise SystemExit("The mock camera exited before it was ready.")
            yield int(port)
        finally:
            process.terminate()


def _date_time(hour: int, minute: int) -> QDateTime:
    moment = datetime(2026, 9, 9, hour, minute)
    return QDateTime(moment.date(), moment.time(), QTimeZone.utc())


def _saved_cameras(port: int) -> dict[str, Camera]:
    return {
        "Front door": Camera(f"127.0.0.1:{port}", "admin", False, True, 0),
        "Garage": Camera("192.168.1.109", "admin", False, True, 0),
    }


def _fill_form(window: Window, port: int) -> None:
    form = window.form
    form.host.setText(f"127.0.0.1:{port}")
    form.username.setText("admin")
    form.password.setText("secret")
    form.start.setDateTime(_date_time(8, 0))
    form.end.setDateTime(_date_time(8, 30))
    # Relative, so the image does not show where the script ran.
    form.folder.setText("Downloads")


def _wait_for(state: str, reached: Callable[[], bool], window: Window) -> None:
    deadline = time.monotonic() + TIMEOUT_SECONDS
    while not reached():
        if time.monotonic() > deadline:
            message = window.status.message.text().replace("\u2026", "...")
            raise SystemExit(f"Timed out waiting for {state}. Status: {message}")
        QApplication.processEvents()
        time.sleep(0.01)


def _download(window: Window) -> None:
    window.find_button.click()
    _wait_for("recordings", window.download_button.isEnabled, window)
    window.download_button.click()
    _wait_for("the saved file", lambda: window.status.message.text().startswith("Saved"), window)


def _settle(window: Window) -> None:
    # Hiding the progress bar relays out over more than one pass of the event loop.
    _wait_for("the status row", lambda: not window.status.progress_bar.isVisible(), window)
    for _ in range(10):
        QApplication.processEvents()
        time.sleep(0.01)


def _save_screenshot(window: Window) -> None:
    _settle(window)
    image = QImage(window.size(), QImage.Format.Format_RGB32)
    image.fill(window.palette().color(QPalette.ColorRole.Window))
    window.render(image)
    if not image.save(str(OUTPUT)):
        raise SystemExit(f"Could not write {OUTPUT}")


def main() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication(sys.argv)
    with tempfile.TemporaryDirectory(prefix="amcrest-") as temp_dir, _mock_camera() as port:
        settings = QSettings(str(Path(temp_dir) / "settings.ini"), QSettings.Format.IniFormat)
        write_cameras(settings, _saved_cameras(port))
        window = Window(settings)
        window.show()
        try:
            _fill_form(window, port)
            with contextlib.chdir(temp_dir):
                _download(window)
            _save_screenshot(window)
        finally:
            window.close()
    app.quit()
    print(f"Wrote {OUTPUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()

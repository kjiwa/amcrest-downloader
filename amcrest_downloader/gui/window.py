from pathlib import Path

from PySide6.QtCore import QSettings, QThread, QUrl, Signal
from PySide6.QtGui import QCloseEvent, QDesktopServices
from PySide6.QtWidgets import QHBoxLayout, QMainWindow, QPushButton, QVBoxLayout, QWidget

from amcrest_downloader.gui.form import Form, Request
from amcrest_downloader.gui.results import Results
from amcrest_downloader.gui.status import Status
from amcrest_downloader.gui.worker import Worker

START_HINT = "Enter the camera details and time range, then select Find recordings."
FOUND_HINT = "Select Download and merge to save these recordings."


class Window(QMainWindow):
    search_requested = Signal(object)
    download_requested = Signal(object, list)

    def __init__(self, settings: QSettings):
        super().__init__()
        self.setWindowTitle("Amcrest Downloader")
        self._settings = settings
        self._recordings = []
        self._request: Request | None = None
        self._last_action = self._find
        self._folder: Path | None = None
        self._kept_segments: Path | None = None
        self._warning = ""

        self._build_layout()
        self.form.load(settings)
        self._start_worker()
        self._connect_actions()
        self.status.hint(START_HINT)

    def _build_layout(self) -> None:
        self.form = Form()
        self.results = Results()
        self.status = Status()

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.addWidget(self.form)
        layout.addLayout(self._action_row())
        layout.addWidget(self.results, stretch=1)
        layout.addWidget(self.status)
        self.setCentralWidget(central)

    def _action_row(self) -> QHBoxLayout:
        self.find_button = QPushButton("Find recordings")
        self.find_button.setDefault(True)
        self.download_button = QPushButton("Download and merge")
        self.download_button.setEnabled(False)

        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(self.find_button)
        row.addWidget(self.download_button)
        return row

    def _start_worker(self) -> None:
        self._thread = QThread(self)
        self._worker = Worker()
        self._worker.moveToThread(self._thread)
        self.search_requested.connect(self._worker.search)
        self.download_requested.connect(self._worker.download)
        self._connect_worker()
        self._thread.start()

    def _connect_worker(self) -> None:
        self._worker.searching.connect(self._on_busy)
        self._worker.found.connect(self._on_found)
        self._worker.downloading.connect(self._on_downloading)
        self._worker.progress.connect(self._on_progress)
        self._worker.downloaded.connect(self._on_downloaded)
        self._worker.merging.connect(self._on_busy)
        self._worker.finished.connect(self._on_finished)
        self._worker.merge_failed.connect(self._on_merge_failed)
        self._worker.failed.connect(self._on_failed)
        self._worker.cancelled.connect(self._on_cancelled)

    def _connect_actions(self) -> None:
        self.find_button.clicked.connect(self._find)
        self.download_button.clicked.connect(self._download)
        # QPushButton.setDefault only reacts to Return inside a QDialog.
        for field in (self.form.host, self.form.username, self.form.password):
            field.returnPressed.connect(self.find_button.click)
        self.form.search_inputs_changed.connect(self._on_search_inputs_changed)
        self.status.cancel_button.clicked.connect(self._cancel)
        self.status.retry_button.clicked.connect(self._retry)
        self.status.open_button.clicked.connect(self._open_folder)

    def _find(self) -> None:
        self._last_action = self._find
        request = self._read_form()
        if request is None:
            return
        self._clear_results()
        self._start(request)
        self.status.busy("")
        self.search_requested.emit(request)

    def _download(self) -> None:
        self._last_action = self._download
        request = self._read_form()
        if request is None:
            return
        self._start(request)
        self.status.busy("")
        self.download_requested.emit(request, self._recordings)

    def _read_form(self) -> Request | None:
        try:
            request = self.form.request()
        except ValueError as e:
            self.status.error(str(e))
            return None
        self.form.save(self._settings)
        return request

    def _start(self, request: Request) -> None:
        self._request = request
        self._warning = ""
        self._kept_segments = None
        self._worker.reset()
        self._set_running(True)

    def _set_running(self, running: bool) -> None:
        self.form.setEnabled(not running)
        self.find_button.setEnabled(not running)
        self.download_button.setEnabled(not running and bool(self._recordings))

    def _clear_results(self) -> None:
        self._recordings = []
        self._last_action = self._find
        self.results.clear()
        self.download_button.setEnabled(False)

    def _on_search_inputs_changed(self) -> None:
        had_recordings = bool(self._recordings)
        self._clear_results()
        if had_recordings:
            self.status.hint(START_HINT)

    def _cancel(self) -> None:
        self._worker.cancel()
        self.status.cancelling()

    def _retry(self) -> None:
        self._last_action()

    def _open_folder(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._folder)))

    def _on_busy(self, text: str) -> None:
        self.status.busy(text)

    def _on_found(self, recordings: list) -> None:
        self._recordings = recordings
        self._set_running(False)
        if recordings:
            self.results.populate(recordings)
            self.status.hint(FOUND_HINT)
        else:
            self.status.empty(*self._request.time_range.to_amcrest_format())

    def _on_downloading(self, total: int) -> None:
        self.status.downloading(0, total)

    def _on_progress(self, completed: int, total: int) -> None:
        self.status.downloading(completed, total)

    def _on_downloaded(self, count: int, total: int) -> None:
        if not count:
            self._set_running(False)
            self.status.error("No files were downloaded successfully.")
        elif count < total:
            self._warning = f"Only {count} of {total} segments downloaded."

    def _on_finished(self, output_file: str) -> None:
        path = Path(output_file)
        self._folder = path.parent
        self._set_running(False)
        self.status.saved(path, self._warning)
        self.form.update_output_caption()

    def _on_merge_failed(self, work_dir: str) -> None:
        self._kept_segments = self._folder = Path(work_dir)
        self._set_running(False)
        self.status.merge_failed(self._kept_segments)

    # A merge that raises emits merge_failed first, then failed or cancelled.
    def _on_failed(self, message: str) -> None:
        self._set_running(False)
        if self._kept_segments:
            self.status.merge_failed(self._kept_segments, message)
        else:
            self.status.error(message)

    def _on_cancelled(self) -> None:
        self._set_running(False)
        self.status.cancelled(self._kept_segments)

    def closeEvent(self, event: QCloseEvent) -> None:
        self.form.save(self._settings)
        self._worker.cancel()
        self._thread.quit()
        # The wait lasts until the current camera request returns.
        self.hide()
        self._thread.wait()
        super().closeEvent(event)

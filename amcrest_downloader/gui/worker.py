import logging
import threading
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot

from amcrest_downloader import job
from amcrest_downloader.api import AmcrestClient, Cancelled
from amcrest_downloader.downloader import RecordingDownloader
from amcrest_downloader.gui.form import Request
from amcrest_downloader.models import Recording
from amcrest_downloader.units import format_count

_logger = logging.getLogger(__name__)


class Worker(QObject):
    searching = Signal(str)
    found = Signal(list)
    downloading = Signal(int)
    progress = Signal(int, int)
    downloaded = Signal(int, int)
    merging = Signal(str)
    finished = Signal(str)
    merge_failed = Signal(str)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self):
        super().__init__()
        self._cancel = threading.Event()

    def reset(self) -> None:
        """Call before queuing an action, so that an early cancel() is not lost."""
        self._cancel.clear()

    def cancel(self) -> None:
        self._cancel.set()

    @Slot(object)
    def search(self, request: Request) -> None:
        self._run(request, lambda client: self._search(client, request))

    @Slot(object, list)
    def download(self, request: Request, recordings: list[Recording]) -> None:
        self._run(request, lambda client: self._download(client, request, recordings))

    def _run(self, request: Request, action: Callable[[AmcrestClient], None]) -> None:
        try:
            with self._open_client(request) as client:
                action(client)
        except Cancelled:
            self.cancelled.emit()
        except Exception as e:
            _logger.exception("Camera request failed")
            self.failed.emit(str(e))

    def _open_client(self, request: Request) -> AmcrestClient:
        return AmcrestClient(
            host=request.host,
            username=request.username,
            password=request.password,
            ssl=request.ssl,
            verify_ssl=request.verify_ssl,
            max_connections=RecordingDownloader.DEFAULT_MAX_CONCURRENT,
        )

    def _search(self, client: AmcrestClient, request: Request) -> None:
        time_range = job.to_camera_range(client, request.time_range)
        job.search(client, time_range, request.channel, _SignalReporter(self, self._cancel))

    def _download(
        self, client: AmcrestClient, request: Request, recordings: list[Recording]
    ) -> None:
        name = job.default_output_name(request.time_range, request.output_format)
        job.download_and_merge(
            client,
            recordings,
            output_file=job.unused_path(request.output_dir / name),
            output_format=request.output_format,
            output_dir=request.output_dir,
            keep_files=request.keep_files,
            max_concurrent=RecordingDownloader.DEFAULT_MAX_CONCURRENT,
            reporter=_SignalReporter(self, self._cancel),
            cancel=self._cancel,
        )


class _SignalReporter:
    """A job.Reporter that emits the worker's signals."""

    def __init__(self, worker: Worker, cancel: threading.Event):
        self._worker = worker
        self._cancel = cancel

    def searching(self, channel: int, start: str, end: str) -> None:
        self._worker.searching.emit(f"Searching channel {channel} between {start} and {end}...")

    def found(self, recordings: list[Recording]) -> None:
        # A search cannot be interrupted, so a cancel takes effect when it returns.
        if self._cancel.is_set():
            raise Cancelled("Search cancelled")
        self._worker.found.emit(recordings)

    def downloading(self, total: int) -> None:
        self._worker.downloading.emit(total)

    def progress(self, completed: int, total: int) -> None:
        self._worker.progress.emit(completed, total)

    def downloaded(self, count: int, total: int) -> None:
        self._worker.downloaded.emit(count, total)

    def merging(self, count: int, output_file: Path) -> None:
        segments = format_count(count, "segment")
        self._worker.merging.emit(f"Merging {segments} into {output_file.name}...")

    def finished(self, output_file: Path) -> None:
        self._worker.finished.emit(str(output_file))

    def merge_failed(self, work_dir: Path) -> None:
        self._worker.merge_failed.emit(str(work_dir))

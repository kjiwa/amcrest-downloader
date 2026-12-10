import itertools
import logging
import shutil
import threading
from pathlib import Path
from typing import Protocol

from amcrest_downloader.api import AmcrestClient
from amcrest_downloader.downloader import RecordingDownloader
from amcrest_downloader.merger import VideoMerger
from amcrest_downloader.models import Recording, TimeRange

_logger = logging.getLogger(__name__)


class Reporter(Protocol):
    def searching(self, channel: int, start: str, end: str) -> None: ...

    def found(self, recordings: list[Recording]) -> None: ...

    def downloading(self, total: int) -> None: ...

    def progress(self, completed: int, total: int) -> None: ...

    def downloaded(self, count: int, total: int) -> None: ...

    def merging(self, count: int, output_file: Path) -> None: ...

    def finished(self, output_file: Path) -> None: ...

    def merge_failed(self, work_dir: Path) -> None: ...


def default_output_name(time_range: TimeRange, output_format: str) -> str:
    timestamp = time_range.start.strftime("%Y%m%d_%H%M%S")
    return f"merged_{timestamp}.{output_format}"


def work_dir(output_dir: Path) -> Path:
    return output_dir / ".amcrest_download"


def unused_path(path: Path) -> Path:
    """Return path, or else its first numbered variant, that does not exist."""
    if not path.exists():
        return path
    numbered = (path.with_stem(f"{path.stem}_{number}") for number in itertools.count(2))
    return next(candidate for candidate in numbered if not candidate.exists())


def cleanup(work_dir: Path, keep_files: bool) -> None:
    if not keep_files:
        _logger.debug(f"Cleaning up work directory: {work_dir}")
        shutil.rmtree(work_dir, ignore_errors=True)


def to_camera_range(client: AmcrestClient, time_range: TimeRange) -> TimeRange:
    if time_range.start.tzinfo is None:
        return time_range
    offset = client.utc_offset()
    _logger.info(f"Camera UTC offset: {offset}")
    return time_range.to_camera_local(offset)


def search(
    client: AmcrestClient, time_range: TimeRange, channel: int, reporter: Reporter
) -> list[Recording]:
    start_str, end_str = time_range.to_amcrest_format()
    _logger.info(f"Searching for recordings: channel={channel}, start={start_str}, end={end_str}")
    reporter.searching(channel, start_str, end_str)

    recordings = client.find_recordings(time_range, channel)
    reporter.found(recordings)
    return recordings


def download_and_merge(
    client: AmcrestClient,
    recordings: list[Recording],
    *,
    output_file: Path,
    output_format: str,
    output_dir: Path,
    keep_files: bool,
    max_concurrent: int,
    reporter: Reporter,
    cancel: threading.Event | None = None,
) -> bool:
    """Return True only when every segment downloaded and the merge succeeded."""
    # An earlier run's kept segments must survive this run's cleanup.
    segments_dir = unused_path(work_dir(output_dir))
    removable = True
    try:
        downloaded_files = _download(
            client, recordings, segments_dir, max_concurrent, reporter, cancel
        )
        if not downloaded_files:
            return False

        removable = False
        if not _merge(downloaded_files, output_file, output_format, reporter, cancel):
            return False
        removable = True
        reporter.finished(output_file)
        return len(downloaded_files) == len(recordings)
    finally:
        if removable:
            cleanup(segments_dir, keep_files)
        else:
            reporter.merge_failed(segments_dir)


def _download(
    client: AmcrestClient,
    recordings: list[Recording],
    segments_dir: Path,
    max_concurrent: int,
    reporter: Reporter,
    cancel: threading.Event | None,
) -> list[Path]:
    downloader = RecordingDownloader(client, max_concurrent=max_concurrent)

    _logger.info(
        f"Starting download: {len(recordings)} recordings, max_concurrent={max_concurrent}"
    )
    reporter.downloading(len(recordings))
    downloaded_files = downloader.download_all(
        recordings, segments_dir, progress_callback=reporter.progress, cancel=cancel
    )
    reporter.downloaded(len(downloaded_files), len(recordings))
    return downloaded_files


def _merge(
    downloaded_files: list[Path],
    output_file: Path,
    output_format: str,
    reporter: Reporter,
    cancel: threading.Event | None,
) -> bool:
    _logger.info(f"Starting merge: {len(downloaded_files)} files -> {output_file}")
    reporter.merging(len(downloaded_files), output_file)

    merger = VideoMerger(output_format)
    return merger.merge(downloaded_files, output_file, cancel)

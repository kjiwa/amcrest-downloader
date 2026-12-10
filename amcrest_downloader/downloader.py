import logging
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from amcrest_downloader.api import AmcrestAuthError, AmcrestClient, Cancelled
from amcrest_downloader.models import Recording


class RecordingDownloader:
    DEFAULT_MAX_CONCURRENT = 4
    DEFAULT_MAX_RETRIES = 3
    DEFAULT_BACKOFF_BASE = 1.0

    def __init__(
        self,
        client: AmcrestClient,
        max_concurrent: int = DEFAULT_MAX_CONCURRENT,
        max_retries: int = DEFAULT_MAX_RETRIES,
        backoff_base: float = DEFAULT_BACKOFF_BASE,
    ):
        self._client = client
        self._max_concurrent = max_concurrent
        self._max_retries = max_retries
        self._backoff_base = backoff_base
        self._logger = logging.getLogger(__name__)

    def download_all(
        self,
        recordings: list[Recording],
        output_dir: Path,
        progress_callback: Callable[[int, int], None] | None = None,
        cancel: threading.Event | None = None,
    ) -> list[Path]:
        if not recordings:
            return []

        sorted_recs = sorted(recordings)
        self._logger.info(f"Starting download of {len(sorted_recs)} recordings to {output_dir}")
        self._prepare_output_dir(output_dir)
        if cancel is None:
            cancel = threading.Event()

        executor = ThreadPoolExecutor(max_workers=self._max_concurrent)
        try:
            futures = self._submit_download_tasks(sorted_recs, output_dir, executor, cancel)
            downloaded_files = self._await_completion(futures, progress_callback)
        except BaseException:
            # In-flight downloads stop at their next chunk, so shutdown returns promptly.
            cancel.set()
            raise
        finally:
            executor.shutdown(cancel_futures=True)

        self._logger.info(
            f"Download completed: {len(downloaded_files)}/{len(recordings)} files successful"
        )
        return sorted(downloaded_files)

    def _prepare_output_dir(self, output_dir: Path) -> None:
        output_dir.mkdir(parents=True, exist_ok=True)

    def _submit_download_tasks(
        self,
        recordings: list[Recording],
        output_dir: Path,
        executor: ThreadPoolExecutor,
        cancel: threading.Event,
    ) -> dict:
        self._logger.debug(
            f"Submitting {len(recordings)} download tasks with {self._max_concurrent} workers"
        )
        futures = {}
        for idx, recording in enumerate(recordings):
            output_file = self._generate_filename(recording, output_dir, idx)
            future = executor.submit(self._download_with_retry, recording, output_file, cancel)
            futures[future] = (recording, output_file)

        return futures

    def _await_completion(
        self,
        futures: dict,
        progress_callback: Callable[[int, int], None] | None,
    ) -> list[Path]:
        downloaded_files: list[Path] = []
        completed = 0
        total = len(futures)

        for future in as_completed(futures):
            recording, output_file = futures[future]
            try:
                future.result()
                downloaded_files.append(output_file)
            except (AmcrestAuthError, Cancelled):
                raise
            except Exception as e:
                self._logger.error(
                    f"Download failed after {self._max_retries} attempts for "
                    f"{recording.file_path}: {e}"
                )

            completed += 1
            if progress_callback:
                progress_callback(completed, total)

        return downloaded_files

    def _generate_filename(self, recording: Recording, output_dir: Path, index: int) -> Path:
        timestamp = recording.start_time.strftime("%Y%m%d_%H%M%S")
        suffix = recording.file_path.suffix.lower()
        return output_dir / f"recording_{index:04d}_{timestamp}{suffix}"

    def _download_with_retry(
        self, recording: Recording, output_path: Path, cancel: threading.Event
    ) -> None:
        for attempt in range(1, self._max_retries):
            try:
                self._client.download_recording(recording, output_path, cancel)
                return
            except (AmcrestAuthError, Cancelled):
                raise
            except Exception as e:
                self._logger.warning(
                    f"Download attempt {attempt}/{self._max_retries} failed for "
                    f"{recording.file_path}: {e}. Retrying..."
                )
            if cancel.wait(self._backoff_base * (2 ** (attempt - 1))):
                raise Cancelled("Download cancelled")

        # The last attempt's exception reaches the caller.
        self._client.download_recording(recording, output_path, cancel)

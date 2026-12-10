import logging
import shutil
import tempfile
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, call

from amcrest_downloader.api import AmcrestAuthError, Cancelled
from amcrest_downloader.downloader import RecordingDownloader
from amcrest_downloader.models import Recording


class TestRecordingDownloader(unittest.TestCase):
    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp())
        self.mock_client = MagicMock()
        self.downloader = RecordingDownloader(self.mock_client, max_concurrent=2)

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_download_all_empty(self):
        results = self.downloader.download_all([], self.temp_dir)
        self.assertEqual(results, [])

    def test_download_all_success(self):
        rec1 = Recording(
            start_time=datetime(2026, 1, 16, 8, 0, 0),
            end_time=datetime(2026, 1, 16, 8, 15, 0),
            file_path=Path("/mnt/sd/test1.mp4"),
        )
        rec2 = Recording(
            start_time=datetime(2026, 1, 16, 8, 15, 0),
            end_time=datetime(2026, 1, 16, 8, 30, 0),
            file_path=Path("/mnt/sd/test2.mp4"),
        )

        def mock_download(recording, output_path, cancel):
            output_path.write_text("fake video content")

        self.mock_client.download_recording.side_effect = mock_download

        progress_calls = []
        downloaded = self.downloader.download_all(
            [rec1, rec2],
            self.temp_dir,
            progress_callback=lambda c, t: progress_calls.append((c, t)),
        )

        self.assertEqual(len(downloaded), 2)
        self.assertEqual(len(progress_calls), 2)
        self.assertEqual(progress_calls[-1], (2, 2))

    def test_download_all_preserves_chronological_order(self):
        rec_late = Recording(
            start_time=datetime(2026, 1, 16, 9, 0, 0),
            end_time=datetime(2026, 1, 16, 9, 15, 0),
            file_path=Path("/mnt/sd/late.mp4"),
        )
        rec_early = Recording(
            start_time=datetime(2026, 1, 16, 8, 0, 0),
            end_time=datetime(2026, 1, 16, 8, 15, 0),
            file_path=Path("/mnt/sd/early.mp4"),
        )

        created_files = []

        def mock_download(recording, output_path, cancel):
            created_files.append((recording, output_path))
            output_path.write_text("data")

        self.mock_client.download_recording.side_effect = mock_download
        downloaded = self.downloader.download_all([rec_late, rec_early], self.temp_dir)

        self.assertEqual(len(downloaded), 2)
        early_call = [p for r, p in created_files if r == rec_early][0]
        late_call = [p for r, p in created_files if r == rec_late][0]
        self.assertIn("recording_0000_", early_call.name)
        self.assertIn("recording_0001_", late_call.name)

    def _backoff_event(self):
        cancel = MagicMock(spec=threading.Event)
        cancel.wait.return_value = False
        return cancel

    def test_download_retry_with_backoff(self):
        rec = Recording(
            start_time=datetime(2026, 1, 16, 8, 0, 0),
            end_time=datetime(2026, 1, 16, 8, 15, 0),
            file_path=Path("/mnt/sd/test1.mp4"),
        )

        attempts = 0

        def mock_download(recording, output_path, cancel):
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                raise RuntimeError("Network glitch")
            output_path.write_text("success")

        self.mock_client.download_recording.side_effect = mock_download
        dest = self.temp_dir / "out.mp4"
        cancel = self._backoff_event()
        self.downloader._download_with_retry(rec, dest, cancel)

        self.assertEqual(dest.read_text(), "success")
        self.assertEqual(attempts, 3)
        self.assertEqual(cancel.wait.call_args_list, [call(1.0), call(2.0)])

    def test_download_auth_error_not_retried(self):
        rec = Recording(
            start_time=datetime(2026, 1, 16, 8, 0, 0),
            end_time=datetime(2026, 1, 16, 8, 15, 0),
            file_path=Path("/mnt/sd/test1.mp4"),
        )
        self.mock_client.download_recording.side_effect = AmcrestAuthError("Unauthorized")
        dest = self.temp_dir / "out.mp4"
        cancel = self._backoff_event()
        with self.assertRaises(AmcrestAuthError):
            self.downloader._download_with_retry(rec, dest, cancel)
        cancel.wait.assert_not_called()
        self.assertEqual(self.mock_client.download_recording.call_count, 1)

    def _recordings(self, count):
        return [
            Recording(
                start_time=datetime(2026, 1, 16, 8, idx, 0),
                end_time=datetime(2026, 1, 16, 8, idx, 30),
                file_path=Path(f"/mnt/sd/{idx}.mp4"),
            )
            for idx in range(count)
        ]

    def _slow_after_first(self, first):
        calls = []

        def download(recording, output_path, cancel):
            calls.append(recording)
            if len(calls) == 1:
                first()
            time.sleep(0.2)

        self.mock_client.download_recording.side_effect = download
        return calls

    def test_download_all_propagates_auth_error_and_cancels_pending(self):
        def fail():
            raise AmcrestAuthError("Unauthorized")

        calls = self._slow_after_first(fail)
        downloader = RecordingDownloader(self.mock_client, max_concurrent=1, max_retries=1)
        with self.assertRaises(AmcrestAuthError):
            downloader.download_all(self._recordings(6), self.temp_dir)
        self.assertLessEqual(len(calls), 2)

    def test_download_all_cancels_pending_on_keyboard_interrupt(self):
        calls = self._slow_after_first(lambda: None)
        downloader = RecordingDownloader(self.mock_client, max_concurrent=1)

        def interrupt(completed, total):
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            downloader.download_all(self._recordings(6), self.temp_dir, interrupt)
        self.assertLessEqual(len(calls), 2)

    def test_download_all_stops_pending_tasks_when_cancelled(self):
        cancel = threading.Event()

        def cancel_download():
            cancel.set()
            raise Cancelled

        calls = self._slow_after_first(cancel_download)
        downloader = RecordingDownloader(self.mock_client, max_concurrent=1)
        with self.assertRaises(Cancelled):
            downloader.download_all(self._recordings(6), self.temp_dir, cancel=cancel)
        self.assertLessEqual(len(calls), 2)

    def test_download_all_sets_cancel_event_on_keyboard_interrupt(self):
        cancel = threading.Event()

        def interrupt(completed, total):
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            self.downloader.download_all(self._recordings(1), self.temp_dir, interrupt, cancel)
        self.assertTrue(cancel.is_set())

    def test_cancel_during_backoff_stops_retries(self):
        cancel = threading.Event()
        cancel.set()
        self.mock_client.download_recording.side_effect = RuntimeError("Network glitch")

        with self.assertRaises(Cancelled):
            self.downloader._download_with_retry(
                self._recordings(1)[0], self.temp_dir / "out.mp4", cancel
            )
        self.assertEqual(self.mock_client.download_recording.call_count, 1)

    def test_download_all_logs_final_failure_once(self):
        logging.disable(logging.NOTSET)
        self.addCleanup(logging.disable, logging.CRITICAL)
        self.mock_client.download_recording.side_effect = RuntimeError("Network glitch")
        downloader = RecordingDownloader(self.mock_client, backoff_base=0)

        with self.assertLogs("amcrest_downloader", level="WARNING") as logs:
            self.assertEqual(downloader.download_all(self._recordings(1), self.temp_dir), [])

        errors = [r for r in logs.records if r.levelno >= logging.ERROR]
        self.assertEqual(len(errors), 1)
        self.assertEqual(len(logs.records), 3)

    def test_download_all_tolerates_non_auth_failures(self):
        def fail():
            raise RuntimeError("Network glitch")

        self._slow_after_first(fail)
        downloader = RecordingDownloader(
            self.mock_client, max_concurrent=1, max_retries=1, backoff_base=0
        )
        files = downloader.download_all(self._recordings(3), self.temp_dir)
        self.assertEqual(len(files), 2)


if __name__ == "__main__":
    unittest.main()

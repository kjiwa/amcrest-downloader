import shutil
import tempfile
import threading
import unittest
from datetime import datetime
from functools import partial
from pathlib import Path
from unittest.mock import MagicMock, patch

from amcrest_downloader import job
from amcrest_downloader.api import Cancelled
from amcrest_downloader.downloader import RecordingDownloader
from amcrest_downloader.models import Recording


class RecordingReporter:
    def __init__(self):
        self.events = []

    def __getattr__(self, name):
        return lambda *args: self.events.append((name, *args))


class TestDownloadAndMerge(unittest.TestCase):
    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)
        self.work_dir = job.work_dir(self.temp_dir)
        self.output_file = self.temp_dir / "merged.mp4"
        self.reporter = RecordingReporter()
        self.client = MagicMock()
        self.client.download_recording.side_effect = self._download
        self.failing = set()

        downloader_patch = patch(
            "amcrest_downloader.job.RecordingDownloader",
            partial(RecordingDownloader, backoff_base=0),
        )
        downloader_patch.start()
        self.addCleanup(downloader_patch.stop)
        merger_patch = patch("amcrest_downloader.job.VideoMerger")
        self.merger = merger_patch.start().return_value
        self.merger.merge.return_value = True
        self.addCleanup(merger_patch.stop)

    def _download(self, recording, output_path, cancel):
        if recording.file_path.name in self.failing:
            raise RuntimeError("Network glitch")
        output_path.write_text("data")

    def _run(self, count=2, keep_files=False, cancel=None):
        recordings = [
            Recording(
                start_time=datetime(2026, 1, 16, 8, i, 0),
                end_time=datetime(2026, 1, 16, 8, i, 30),
                file_path=Path(f"/mnt/sd/test{i}.mp4"),
            )
            for i in range(count)
        ]
        return job.download_and_merge(
            self.client,
            recordings,
            output_file=self.output_file,
            output_format="mp4",
            output_dir=self.temp_dir,
            keep_files=keep_files,
            max_concurrent=1,
            reporter=self.reporter,
            cancel=cancel,
        )

    def test_complete(self):
        self.assertTrue(self._run())
        self.assertEqual(
            self.reporter.events,
            [
                ("downloading", 2),
                ("progress", 1, 2),
                ("progress", 2, 2),
                ("downloaded", 2, 2),
                ("merging", 2, self.output_file),
                ("finished", self.output_file),
            ],
        )
        self.assertFalse(self.work_dir.exists())

    def test_partial_download_merges_but_fails(self):
        self.failing = {"test1.mp4"}
        self.assertFalse(self._run())
        self.assertEqual(
            self.reporter.events,
            [
                ("downloading", 2),
                ("progress", 1, 2),
                ("progress", 2, 2),
                ("downloaded", 1, 2),
                ("merging", 1, self.output_file),
                ("finished", self.output_file),
            ],
        )
        self.assertFalse(self.work_dir.exists())

    def test_nothing_downloaded_skips_merge(self):
        self.failing = {"test0.mp4"}
        self.assertFalse(self._run(count=1))
        self.assertEqual(
            self.reporter.events,
            [("downloading", 1), ("progress", 1, 1), ("downloaded", 0, 1)],
        )
        self.merger.merge.assert_not_called()
        self.assertFalse(self.work_dir.exists())

    def test_merge_returning_false_keeps_segments(self):
        self.merger.merge.return_value = False
        self.assertFalse(self._run(count=1))
        self.assertEqual(
            self.reporter.events[-2:],
            [("merging", 1, self.output_file), ("merge_failed", self.work_dir)],
        )
        self.assertTrue(self.work_dir.exists())

    def test_merge_raising_keeps_segments(self):
        self.merger.merge.side_effect = RuntimeError("ffmpeg died")
        with self.assertRaises(RuntimeError):
            self._run(count=1)
        self.assertEqual(
            self.reporter.events[-2:],
            [("merging", 1, self.output_file), ("merge_failed", self.work_dir)],
        )
        self.assertTrue(self.work_dir.exists())

    def test_keep_files_keeps_segments_after_success(self):
        self.assertTrue(self._run(keep_files=True))
        self.assertEqual(len(list(self.work_dir.iterdir())), 2)

    def test_cancel_mid_download_removes_work_dir(self):
        cancel = threading.Event()

        def cancel_download(recording, output_path, cancel):
            output_path.write_text("data")
            cancel.set()
            raise Cancelled("Download cancelled")

        self.client.download_recording.side_effect = cancel_download
        with self.assertRaises(Cancelled):
            self._run(cancel=cancel)
        self.assertEqual(self.reporter.events, [("downloading", 2)])
        self.merger.merge.assert_not_called()
        self.assertFalse(self.work_dir.exists())


if __name__ == "__main__":
    unittest.main()

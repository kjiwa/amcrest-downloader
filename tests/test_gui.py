import gc
import importlib.util
import io
import os
import shutil
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr
from datetime import datetime
from functools import partial
from pathlib import Path
from unittest.mock import MagicMock, patch

from amcrest_downloader.api import AmcrestAuthError, Cancelled
from amcrest_downloader.downloader import RecordingDownloader
from amcrest_downloader.gui import app
from amcrest_downloader.models import Recording

HAS_QT = importlib.util.find_spec("PySide6") is not None
if HAS_QT:
    from PySide6.QtCore import (
        QDate,
        QDateTime,
        QEvent,
        QPoint,
        QSettings,
        QSize,
        QStandardPaths,
        Qt,
        QTime,
        QTimeZone,
    )
    from PySide6.QtWidgets import QApplication, QFormLayout

    from amcrest_downloader.gui.form import Form
    from amcrest_downloader.gui.results import Results
    from amcrest_downloader.gui.status import Status
    from amcrest_downloader.gui.window import START_HINT, Window

_application = None


def setUpModule():
    global _application
    if HAS_QT:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        _application = QApplication.instance() or QApplication([])


def _recording(index: int) -> Recording:
    return Recording(
        start_time=datetime(2026, 1, 16, 8, index, 0),
        end_time=datetime(2026, 1, 16, 8, index, 30),
        file_path=Path(f"/mnt/sd/test{index}.mp4"),
        file_size=1024 * 1024,
    )


def _at(hour: int):
    moment = datetime(2026, 1, 16, hour)
    return QDateTime(moment.date(), moment.time(), QTimeZone.utc())


def _dispose(window):
    window.close()
    window.deleteLater()
    _application.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    # Otherwise a later worker thread can collect the window and crash shiboken.
    gc.collect()


def _write_segment(recording, output_path, cancel):
    output_path.write_text("data")


class AppTests(unittest.TestCase):
    def test_missing_extra_is_explained(self):
        stderr = io.StringIO()
        with patch("importlib.util.find_spec", return_value=None), redirect_stderr(stderr):
            self.assertEqual(app.main(), 1)
        self.assertEqual(
            stderr.getvalue(),
            "The desktop app needs the gui extra: pipx install 'amcrest-downloader[gui]'\n",
        )

    def test_missing_extra_is_explained_without_a_console(self):
        with (
            patch("importlib.util.find_spec", return_value=None),
            patch("sys.stderr", None),
            patch("ctypes.windll", create=True) as windll,
        ):
            self.assertEqual(app.main(), 1)
        windll.user32.MessageBoxW.assert_called_once_with(
            None, app.MISSING_EXTRA, "Amcrest Downloader", 0x10
        )


class WindowTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)
        self.settings_file = self.temp_dir / "settings.ini"

        self.client = self._patch("amcrest_downloader.gui.worker.AmcrestClient").return_value
        self.client.__enter__.return_value = self.client
        self.client.find_recordings.return_value = [_recording(0), _recording(1)]
        self.client.download_recording.side_effect = _write_segment
        self.merger = self._patch("amcrest_downloader.job.VideoMerger").return_value
        self.merger.merge.return_value = True
        self._patch(
            "amcrest_downloader.job.RecordingDownloader",
            partial(RecordingDownloader, backoff_base=0),
        )
        self.desktop = self._patch("amcrest_downloader.gui.window.QDesktopServices")

        self.window = self._window()

    def _patch(self, target, new=None):
        patcher = patch(target, new if new is not None else MagicMock())
        self.addCleanup(patcher.stop)
        return patcher.start()

    def _window(self):
        self.qsettings = QSettings(str(self.settings_file), QSettings.Format.IniFormat)
        window = Window(self.qsettings)
        self.addCleanup(_dispose, window)
        window.show()
        return window

    def _fill_form(self):
        form = self.window.form
        form.host.setText("camera.local")
        form.username.setText("admin")
        form.password.setText("hunter2")
        form.start.setDateTime(_at(8))
        form.end.setDateTime(_at(9))
        form.folder.setText(str(self.temp_dir))

    def _wait_until(self, predicate, timeout=5.0):
        deadline = time.monotonic() + timeout
        while not predicate():
            if time.monotonic() > deadline:
                self.fail(f"Timed out; status: {self._message()!r}")
            _application.processEvents()
            time.sleep(0.01)

    def _wait_for_message(self, text):
        self._wait_until(lambda: self._message() == text)

    def _message(self):
        return self.window.status.message.text()

    def _find(self):
        self.window.find_button.click()
        self._wait_until(self.window.find_button.isEnabled)

    def _find_and_download(self):
        self._fill_form()
        self._find()
        self.window.download_button.click()


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class WidgetTests(unittest.TestCase):
    def test_widgets_do_not_shadow_qt_methods(self):
        intended = {"closeEvent", "sizeHint", "staticMetaObject"}
        for widget in (Form, Results, Status, Window):
            with self.subTest(widget.__name__):
                own = {name for name in vars(widget) if not name.startswith("__")}
                inherited = {name for name in own if hasattr(widget.__base__, name)}
                self.assertEqual(inherited - intended, set())


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class FormTests(WindowTestCase):
    def test_request_reflects_the_fields(self):
        self._fill_form()
        self.window.form.ssl.setChecked(True)
        self.window.form.channel.setValue(2)
        request = self.window.form.request()
        self.assertEqual(
            (request.host, request.username, request.password),
            ("camera.local", "admin", "hunter2"),
        )
        self.assertEqual((request.ssl, request.verify_ssl, request.channel), (True, True, 2))
        self.assertEqual(request.time_range.start, datetime(2026, 1, 16, 8, 0))
        self.assertEqual(request.time_range.end, datetime(2026, 1, 16, 9, 0))
        self.assertEqual(request.output_dir, self.temp_dir)
        self.assertEqual((request.output_format, request.keep_files), ("mp4", False))

    def test_each_required_field_is_named_when_empty(self):
        fields = {
            "Host": "host",
            "Username": "username",
            "Password": "password",
            "Folder": "folder",
        }
        for label, attribute in fields.items():
            with self.subTest(label):
                self._fill_form()
                getattr(self.window.form, attribute).setText("")
                with self.assertRaisesRegex(ValueError, f"^{label} is required"):
                    self.window.form.request()

    def test_folder_defaults_to_downloads(self):
        downloads = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DownloadLocation
        )
        form = Form()
        self.assertEqual(form.folder.text(), downloads)

    def test_end_before_start_is_rejected(self):
        self._fill_form()
        self.window.form.end.setDateTime(_at(7))
        self.window.find_button.click()
        self.assertIn("must be before or equal to end time", self._message())
        self.client.find_recordings.assert_not_called()

    def test_verify_certificate_needs_https(self):
        form = self.window.form
        for host, ssl, enabled in (
            ("camera.local", False, False),
            ("camera.local", True, True),
            ("https://camera.local", False, True),
            ("HTTPS://camera.local", False, True),
            (" https://camera.local", False, True),
            ("http://camera.local", False, False),
        ):
            with self.subTest(host=host, ssl=ssl):
                form.host.setText(host)
                form.ssl.setChecked(ssl)
                self.assertEqual(form.verify_ssl.isEnabled(), enabled)

    def test_a_disabled_verify_certificate_is_not_sent(self):
        self._fill_form()
        form = self.window.form
        form.ssl.setChecked(True)
        form.verify_ssl.setChecked(False)
        self.assertFalse(form.request().verify_ssl)
        form.ssl.setChecked(False)
        self.assertTrue(form.request().verify_ssl)
        form.host.setText("https://camera.local")
        self.assertFalse(form.request().verify_ssl)

    @unittest.skipUnless(hasattr(time, "tzset"), "The time zone cannot be changed")
    def test_times_in_the_computers_dst_gap_are_kept(self):
        self.addCleanup(time.tzset)
        with patch.dict(os.environ, {"TZ": "America/Los_Angeles"}):
            time.tzset()
            self._fill_form()
            form = self.window.form
            for edit, minute in ((form.start, 15), (form.end, 45)):
                edit.setDate(QDate(2026, 3, 8))
                edit.setTime(QTime(2, minute))
            time_range = form.request().time_range
        self.assertEqual(
            (time_range.start, time_range.end),
            (datetime(2026, 3, 8, 2, 15), datetime(2026, 3, 8, 2, 45)),
        )

    def test_caption_follows_start_time_and_format(self):
        self._fill_form()
        self.window.form.output_format.setCurrentText("mkv")
        self.assertEqual(
            self.window.form.output_caption.text(), "Saves as merged_20260116_080000.mkv"
        )

    def test_caption_names_the_file_that_will_be_written(self):
        (self.temp_dir / "merged_20260116_080000.mp4").touch()
        self._fill_form()
        self.assertEqual(
            self.window.form.output_caption.text(), "Saves as merged_20260116_080000_2.mp4"
        )

    def test_settings_round_trip_without_the_password(self):
        self._fill_form()
        self.window.form.ssl.setChecked(True)
        self.window.form.verify_ssl.setChecked(False)
        self.window.form.channel.setValue(3)
        self.window.form.output_format.setCurrentText("mkv")
        self.window.form.keep_files.setChecked(True)
        self.window.close()
        self.qsettings.sync()

        self.assertNotIn("hunter2", self.settings_file.read_text())
        form = self._window().form
        self.assertEqual(form.host.text(), "camera.local")
        self.assertEqual(form.username.text(), "admin")
        self.assertEqual(form.password.text(), "")
        self.assertTrue(form.ssl.isChecked())
        self.assertFalse(form.verify_ssl.isChecked())
        self.assertEqual(form.channel.value(), 3)
        self.assertEqual(form.folder.text(), str(self.temp_dir))
        self.assertEqual(form.output_format.currentText(), "mkv")
        self.assertTrue(form.keep_files.isChecked())


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class LayoutTests(WindowTestCase):
    def test_opens_wide_enough_for_the_results(self):
        self._fill_form()
        self._find()
        _application.processEvents()

        table = self.window.results.table
        self.assertFalse(table.horizontalScrollBar().isVisible())
        for column in range(table.columnCount()):
            with self.subTest(column=column):
                self.assertGreaterEqual(table.columnWidth(column), table.sizeHintForColumn(column))

    def test_extra_width_goes_to_the_results(self):
        self._fill_form()
        self._find()
        _application.processEvents()
        form, table = self.window.form, self.window.results.table
        form_width, table_width = form.width(), table.width()

        self.window.resize(2560, self.window.height())
        _application.processEvents()

        self.assertEqual(form.width(), form_width)
        self.assertGreater(table.width(), table_width)

    def test_field_columns_align_across_groups(self):
        _application.processEvents()
        form = self.window.form
        positions = [
            field.mapTo(self.window, QPoint(0, 0)).x()
            for field in (form.host, form.start, form.folder)
        ]
        self.assertEqual(positions, positions[:1] * 3)

    def test_window_geometry_is_remembered(self):
        _application.processEvents()
        # Restoring clamps to the screen, and the offscreen one is narrower than the window,
        # so only the height can differ from what a fresh window would pick.
        size = self.window.minimumSizeHint() + QSize(0, 10)
        self.assertNotEqual(size, self.window.size())
        self.window.resize(size)
        _application.processEvents()
        self.window.close()

        self.assertEqual(self._window().size(), size)

    def test_empty_state_is_shown_in_the_results_area(self):
        results = self.window.results
        self.assertEqual(results.empty_label.text(), START_HINT)
        self.assertTrue(results.empty_label.isVisible())
        self.assertFalse(results.table.isVisible())
        self.assertTrue(self.window.status.isHidden())

        self.client.find_recordings.return_value = []
        self._fill_form()
        self._find()

        self.assertTrue(results.empty_label.isVisible())
        self.assertTrue(results.empty_label.text().startswith("No recordings between"))

    def test_the_saved_file_name_fits_on_one_line_at_the_default_size(self):
        _application.processEvents()
        size = self.window.size()
        self._find_and_download()
        self._wait_for_message("Saved merged_20260116_080000.mp4.")
        _application.processEvents()

        message = self.window.status.message
        self.assertLess(message.height(), 2 * message.fontMetrics().height())
        self.assertEqual(self.window.size(), size)

    def test_a_long_error_is_not_clipped_at_the_minimum_size(self):
        self.client.find_recordings.return_value = [_recording(i) for i in range(30)]
        self._fill_form()
        self._find()
        self.window.status.error("http://" + "x" * 293)
        _application.processEvents()
        self.window.resize(self.window.minimumSizeHint())
        _application.processEvents()

        message = self.window.status.message
        bottom = message.mapTo(self.window, QPoint(0, message.height())).y()
        self.assertLessEqual(bottom, self.window.height())

    def test_a_status_does_not_widen_a_window_at_its_minimum_width(self):
        _application.processEvents()
        self.window.resize(self.window.minimumSizeHint())
        _application.processEvents()
        width = self.window.width()

        self.window.status.busy("Searching")
        _application.processEvents()

        self.assertEqual(self.window.width(), width)

    def test_form_labels_follow_the_styles_alignment(self):
        # The macOS style right-aligns form labels; the offscreen one does not.
        right = Qt.AlignmentFlag.AlignRight
        with patch.object(QFormLayout, "labelAlignment", return_value=right):
            form = Form()

        for layout in form.findChildren(QFormLayout):
            for row in range(layout.rowCount()):
                item = layout.itemAt(row, QFormLayout.ItemRole.LabelRole)
                if item is not None:
                    label = item.widget()
                    with self.subTest(label.text()):
                        self.assertTrue(label.alignment() & right)

    def test_return_activates_the_default_button(self):
        self._fill_form()
        self._find()
        self.window.form.password.returnPressed.emit()

        self._wait_for_message("Saved merged_20260116_080000.mp4.")

    def test_swapping_the_status_buttons_does_not_widen_the_window(self):
        self.window.status.merge_failed(self.temp_dir)
        _application.processEvents()
        width = self.window.width()

        self.window.status.busy("")
        _application.processEvents()

        self.assertEqual(self.window.width(), width)

    def test_the_start_hint_is_hidden_while_a_search_runs(self):
        outcomes = {
            "cancel": ([_recording(0)], "Cancelled."),
            "error": (AmcrestAuthError("Authentication failed"), "Authentication failed"),
        }
        self._fill_form()
        for name, (outcome, message) in outcomes.items():
            with self.subTest(name):
                release = threading.Event()
                self.addCleanup(release.set)

                def hang(*args, release=release, outcome=outcome):
                    release.wait(5)
                    if isinstance(outcome, Exception):
                        raise outcome
                    return outcome

                self.client.find_recordings.side_effect = hang
                self.window.find_button.click()
                self._wait_until(lambda: self._message().startswith("Searching"))
                self.assertEqual(self.window.results.empty_label.text(), "")

                if name == "cancel":
                    self.window.status.cancel_button.click()
                release.set()
                self._wait_for_message(message)
                self.assertEqual(self.window.results.empty_label.text(), START_HINT)

    def test_download_becomes_the_default_after_a_search(self):
        find, download = self.window.find_button, self.window.download_button
        self.assertEqual((find.isDefault(), download.isDefault()), (True, False))
        self._fill_form()
        self._find()
        self.assertEqual((find.isDefault(), download.isDefault()), (False, True))
        self.window.form.host.setText("other.local")
        self.assertEqual((find.isDefault(), download.isDefault()), (True, False))

    def test_focus_starts_at_the_first_empty_field(self):
        self.assertIs(self.window.focusWidget(), self.window.form.host)
        self.window.form.host.setText("camera.local")
        self.window.form.username.setText("admin")
        self.window.close()

        window = self._window()
        self.assertIs(window.focusWidget(), window.form.password)


@unittest.skipUnless(HAS_QT, "PySide6 is not installed")
class FlowTests(WindowTestCase):
    def test_search_fills_the_table(self):
        self._fill_form()
        self._find()
        table = self.window.results.table
        self.assertEqual(table.rowCount(), 2)
        self.assertEqual(
            [table.item(0, column).text() for column in range(4)],
            ["2026-01-16 08:00:00", "2026-01-16 08:00:30", "0:00:30", "1.0 MB"],
        )
        self.assertEqual(
            self.window.results.caption.text(), "Total for 2 recordings: 0:01:00, 2.0 MB"
        )
        self.assertTrue(self.window.download_button.isEnabled())

    def test_empty_search(self):
        self.client.find_recordings.return_value = []
        self._fill_form()
        self._find()
        self.assertEqual(
            self.window.results.empty_label.text(),
            "No recordings between 2026-01-16 08:00:00 and 2026-01-16 09:00:00.",
        )
        self.assertTrue(self.window.status.isHidden())
        self.assertFalse(self.window.download_button.isEnabled())

    def test_download_saves_and_opens_the_folder(self):
        progress = []
        status = self.window.status
        show_downloading = status.downloading

        def record(done, total):
            show_downloading(done, total)
            progress.append((self._message(), status.progress_bar.value()))

        status.downloading = record
        self._find_and_download()
        self._wait_for_message("Saved merged_20260116_080000.mp4.")

        self.assertEqual(
            progress,
            [
                ("Downloading segment 1 of 2", 0),
                ("Downloading segment 2 of 2", 1),
                ("Downloading segment 2 of 2", 2),
            ],
        )
        self.assertFalse(status.open_button.isHidden())
        self.assertTrue(status.cancel_button.isHidden())
        status.open_button.click()
        url = self.desktop.openUrl.call_args.args[0]
        self.assertEqual(Path(url.toLocalFile()), self.temp_dir)

    def test_partial_download_warns(self):
        def fail_second(recording, output_path, cancel):
            if recording.file_path.name == "test1.mp4":
                raise RuntimeError("Network glitch")
            _write_segment(recording, output_path, cancel)

        self.client.download_recording.side_effect = fail_second
        self._find_and_download()
        self._wait_for_message("Saved merged_20260116_080000.mp4. Only 1 of 2 segments downloaded.")

    def test_nothing_downloaded_is_an_error(self):
        self.client.download_recording.side_effect = RuntimeError("Network glitch")
        self._find_and_download()
        self._wait_for_message("No files were downloaded successfully.")
        self.assertFalse(self.window.status.retry_button.isHidden())

    def test_merge_failure_keeps_segments(self):
        self.merger.merge.return_value = False
        self._find_and_download()
        segments = self.temp_dir / ".amcrest_download"
        self._wait_for_message(f"Merge failed. Segments kept in {segments}.")
        self.window.status.open_button.click()
        url = self.desktop.openUrl.call_args.args[0]
        self.assertEqual(Path(url.toLocalFile()), segments)

    def test_an_earlier_merged_video_is_not_overwritten(self):
        (self.temp_dir / "merged_20260116_080000.mp4").write_text("earlier")
        self._find_and_download()
        self._wait_for_message("Saved merged_20260116_080000_2.mp4.")
        self.assertEqual(
            self.merger.merge.call_args.args[1],
            self.temp_dir / "merged_20260116_080000_2.mp4",
        )

    def _assert_open_folder_opens_the_segments(self):
        self.assertFalse(self.window.status.open_button.isHidden())
        self.window.status.open_button.click()
        url = self.desktop.openUrl.call_args.args[0]
        self.assertEqual(Path(url.toLocalFile()), self.temp_dir / ".amcrest_download")

    def test_a_merge_failure_does_not_widen_the_window(self):
        self.merger.merge.return_value = False
        self.window.show()
        QApplication.processEvents()
        width = self.window.width()
        self._find_and_download()
        self._wait_until(lambda: self._message().startswith("Merge failed."))
        QApplication.processEvents()

        self.assertEqual(self.window.width(), width)

    def test_merge_error_keeps_the_segments_directory_visible(self):
        self.merger.merge.side_effect = OSError("No space left on device")
        self._find_and_download()
        segments = self.temp_dir / ".amcrest_download"
        self._wait_for_message(
            f"Merge failed. Segments kept in {segments}. No space left on device"
        )
        self._assert_open_folder_opens_the_segments()
        # Download and merge is the retry.
        self.assertTrue(self.window.status.retry_button.isHidden())
        self.assertTrue(self.window.download_button.isEnabled())

    def test_cancelled_merge_keeps_the_segments_directory_visible(self):
        self.merger.merge.side_effect = Cancelled("Merge cancelled")
        self._find_and_download()
        segments = self.temp_dir / ".amcrest_download"
        self._wait_for_message(f"Cancelled. Segments kept in {segments}.")
        self._assert_open_folder_opens_the_segments()

    def test_a_kept_segments_directory_is_forgotten_by_the_next_action(self):
        self.merger.merge.return_value = False
        self._find_and_download()
        self._wait_until(lambda: self._message().startswith("Merge failed."))
        self.client.find_recordings.side_effect = AmcrestAuthError("Authentication failed")
        self._find()
        self.assertEqual(self._message(), "Authentication failed")
        self.assertTrue(self.window.status.open_button.isHidden())

    def test_one_recording_is_singular(self):
        self.client.find_recordings.return_value = [_recording(0)]
        busy = []
        show_busy = self.window.status.busy

        def record(text):
            show_busy(text)
            busy.append(text)

        self.window.status.busy = record
        self._find_and_download()
        self._wait_for_message("Saved merged_20260116_080000.mp4.")

        self.assertEqual(
            self.window.results.caption.text(), "Total for 1 recording: 0:00:30, 1.0 MB"
        )
        self.assertIn("Merging 1 segment into merged_20260116_080000.mp4…", busy)

    def test_a_long_unspaced_error_wraps_without_widening_the_window(self):
        self.window.status.error("short")
        _application.processEvents()
        width = self.window.minimumSizeHint().width()
        error = "http://" + "x" * 293
        self.window.status.error(error)
        _application.processEvents()

        self.assertEqual(self.window.minimumSizeHint().width(), width)
        self.assertEqual(self._message(), error)
        message = self.window.status.message
        self.assertLessEqual(message.width(), self.window.width())
        self.assertGreater(message.height(), 2 * message.fontMetrics().height())

    def test_cancel(self):
        def hang(recording, output_path, cancel):
            cancel.wait(5)
            raise Cancelled("Download cancelled")

        self.client.download_recording.side_effect = hang
        self._find_and_download()
        self._wait_until(lambda: self._message() == "Downloading segment 1 of 2")
        self.assertFalse(self.window.find_button.isEnabled())
        self.window.status.cancel_button.click()
        self._wait_for_message("Cancelled.")
        self.assertTrue(self.window.download_button.isEnabled())

    def test_cancel_during_a_search_is_acknowledged(self):
        release = threading.Event()
        self.addCleanup(release.set)

        def hang(*args):
            release.wait(5)
            return [_recording(0)]

        self.client.find_recordings.side_effect = hang
        self._fill_form()
        self.window.find_button.click()
        self._wait_until(lambda: self._message().startswith("Searching"))
        cancel = self.window.status.cancel_button
        cancel.click()
        self.assertEqual(self._message(), "Cancelling…")
        self.assertFalse(cancel.isEnabled())

        release.set()
        self._wait_for_message("Cancelled.")
        self.window.status.busy("")
        self.assertTrue(cancel.isEnabled())

    def test_closing_hides_the_window_before_waiting_for_the_worker(self):
        visible = []
        wait = self.window._thread.wait

        def record():
            visible.append(self.window.isVisible())
            return wait()

        self.window._thread.wait = record
        self.window.close()
        self.assertEqual(visible, [False])

    def test_retry_after_an_error_keeps_the_form(self):
        self.client.find_recordings.side_effect = [
            AmcrestAuthError("Authentication failed: invalid username or password"),
            [_recording(0)],
        ]
        self._fill_form()
        self._find()
        self.assertEqual(self._message(), "Authentication failed: invalid username or password")
        self.assertEqual(self.window.form.host.text(), "camera.local")
        self.assertEqual(self.window.form.password.text(), "hunter2")

        self.window.status.retry_button.click()
        self._wait_until(lambda: self.window.results.table.rowCount() == 1)

    def test_changing_the_host_clears_results(self):
        self._fill_form()
        self._find()
        self.window.form.host.setText("other.local")
        self.assertEqual(self.window.results.table.rowCount(), 0)
        self.assertEqual(self.window.results.caption.text(), "")
        self.assertFalse(self.window.download_button.isEnabled())
        self.assertEqual(self.window.results.empty_label.text(), START_HINT)
        self.assertTrue(self.window.status.isHidden())


if __name__ == "__main__":
    unittest.main()

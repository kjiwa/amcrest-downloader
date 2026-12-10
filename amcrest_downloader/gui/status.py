from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from amcrest_downloader.gui.message import Message


class Status(QWidget):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.progress_bar = QProgressBar()
        self.cancel_button = QPushButton("Cancel")
        self.retry_button = QPushButton("Retry")
        self.open_button = QPushButton("Open folder")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(self._message_row())
        layout.addWidget(self.progress_bar)
        layout.addLayout(self._button_row())

    def _message_row(self) -> QHBoxLayout:
        self.icon = QLabel()
        warning = self.style().standardIcon(QStyle.StandardPixmap.SP_MessageBoxWarning)
        size = self.style().pixelMetric(QStyle.PixelMetric.PM_SmallIconSize)
        self.icon.setPixmap(warning.pixmap(size, size))
        self.message = Message()

        row = QHBoxLayout()
        row.addWidget(self.icon, alignment=Qt.AlignmentFlag.AlignTop)
        row.addWidget(self.message, stretch=1)
        return row

    def _button_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addStretch()
        for button in (self.cancel_button, self.retry_button, self.open_button):
            row.addWidget(button)
        return row

    def hint(self, text: str) -> None:
        self._show(text)

    def busy(self, text: str) -> None:
        self._show(text, buttons=(self.cancel_button,), progress=(0, 0))

    def cancelling(self) -> None:
        self._show("Cancelling...", buttons=(self.cancel_button,), progress=(0, 0))
        self.cancel_button.setEnabled(False)

    def downloading(self, done: int, total: int) -> None:
        text = f"Downloading segment {min(done + 1, total)} of {total}"
        self._show(text, buttons=(self.cancel_button,), progress=(done, total))

    def empty(self, start: str, end: str) -> None:
        self._show(f"No recordings between {start} and {end}.")

    def error(self, text: str) -> None:
        self._show(text, buttons=(self.retry_button,), warning=True)

    def saved(self, path: Path, warning: str) -> None:
        text = f"Saved {path.name}. {warning}".strip()
        self._show(text, buttons=(self.open_button,))

    def merge_failed(self, directory: Path, error: str = "") -> None:
        self._show(
            f"Merge failed. Segments kept in {directory}. {error}".strip(),
            buttons=(self.retry_button, self.open_button),
            warning=True,
        )

    def cancelled(self, segments: Path | None = None) -> None:
        if segments is None:
            self._show("Cancelled.")
        else:
            self._show(f"Cancelled. Segments kept in {segments}.", buttons=(self.open_button,))

    def _show(
        self,
        text: str,
        *,
        buttons: tuple[QPushButton, ...] = (),
        warning: bool = False,
        progress: tuple[int, int] | None = None,
    ) -> None:
        """A progress total of 0 shows a busy bar."""
        # Error text comes from the camera and the network stack, so it is never markup.
        self.message.setPlainText(text)
        self.icon.setVisible(warning)
        self.progress_bar.setVisible(progress is not None)
        if progress is not None:
            done, total = progress
            self.progress_bar.setRange(0, total)
            self.progress_bar.setValue(done)
        self.cancel_button.setEnabled(True)
        for button in (self.cancel_button, self.retry_button, self.open_button):
            button.setVisible(button in buttons)

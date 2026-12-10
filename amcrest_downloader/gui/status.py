from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from amcrest_downloader.gui.message import Message

# About the widest message after a successful download, so its file name is never broken.
# The trailing character covers the text cursor.
SAMPLE_MESSAGE = "Saved merged_00000000_000000_2.mp4.x"


def button_spacing(style: QStyle) -> int:
    # The macOS style leaves the generic metric unset (-1) and spaces by control type.
    button = QSizePolicy.ControlType.PushButton
    generic = style.pixelMetric(QStyle.PixelMetric.PM_LayoutHorizontalSpacing)
    return (
        generic if generic >= 0 else style.layoutSpacing(button, button, Qt.Orientation.Horizontal)
    )


def align_by_edges(button: QPushButton) -> None:
    """The macOS style insets buttons per layout, so ones in nested layouts would not line up."""
    button.setAttribute(Qt.WidgetAttribute.WA_LayoutUsesWidgetRect)


class Status(QWidget):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.progress_bar = QProgressBar()
        self.cancel_button = QPushButton("Cancel")
        self.retry_button = QPushButton("Retry")
        self.open_button = QPushButton("Open folder")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.progress_bar)
        layout.addLayout(self._message_row())
        self.hide()

    def _message_row(self) -> QHBoxLayout:
        self.icon = QLabel()
        warning = self.style().standardIcon(QStyle.StandardPixmap.SP_MessageBoxWarning)
        size = self.style().pixelMetric(QStyle.PixelMetric.PM_SmallIconSize)
        self.icon.setPixmap(warning.pixmap(size, size))
        self.message = Message()
        self.message.setMinimumWidth(self.message.fontMetrics().horizontalAdvance(SAMPLE_MESSAGE))

        row = QHBoxLayout()
        row.addWidget(self.icon, alignment=Qt.AlignmentFlag.AlignTop)
        row.addWidget(self.message, stretch=1)
        for button in (self.cancel_button, self.retry_button, self.open_button):
            align_by_edges(button)
            row.addWidget(button, alignment=Qt.AlignmentFlag.AlignBottom)
        return row

    def one_line_width(self) -> int:
        """The width that shows the icon, the sample message, and one button."""
        icon, button = self.icon.sizeHint().width(), self.open_button.sizeHint().width()
        return icon + self.message.minimumWidth() + button + 2 * button_spacing(self.style())

    def clear(self) -> None:
        self.message.clear()
        self.hide()

    def busy(self, text: str) -> None:
        self._show(text, buttons=(self.cancel_button,), progress=(0, 0))

    def cancelling(self) -> None:
        self._show("Cancelling…", buttons=(self.cancel_button,), progress=(0, 0))
        self.cancel_button.setEnabled(False)

    def downloading(self, done: int, total: int) -> None:
        text = f"Downloading segment {min(done + 1, total)} of {total}"
        self._show(text, buttons=(self.cancel_button,), progress=(done, total))

    def error(self, text: str) -> None:
        self._show(text, buttons=(self.retry_button,), warning=True)

    def saved(self, path: Path, warning: str) -> None:
        text = f"Saved {path.name}. {warning}".strip()
        self._show(text, buttons=(self.open_button,))

    def merge_failed(self, directory: Path, error: str = "") -> None:
        self._show(
            f"Merge failed. Segments kept in {directory}. {error}".strip(),
            buttons=(self.open_button,),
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
        self._show_buttons(buttons)
        # Error text comes from the camera and the network stack, so it is never markup.
        self.message.setPlainText(text)
        self.icon.setVisible(warning)
        self.progress_bar.setVisible(progress is not None)
        if progress is not None:
            done, total = progress
            self.progress_bar.setRange(0, total)
            self.progress_bar.setValue(done)
        self.show()

    def _show_buttons(self, buttons: tuple[QPushButton, ...]) -> None:
        self.cancel_button.setEnabled(True)
        every = (self.cancel_button, self.retry_button, self.open_button)
        # Hiding first keeps all three from being visible at once, which widens the window.
        for button in sorted(every, key=lambda button: button in buttons):
            button.setVisible(button in buttons)

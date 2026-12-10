from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QLabel,
    QStackedLayout,
    QStyle,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from amcrest_downloader.models import Recording
from amcrest_downloader.units import format_count, format_size

COLUMNS = ("Start", "End", "Duration", "Size")
NUMERIC_COLUMNS = ("Duration", "Size")
NUMERIC_ALIGNMENT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
TEXT_ALIGNMENT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
# A recording whose cells are about as wide as any, for sizing the columns.
SAMPLE = Recording(
    start_time=datetime(2000, 12, 20, 20, 0, 0),
    end_time=datetime(2000, 12, 20, 23, 0, 0),
    file_path=Path(),
    file_size=1000 * 1024 * 1024,
)


def _format_duration(seconds: float) -> str:
    minutes, seconds = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{seconds:02}"


def _cells(recording: Recording) -> tuple[str, str, str, str]:
    return (
        str(recording.start_time),
        str(recording.end_time),
        _format_duration(recording.duration_seconds),
        format_size(recording.file_size),
    )


def _item(column: str, text: str) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setTextAlignment(NUMERIC_ALIGNMENT if column in NUMERIC_COLUMNS else TEXT_ALIGNMENT)
    return item


def _table() -> QTableWidget:
    table = QTableWidget(0, len(COLUMNS))
    for index, column in enumerate(COLUMNS):
        table.setHorizontalHeaderItem(index, _item(column, column))
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.verticalHeader().setVisible(False)
    # Row bands span the whole table, so the width past the last column reads as part of it.
    table.setShowGrid(False)
    table.setAlternatingRowColors(True)
    header = table.horizontalHeader()
    header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    header.setStretchLastSection(False)
    return table


def _total(recordings: list[Recording]) -> str:
    duration = _format_duration(sum(r.duration_seconds for r in recordings))
    size = format_size(sum(r.file_size for r in recordings))
    return f"Total for {format_count(len(recordings), 'recording')}: {duration}, {size}"


class Results(QWidget):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.empty_label = QLabel()
        self.empty_label.setWordWrap(True)
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.table = _table()
        self.caption = QLabel()
        self.caption.setWordWrap(True)

        self._pages = QStackedLayout(self)
        self._pages.addWidget(self.empty_label)
        self._pages.addWidget(self._table_page())
        self._table_width = self._width_for_all_columns()

    def _table_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.table)
        layout.addWidget(self.caption)
        return page

    def _width_for_all_columns(self) -> int:
        self._fill_rows([SAMPLE])
        self.table.resizeColumnsToContents()
        columns = self.table.horizontalHeader().length()
        self.table.setRowCount(0)
        scroll_bar = self.table.style().pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent)
        return columns + scroll_bar + 2 * self.table.frameWidth()

    def sizeHint(self) -> QSize:
        return QSize(self._table_width, super().sizeHint().height())

    def populate(self, recordings: list[Recording]) -> None:
        self._fill_rows(recordings)
        self.caption.setText(_total(recordings))
        self._pages.setCurrentIndex(1)

    def placeholder(self, text: str) -> None:
        """Replace any recordings with a message."""
        self.table.setRowCount(0)
        self.caption.clear()
        self.empty_label.setText(text)
        self._pages.setCurrentWidget(self.empty_label)

    def _fill_rows(self, recordings: list[Recording]) -> None:
        self.table.setRowCount(len(recordings))
        for row, recording in enumerate(recordings):
            for column, text in enumerate(_cells(recording)):
                self.table.setItem(row, column, _item(COLUMNS[column], text))

from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from amcrest_downloader.models import Recording
from amcrest_downloader.units import format_count, format_size

COLUMNS = ("Start", "End", "Duration", "Size")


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


def _total(recordings: list[Recording]) -> str:
    duration = _format_duration(sum(r.duration_seconds for r in recordings))
    size = format_size(sum(r.file_size for r in recordings))
    return f"Total for {format_count(len(recordings), 'recording')}: {duration}, {size}"


class Results(QWidget):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.caption = QLabel()
        self.caption.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.table)
        layout.addWidget(self.caption)

    def populate(self, recordings: list[Recording]) -> None:
        self.table.setRowCount(len(recordings))
        for row, recording in enumerate(recordings):
            for column, text in enumerate(_cells(recording)):
                self.table.setItem(row, column, QTableWidgetItem(text))
        self.caption.setText(_total(recordings))

    def clear(self) -> None:
        self.table.setRowCount(0)
        self.caption.clear()

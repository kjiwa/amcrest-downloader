from dataclasses import dataclass, replace
from datetime import datetime, time
from pathlib import Path

from PySide6.QtCore import QDateTime, QSettings, QSize, QStandardPaths, Qt, QTimeZone, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QStyle,
    QStyleOptionFrame,
    QVBoxLayout,
    QWidget,
)

from amcrest_downloader import job
from amcrest_downloader.gui.cameras import Camera, CameraPicker
from amcrest_downloader.merger import VideoMerger
from amcrest_downloader.models import TimeRange


@dataclass(frozen=True)
class Request:
    host: str
    username: str
    password: str
    ssl: bool
    verify_ssl: bool
    channel: int
    time_range: TimeRange
    output_dir: Path
    output_format: str
    keep_files: bool


def _group(title: str) -> tuple[QGroupBox, QFormLayout]:
    box = QGroupBox(title)
    layout = QFormLayout(box)
    layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    return box, layout


def _align_labels(layouts: list[QFormLayout]) -> None:
    """Give every layout the same label column, so their fields line up."""
    items = (
        (layout, layout.itemAt(row, QFormLayout.ItemRole.LabelRole))
        for layout in layouts
        for row in range(layout.rowCount())
    )
    labels = [(layout, item.widget()) for layout, item in items if item is not None]
    widest = max(label.sizeHint().width() for _, label in labels)
    for layout, label in labels:
        label.setMinimumWidth(widest)
        # A widened label keeps its own alignment, not the layout's.
        label.setAlignment(layout.labelAlignment() | Qt.AlignmentFlag.AlignVCenter)


def _fit_placeholder(edit: QLineEdit) -> None:
    # The extra character covers the line edit's inner margin.
    text_width = edit.fontMetrics().horizontalAdvance(edit.placeholderText() + "x")
    option = QStyleOptionFrame()
    edit.initStyleOption(option)
    content = QSize(text_width, edit.fontMetrics().height())
    size = edit.style().sizeFromContents(QStyle.ContentsType.CT_LineEdit, option, content, edit)
    edit.setMinimumWidth(size.width())


def _date_time_edit(value: datetime) -> QDateTimeEdit:
    edit = QDateTimeEdit()
    # The values are camera wall-clock time, so the computer's DST gap must not shift them.
    edit.setTimeZone(QTimeZone.utc())
    edit.setDateTime(QDateTime(value.date(), value.time(), QTimeZone.utc()))
    edit.setCalendarPopup(True)
    edit.setDisplayFormat("yyyy-MM-dd HH:mm")
    return edit


class Form(QWidget):
    search_inputs_changed = Signal()

    def __init__(self, settings: QSettings, parent: QWidget | None = None):
        super().__init__(parent)
        self._settings = settings
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        groups = (self._camera_group(), self._time_group(), self._output_group())
        for group in groups:
            layout.addWidget(group)
        _align_labels([group.layout() for group in groups])
        self._connect_search_inputs()
        self.update_output_caption()

    def _camera_group(self) -> QGroupBox:
        self.host = QLineEdit()
        self.host.setPlaceholderText("192.168.1.108 or camera.local:8443")
        _fit_placeholder(self.host)
        self.username = QLineEdit()
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.ssl = QCheckBox("Use HTTPS")
        self.verify_ssl = QCheckBox("Verify certificate")
        self.verify_ssl.setChecked(True)
        self.host.textChanged.connect(self._update_verify_ssl)
        self.ssl.toggled.connect(self._update_verify_ssl)
        self._update_verify_ssl()
        self.channel = QSpinBox()
        self.channel.setRange(0, 999)
        self.picker = self._camera_picker()

        box, layout = _group("Camera")
        layout.addRow("Saved", self.picker)
        layout.addRow("Host", self.host)
        layout.addRow("Username", self.username)
        layout.addRow("Password", self.password)
        layout.addRow("", self.ssl)
        layout.addRow("", self.verify_ssl)
        layout.addRow("Channel", self.channel)
        return box

    def _camera_picker(self) -> CameraPicker:
        picker = CameraPicker(self._settings, self.camera)
        picker.chosen.connect(self._apply_camera)
        for signal in (
            self.host.textChanged,
            self.username.textChanged,
            self.ssl.toggled,
            self.verify_ssl.toggled,
            self.channel.valueChanged,
        ):
            signal.connect(lambda: picker.match(self.camera()))
        return picker

    def camera(self) -> Camera:
        return Camera(**{key: read() for key, (read, _, _) in self._camera_fields().items()})

    def _apply_camera(self, camera: Camera) -> None:
        # A password is never sent to a camera it was not typed for.
        # Only the channel can differ: host, login, and transport security must match.
        if replace(self.camera(), channel=camera.channel) != camera:
            self.password.clear()
        for key, (_, write, _) in self._camera_fields().items():
            write(getattr(camera, key))
        self.focus_first_empty()

    def _uses_https(self) -> bool:
        host = self.host.text().strip().lower()
        return self.ssl.isChecked() or host.startswith("https://")

    def _update_verify_ssl(self) -> None:
        self.verify_ssl.setEnabled(self._uses_https())

    def _time_group(self) -> QGroupBox:
        now = datetime.now().replace(second=0, microsecond=0)
        self.start = _date_time_edit(datetime.combine(now.date(), time.min))
        self.end = _date_time_edit(now)

        box, layout = _group("Time range")
        layout.addRow("Start", self.start)
        layout.addRow("End", self.end)
        layout.addRow("", QLabel("Camera local time"))
        return box

    def _output_group(self) -> QGroupBox:
        self.output_format = QComboBox()
        self.output_format.addItems(sorted(VideoMerger.SUPPORTED_FORMATS))
        self.output_format.setCurrentText("mp4")
        self.keep_files = QCheckBox("Keep segments")
        self.output_caption = QLabel()
        self.output_caption.setWordWrap(True)

        box, layout = _group("Output")
        layout.addRow("Folder", self._folder_row())
        layout.addRow("Format", self.output_format)
        layout.addRow("", self.keep_files)
        layout.addRow("", self.output_caption)
        for signal in (
            self.start.dateTimeChanged,
            self.folder.textChanged,
            self.output_format.currentTextChanged,
        ):
            signal.connect(self.update_output_caption)
        return box

    def _folder_row(self) -> QHBoxLayout:
        downloads = QStandardPaths.StandardLocation.DownloadLocation
        self.folder = QLineEdit()
        self.folder.setReadOnly(True)
        self.folder.textChanged.connect(self.folder.setToolTip)
        self.folder.setText(QStandardPaths.writableLocation(downloads))
        choose = QPushButton("Choose…")
        choose.clicked.connect(self._choose_folder)

        row = QHBoxLayout()
        row.addWidget(self.folder)
        row.addWidget(choose)
        return row

    def _choose_folder(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Output folder", self.folder.text())
        if chosen:
            self.folder.setText(chosen)

    def _connect_search_inputs(self) -> None:
        for signal in (
            self.host.textChanged,
            self.username.textChanged,
            self.password.textChanged,
            self.ssl.toggled,
            self.verify_ssl.toggled,
            self.channel.valueChanged,
            self.start.dateTimeChanged,
            self.end.dateTimeChanged,
        ):
            signal.connect(self.search_inputs_changed)

    def update_output_caption(self) -> None:
        start = self.start.dateTime().toPython()
        name = job.default_output_name(TimeRange(start, start), self.output_format.currentText())
        output_file = job.unused_path(Path(self.folder.text()) / name)
        self.output_caption.setText(f"Saves as {output_file.name}")

    def request(self) -> Request:
        self._require_fields()
        return Request(
            host=self.host.text().strip(),
            username=self.username.text().strip(),
            password=self.password.text(),
            ssl=self.ssl.isChecked(),
            verify_ssl=self.verify_ssl.isChecked() or not self._uses_https(),
            channel=self.channel.value(),
            time_range=TimeRange(self.start.dateTime().toPython(), self.end.dateTime().toPython()),
            output_dir=Path(self.folder.text()),
            output_format=self.output_format.currentText(),
            keep_files=self.keep_files.isChecked(),
        )

    def focus_first_empty(self) -> None:
        missing = self._first_empty_field()
        if missing:
            _, field = missing
            field.setFocus()

    def _require_fields(self) -> None:
        missing = self._first_empty_field()
        if missing:
            label, field = missing
            field.setFocus()
            raise ValueError(f"{label} is required.")

    def _first_empty_field(self) -> tuple[str, QLineEdit] | None:
        required = (
            ("Host", self.host),
            ("Username", self.username),
            ("Password", self.password),
            ("Folder", self.folder),
        )
        return next(((label, f) for label, f in required if not f.text().strip()), None)

    def load(self) -> None:
        for key, (_, write, kind) in self._persisted_fields().items():
            if self._settings.contains(key):
                write(self._settings.value(key, type=kind))

    def save(self) -> None:
        for key, (read, _, _) in self._persisted_fields().items():
            self._settings.setValue(key, read())

    def _persisted_fields(self) -> dict:
        """Setting key to (getter, setter, type). The password is never stored."""
        return {**self._camera_fields(), **self._output_fields()}

    def _camera_fields(self) -> dict:
        """The keys are the fields of Camera."""
        return {
            "host": (self.host.text, self.host.setText, str),
            "username": (self.username.text, self.username.setText, str),
            "ssl": (self.ssl.isChecked, self.ssl.setChecked, bool),
            "verify_ssl": (self.verify_ssl.isChecked, self.verify_ssl.setChecked, bool),
            "channel": (self.channel.value, self.channel.setValue, int),
        }

    def _output_fields(self) -> dict:
        return {
            "output_dir": (self.folder.text, self.folder.setText, str),
            "output_format": (
                self.output_format.currentText,
                self.output_format.setCurrentText,
                str,
            ),
            "keep_files": (self.keep_files.isChecked, self.keep_files.setChecked, bool),
        }

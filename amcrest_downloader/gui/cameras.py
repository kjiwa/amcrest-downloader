from collections.abc import Callable, Container
from dataclasses import asdict, dataclass, fields

from PySide6.QtCore import QSettings, Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QInputDialog, QPushButton, QWidget

# An array, because a name can hold "/", which separates groups in a settings key.
ARRAY = "cameras"


@dataclass(frozen=True)
class Camera:
    host: str
    username: str
    ssl: bool
    verify_ssl: bool
    channel: int


def read_cameras(settings: QSettings) -> dict[str, Camera]:
    cameras = {}
    for index in range(settings.beginReadArray(ARRAY)):
        settings.setArrayIndex(index)
        values = {f.name: settings.value(f.name, type=f.type) for f in fields(Camera)}
        cameras[settings.value("name", type=str)] = Camera(**values)
    settings.endArray()
    return cameras


def write_cameras(settings: QSettings, cameras: dict[str, Camera]) -> None:
    # Writing a shorter array leaves the old entries behind.
    settings.remove(ARRAY)
    settings.beginWriteArray(ARRAY)
    for index, (name, camera) in enumerate(cameras.items()):
        settings.setArrayIndex(index)
        for key, value in {"name": name, **asdict(camera)}.items():
            settings.setValue(key, value)
    settings.endArray()


def _default_name(camera: Camera, taken: Container[str]) -> str:
    host = camera.host.strip()
    base = f"{host} channel {camera.channel}" if camera.channel else host
    name, number = base, 1
    while name in taken:
        number += 1
        name = f"{base} ({number})"
    return name


class CameraPicker(QWidget):
    chosen = Signal(Camera)

    def __init__(
        self, settings: QSettings, current: Callable[[], Camera], parent: QWidget | None = None
    ):
        super().__init__(parent)
        self._settings = settings
        self._current = current
        self._cameras = read_cameras(settings)
        self._build_layout()
        self._show_cameras()

    def _build_layout(self) -> None:
        self.combo = QComboBox()
        # Neither a long name nor the placeholder changes the width of the search pane.
        self.combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.combo.setMinimumContentsLength(12)
        self.save_button = QPushButton("Save…")
        self.delete_button = QPushButton("Delete")
        self.combo.activated.connect(self._choose)
        self.combo.currentIndexChanged.connect(self._update_delete)
        self.combo.currentTextChanged.connect(self.combo.setToolTip)
        self.save_button.clicked.connect(self._save)
        self.delete_button.clicked.connect(self._delete)

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.combo, stretch=1)
        row.addWidget(self.save_button)
        row.addWidget(self.delete_button)

    def match(self, camera: Camera) -> None:
        """Select the saved camera with these values, if there is one."""
        self.save_button.setEnabled(bool(camera.host.strip()))
        names = (name for name, saved in self._cameras.items() if saved == camera)
        self.combo.setCurrentIndex(self.combo.findText(next(names, "")))

    def _choose(self, index: int) -> None:
        name = self.combo.itemText(index)
        self.chosen.emit(self._cameras[name])
        # Filling the fields selects the first equal camera, which can have another name.
        self.combo.setCurrentText(name)

    def _save(self) -> None:
        camera = self._current()
        suggestion = self.combo.currentText() or _default_name(camera, self._cameras)
        name, accepted = QInputDialog.getText(self, "Save camera", "Name", text=suggestion)
        name = name.strip()
        if accepted and name:
            self._cameras[name] = camera
            self._store()
            self.combo.setCurrentText(name)

    def _delete(self) -> None:
        del self._cameras[self.combo.currentText()]
        self._store()

    def _store(self) -> None:
        write_cameras(self._settings, self._cameras)
        self._show_cameras()

    def _show_cameras(self) -> None:
        self.combo.clear()
        self.combo.addItems(list(self._cameras))
        hint = "Choose…" if self._cameras else "None saved"
        self.combo.setPlaceholderText(hint)
        self.match(self._current())
        self._update_delete()

    def _update_delete(self) -> None:
        self.delete_button.setEnabled(self.combo.currentIndex() >= 0)

"""Write packaging/icon.icns and packaging/icon.ico, the installed app's icon. Needs macOS."""

import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPolygonF

ROOT = Path(__file__).resolve().parent.parent
ICNS = ROOT / "packaging" / "icon.icns"
ICO = ROOT / "packaging" / "icon.ico"

CANVAS = 1024
TOP = QColor("#3b7cf0")
BOTTOM = QColor("#15378a")
GLYPH = QColor("#ffffff")
ARROW = QColor("#1d4aa8")

# macOS draws its own shadow around a tile inset from the canvas; Windows icons fill it.
MACOS_MARGIN = 100
WINDOWS_MARGIN = 32
ICO_SIZES = (16, 24, 32, 48, 64, 256)


def _draw_tile(painter: QPainter, margin: int) -> None:
    side = CANVAS - 2 * margin
    gradient = QLinearGradient(0, margin, 0, margin + side)
    gradient.setColorAt(0, TOP)
    gradient.setColorAt(1, BOTTOM)
    painter.setBrush(gradient)
    radius = side * 0.225
    painter.drawRoundedRect(QRectF(margin, margin, side, side), radius, radius)


def _draw_camera(painter: QPainter) -> None:
    painter.setBrush(GLYPH)
    painter.drawRoundedRect(QRectF(212, 322, 430, 380), 68, 68)
    lens = [(676, 450), (812, 362), (812, 662), (676, 574)]
    painter.drawPolygon(QPolygonF([QPointF(x, y) for x, y in lens]))


def _draw_arrow(painter: QPainter) -> None:
    painter.setBrush(ARROW)
    painter.drawRoundedRect(QRectF(391, 392, 72, 146), 16, 16)
    head = [(313, 510), (541, 510), (427, 632)]
    painter.drawPolygon(QPolygonF([QPointF(x, y) for x, y in head]))


def render(size: int, margin: int) -> QImage:
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.scale(size / CANVAS, size / CANVAS)
    _draw_tile(painter, margin)
    _draw_camera(painter)
    _draw_arrow(painter)
    painter.end()
    return image


def _save(image: QImage, path: Path) -> None:
    if not image.save(str(path)):
        raise SystemExit(f"Could not write {path}")


def _write_icns() -> None:
    with tempfile.TemporaryDirectory(prefix="amcrest-") as temp_dir:
        iconset = Path(temp_dir) / "icon.iconset"
        iconset.mkdir()
        for points in (16, 32, 128, 256, 512):
            _save(render(points, MACOS_MARGIN), iconset / f"icon_{points}x{points}.png")
            _save(render(points * 2, MACOS_MARGIN), iconset / f"icon_{points}x{points}@2x.png")
        subprocess.run(["iconutil", "-c", "icns", "-o", str(ICNS), str(iconset)], check=True)


def _png(image: QImage) -> bytes:
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise SystemExit("Could not encode the icon")
    return bytes(buffer.data())


def _write_ico() -> None:
    """Qt's ICO writer keeps one size, which Windows would shrink to fit the taskbar."""
    images = [_png(render(size, WINDOWS_MARGIN)) for size in ICO_SIZES]
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = len(header) + 16 * len(images)
    entries = b""
    for size, data in zip(ICO_SIZES, images, strict=True):
        # The format stores a side of 256 as 0.
        side = size % 256
        entries += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    ICO.write_bytes(header + entries + b"".join(images))


def main() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QGuiApplication(sys.argv)
    ICNS.parent.mkdir(exist_ok=True)
    _write_icns()
    _write_ico()
    app.quit()
    print(f"Wrote {ICNS.relative_to(ROOT)} and {ICO.relative_to(ROOT)}")


if __name__ == "__main__":
    main()

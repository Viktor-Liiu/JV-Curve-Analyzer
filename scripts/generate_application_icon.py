"""Generate a deterministic multi-resolution Windows icon from the owned SVG.

This script uses only PySide6/Qt already required by the application. It writes to the
single package resource path declared below and never downloads or reads external assets.
"""

from __future__ import annotations

import struct
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SVG_PATH = PROJECT_ROOT / "src" / "jv_curve_analyzer" / "resources" / "jv_curve_analyzer.svg"
ICO_PATH = PROJECT_ROOT / "src" / "jv_curve_analyzer" / "resources" / "jv_curve_analyzer.ico"
ICON_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def _render_png(renderer: QSvgRenderer, size: int) -> bytes:
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    renderer.render(painter, QRectF(0, 0, size, size))
    painter.end()

    payload = QByteArray()
    buffer = QBuffer(payload)
    if not buffer.open(QIODevice.OpenModeFlag.WriteOnly) or not image.save(buffer, "PNG"):
        raise RuntimeError(f"Qt could not encode the {size}px icon image")
    return bytes(payload)


def generate_icon() -> Path:
    """Render the package SVG and write the matching multi-resolution ICO."""
    renderer = QSvgRenderer(str(SVG_PATH))
    if not renderer.isValid():
        raise RuntimeError(f"Invalid SVG application icon: {SVG_PATH}")

    images = [(size, _render_png(renderer, size)) for size in ICON_SIZES]
    directory_size = 6 + 16 * len(images)
    offset = directory_size
    entries: list[bytes] = []
    payloads: list[bytes] = []
    for size, payload in images:
        dimension = 0 if size == 256 else size
        entries.append(
            struct.pack(
                "<BBBBHHII",
                dimension,
                dimension,
                0,
                0,
                1,
                32,
                len(payload),
                offset,
            )
        )
        payloads.append(payload)
        offset += len(payload)

    ICO_PATH.parent.mkdir(parents=True, exist_ok=True)
    ICO_PATH.write_bytes(
        struct.pack("<HHH", 0, 1, len(images)) + b"".join(entries) + b"".join(payloads)
    )
    return ICO_PATH


if __name__ == "__main__":
    print(generate_icon())

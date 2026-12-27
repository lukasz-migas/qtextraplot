"""QtLegend next to a tissue segmentation.

Click a tissue to hide it in the image, double click it to see it alone, and move over it to dim the others.
"""

from __future__ import annotations

import numpy as np
import qtextra.helpers as hp
from qtextra.config import THEMES
from qtpy.QtCore import QRectF, QSize, Qt
from qtpy.QtGui import QColor, QImage, QPainter, QPaintEvent
from qtpy.QtWidgets import QApplication, QWidget

from qtextraplot.widgets import LegendItem, QtLegend

PIXEL_SIZE_UM = 50
TISSUES = {
    1: ("Cortex", "#4E79A7"),
    2: ("Outer medulla", "#F28E2B"),
    3: ("Inner medulla", "#59A14F"),
    4: ("Pelvis", "#EDC948"),
    5: ("Tumour", "#E15759"),
    6: ("Necrosis", "#9C755F"),
    7: ("Capsule and surrounding fat", "#B07AA1"),
}


def make_label_map(height: int = 260, width: int = 340) -> np.ndarray:
    """Return a kidney-like section with one class per pixel, 0 is off-tissue."""
    y, x = np.mgrid[-1 : 1 : height * 1j, -1.3 : 1.3 : width * 1j]
    angle = np.arctan2(y, x)
    wobble = 0.02 * np.sin(5 * angle) + 0.012 * np.sin(11 * angle + 1)
    # the notch on the right gives the kidney its shape
    notch = 0.5 * np.exp(-(((x - 1.0) / 0.5) ** 2) - (y / 0.35) ** 2)
    radius = np.hypot(x / 1.2, y / 0.92) + wobble + notch
    labels = np.zeros((height, width), dtype=np.uint8)
    for value, limit in ((7, 0.98), (1, 0.93), (2, 0.66), (3, 0.45), (4, 0.2)):
        labels[radius < limit] = value
    tumour = np.hypot(x + 0.62, y + 0.32) + 0.04 * np.sin(7 * angle)
    labels[(tumour < 0.3) & (labels > 0)] = 5
    labels[(tumour < 0.12) & (labels > 0)] = 6
    return labels


class SegmentationImage(QWidget):
    """Label map drawn with the colours and the visibility of the legend."""

    def __init__(self, parent: QWidget, labels: np.ndarray) -> None:
        super().__init__(parent)
        self.labels = labels
        self.image = QImage()
        self.setMinimumSize(220, 170)

    def sizeHint(self) -> QSize:
        """Two screen units per pixel of the label map."""
        return QSize(2 * self.labels.shape[1], 2 * self.labels.shape[0])

    def show_items(self, items: list[LegendItem], highlighted: int | None) -> None:
        """Colour the visible classes and dim all but the highlighted one."""
        lut = np.zeros((256, 4), dtype=np.uint8)
        for item in items:
            alpha = 0 if not item.visible else 255 if highlighted in (None, item.key) else 60
            lut[item.key] = (*QColor(item.color).getRgb()[:3], alpha)
        rgba = lut[self.labels]
        height, width = self.labels.shape
        self.image = QImage(rgba.tobytes(), width, height, 4 * width, QImage.Format.Format_RGBA8888).copy()
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        """Draw the image as large as it fits."""
        size = self.image.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        rect = QRectF((self.width() - size.width()) / 2, 0, size.width(), size.height())
        QPainter(self).drawImage(rect, self.image)


app = QApplication([])
window = QWidget()
window.setWindowTitle("Kidney section, tissue segmentation")

labels = make_label_map()
counts = np.bincount(labels.ravel(), minlength=8)
image = SegmentationImage(window, labels)
legend = QtLegend(
    window,
    [LegendItem(key, name, color, count=int(counts[key]), visible=key != 7) for key, (name, color) in TISSUES.items()],
    orientation="vertical",
    title="Tissue classes",
    colors_editable=True,
)
status = hp.make_label(window, "")
hovered: int | None = None


def refresh(*_: object) -> None:
    """Redraw the image and describe what is shown."""
    items = legend.items()
    # a hidden class cannot be highlighted, dimming the rest would only confuse
    highlighted = hovered if hovered in legend.visible_keys() else None
    image.show_items(items, highlighted)
    shown = [item for item in items if item.visible and highlighted in (None, item.key)]
    area = sum(item.count for item in shown) * (PIXEL_SIZE_UM / 1000) ** 2
    name = shown[0].label if highlighted is not None else f"{len(shown)} of {len(items)} classes shown"
    status.setText(f"{name}, {area:.1f} mm2")


def on_hovered(key: int | None) -> None:
    """Highlight the class under the pointer."""
    global hovered
    hovered = key
    refresh()


legend.evt_visibility_changed.connect(refresh)
legend.evt_color_changed.connect(refresh)
legend.evt_hovered.connect(on_hovered)
refresh()

hp.make_v_layout(
    hp.make_h_layout(image, legend, stretch_id=0, spacing=12, margin=0),
    status,
    stretch_id=0,
    spacing=8,
    margin=12,
    parent=window,
)
THEMES.apply(window)
window.resize(760, 420)
window.setFocus()
window.show()
app.exec()

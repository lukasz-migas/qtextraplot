"""Model subscriptions owned by Napari popups end when Qt dismisses them."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from pytestqt.qtbot import QtBot
from qtpy.QtCore import QCoreApplication, QEvent, Qt
from qtpy.QtWidgets import QWidget

pytest.importorskip("napari")

from qtextraplot._napari.component_controls.qt_camera_controls import QtCameraControls
from qtextraplot._napari.component_controls.qt_crosshair_controls import QtCrosshairControls
from qtextraplot._napari.component_controls.qt_layer_name_overlay_controls import QtLayerNameOverlayControls
from qtextraplot._napari.component_controls.qt_legend_controls import QtLegendControls
from qtextraplot._napari.component_controls.qt_object_outline_controls import QtObjectOutlineControls
from qtextraplot._napari.component_controls.qt_scalebar_controls import QtScaleBarControls
from qtextraplot._napari.component_controls.qt_text_overlay_controls import QtTextOverlayControls
from qtextraplot._napari.image.components.viewer_model import Viewer
from qtextraplot._napari.image.extract import ImageLabelsROIExtractPopup, ImageShapesROIExtractPopup


def _listener_counts(*groups: Any) -> list[int]:
    counts = []
    for group in groups:
        if hasattr(group, "emitters"):
            counts.extend(len(emitter.callbacks) for emitter in group.emitters.values())
        else:
            counts.extend(len(group[field]) for field in group)
    return counts


@pytest.mark.parametrize("dismissal", ["qt-close", "escape", "parent"])
@pytest.mark.parametrize(
    "popup_class",
    [
        QtCameraControls,
        QtCrosshairControls,
        QtLayerNameOverlayControls,
        QtLegendControls,
        QtObjectOutlineControls,
        QtScaleBarControls,
        QtTextOverlayControls,
    ],
)
def test_image_popup_disconnects(qtbot: QtBot, popup_class: type[QWidget], dismissal: str) -> None:
    viewer = Viewer()
    viewer.dims.ndisplay = 3
    layer = viewer.add_image(np.zeros((3, 3)))
    legend = viewer.set_legend([{"label": "Sample"}])
    outlines = viewer.set_object_outlines(np.array([[0, 0], [1, 1]]), target_layer=layer)
    groups = (
        viewer.layers.events,
        layer.name_overlay.events,
        viewer.canvas.overlays.events,
        viewer.scene.overlays.events,
        viewer.scene.camera.events,
        viewer.canvas.overlays.scale_bar.events,
        viewer.canvas.overlays.text.events,
        viewer.cross_hair.events,
        legend.events,
        outlines.events,
        outlines.outlines[0].events,
    )
    baseline = _listener_counts(*groups)
    parent = QWidget()
    popup = popup_class(viewer, parent)
    assert _listener_counts(*groups) != baseline
    popup.show()

    if dismissal == "escape":
        qtbot.keyClick(popup, Qt.Key.Key_Escape)
    elif dismissal == "qt-close":
        QWidget.close(popup)
    else:
        parent.deleteLater()
    QCoreApplication.sendPostedEvents(parent if dismissal == "parent" else popup, QEvent.Type.DeferredDelete)

    assert _listener_counts(*groups) == baseline


def test_outline_popup_disconnects_replaced_outlines(qtbot: QtBot) -> None:
    viewer = Viewer()
    layer = viewer.add_image(np.zeros((3, 3)))
    overlay = viewer.set_object_outlines(np.array([[0, 0], [1, 1]]), target_layer=layer)
    previous = overlay.outlines[0]
    baseline = _listener_counts(previous.events)
    popup = QtObjectOutlineControls(viewer)
    assert _listener_counts(previous.events) != baseline

    try:
        overlay.set_outlines(np.array([[1, 1], [2, 2]]))
        assert _listener_counts(previous.events) == baseline
    finally:
        popup.close()
        QCoreApplication.sendPostedEvents(popup, QEvent.Type.DeferredDelete)


class _ImageView:
    def __init__(self, viewer: Viewer) -> None:
        self.viewer = viewer
        self.widget = SimpleNamespace(viewerToolbar=SimpleNamespace())


@pytest.mark.parametrize("dismissal", ["close", "parent"])
@pytest.mark.parametrize("popup_class", [ImageLabelsROIExtractPopup, ImageShapesROIExtractPopup])
def test_roi_popup_disconnects(qtbot: QtBot, popup_class: type[QWidget], dismissal: str) -> None:
    viewer = Viewer()
    view = _ImageView(viewer)
    layer = (
        viewer.add_labels(np.zeros((3, 3), dtype=int))
        if popup_class is ImageLabelsROIExtractPopup
        else viewer.add_shapes()
    )
    groups = (viewer.events, viewer.layers.events, viewer.layers.selection.events, layer.events)
    baseline = _listener_counts(*groups)
    parent = QWidget()
    popup = popup_class(parent, view, layer)
    assert _listener_counts(*groups) != baseline

    if dismissal == "close":
        popup.close()
        QCoreApplication.sendPostedEvents(popup, QEvent.Type.DeferredDelete)
    else:
        parent.deleteLater()
        QCoreApplication.sendPostedEvents(parent, QEvent.Type.DeferredDelete)

    assert _listener_counts(*groups) == baseline

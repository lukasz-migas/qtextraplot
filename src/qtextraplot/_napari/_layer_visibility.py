"""Visibility controls shared by the image and line layer lists."""

from __future__ import annotations

from typing import TYPE_CHECKING
from weakref import WeakKeyDictionary

import qtextra.helpers as hp
from qtpy.QtCore import Qt
from qtpy.QtGui import QKeySequence
from qtpy.QtWidgets import QShortcut

if TYPE_CHECKING:
    from napari._qt.containers import QtLayerList
    from napari.components import LayerList
    from napari.layers import Layer
    from qtpy.QtWidgets import QWidget


def bind_layer_visibility_shortcut(widget: QtLayerList, layers: LayerList) -> None:
    """Toggle selected layers with Space when the layer list has focus."""
    shortcut = QShortcut(QKeySequence(Qt.Key.Key_Space), widget)
    shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
    shortcut.setAutoRepeat(False)
    shortcut.activated.connect(layers.toggle_selected_visibility)


class LayerVisibilityButtons:
    """Create the toolbar buttons and retain visibility while selection is soloed."""

    def __init__(self, parent: QWidget, layers: LayerList) -> None:
        self._layers = layers
        self._saved_visibility: WeakKeyDictionary[Layer, bool] | None = None
        self.hide_btn = hp.make_qta_btn(
            parent,
            "visible_on",
            tooltip="Show or hide all layers",
            properties={"layer_button": True},
            func=self._toggle_all,
        )
        self.solo_btn = hp.make_qta_btn(
            parent,
            "target",
            checkable=True,
            checked_icon_name="mdi.bullseye-arrow",
            properties={"layer_button": True},
            func=self._toggle_solo,
        )
        self.hide_btn.set_qta_size_preset("normal")
        self.solo_btn.set_qta_size_preset("normal")
        layers.selection.events.changed.connect(self._update_solo_button)
        self._update_solo_button()

    def _toggle_all(self) -> None:
        self._saved_visibility = None
        visible = not any(layer.visible for layer in self._layers)
        for layer in self._layers:
            layer.visible = visible
        self._update_solo_button()

    def _toggle_solo(self) -> None:
        if self._saved_visibility is not None:
            saved_visibility = self._saved_visibility
            self._saved_visibility = None
            for layer in self._layers:
                if layer in saved_visibility:
                    layer.visible = saved_visibility[layer]
        elif selection := set(self._layers.selection):
            self._saved_visibility = WeakKeyDictionary({layer: layer.visible for layer in self._layers})
            for layer in self._layers:
                layer.visible = layer in selection
        self._update_solo_button()

    def _update_solo_button(self) -> None:
        soloed = self._saved_visibility is not None
        self.solo_btn.setChecked(soloed)
        self.solo_btn.setEnabled(soloed or bool(self._layers.selection))
        self.solo_btn.setToolTip("Restore layer visibility" if soloed else "Solo selected layers")

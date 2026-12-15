"""Tests for keyboard and toolbar visibility controls."""

from __future__ import annotations

import pytest
from pytestqt.qtbot import QtBot
from qtpy.QtCore import Qt

from qtextraplot._napari.image.wrapper import NapariImageView
from qtextraplot._napari.line.wrapper import NapariLineView


@pytest.mark.parametrize("view_type", [NapariImageView, NapariLineView], ids=["image", "line"])
def test_layer_visibility_controls(
    qtbot: QtBot,
    _mock_opengl_capabilities: None,
    view_type: type[NapariImageView | NapariLineView],
) -> None:
    view = view_type(connect_theme=False)
    widget = view.widget
    qtbot.addWidget(widget)
    widget.show()
    qtbot.waitExposed(widget)
    layers = view.viewer.layers
    first = view.viewer.add_points([[0, 0]])
    second = view.viewer.add_points([[1, 1]], visible=False)
    third = view.viewer.add_points([[2, 2]])

    widget.on_open_controls_dialog()
    layer_list = widget.layers
    dialog = layer_list.window()
    with qtbot.waitActive(dialog):
        dialog.raise_()
        dialog.activateWindow()
    layer_list.setFocus()
    qtbot.waitUntil(layer_list.hasFocus)

    layers.selection.clear()
    qtbot.keyClick(layer_list, Qt.Key.Key_Space)
    assert [layer.visible for layer in layers] == [True, False, True]

    layers.selection.active = first
    qtbot.keyClick(layer_list, Qt.Key.Key_Space)
    assert [layer.visible for layer in layers] == [False, False, True]

    layers.selection.update([second, third])
    qtbot.keyClick(layer_list, Qt.Key.Key_Space)
    assert [layer.visible for layer in layers] == [True, True, False]

    layers.selection.active = second
    qtbot.mouseClick(widget.layerButtons.hide_btn, Qt.MouseButton.LeftButton)
    assert not any(layer.visible for layer in layers)
    qtbot.mouseClick(widget.layerButtons.hide_btn, Qt.MouseButton.LeftButton)
    assert all(layer.visible for layer in layers)
    assert layers.selection.active is second


@pytest.mark.parametrize("view_type", [NapariImageView, NapariLineView], ids=["image", "line"])
def test_solo_selection_restores_visibility(
    qtbot: QtBot,
    monkeypatch: pytest.MonkeyPatch,
    _mock_opengl_capabilities: None,
    view_type: type[NapariImageView | NapariLineView],
) -> None:
    view = view_type(connect_theme=False)
    widget = view.widget
    qtbot.addWidget(widget)
    layers = view.viewer.layers
    first = view.viewer.add_points([[0, 0]])
    second = view.viewer.add_points([[1, 1]], visible=False)
    third = view.viewer.add_points([[2, 2]])

    widget.on_open_controls_dialog()
    solo_btn = widget.layerButtons.solo_btn
    layers.selection.clear()
    assert not solo_btn.isEnabled()

    layers.selection.update([first, second])
    qtbot.mouseClick(solo_btn, Qt.MouseButton.LeftButton)
    assert solo_btn.isChecked()
    assert [layer.visible for layer in layers] == [True, True, False]

    layers.selection.clear()
    qtbot.mouseClick(solo_btn, Qt.MouseButton.LeftButton)
    assert not solo_btn.isChecked()
    assert not solo_btn.isEnabled()
    assert [layer.visible for layer in layers] == [True, False, True]

    layers.selection.active = second
    qtbot.mouseClick(solo_btn, Qt.MouseButton.LeftButton)
    assert [layer.visible for layer in layers] == [False, True, False]
    qtbot.mouseClick(widget.layerButtons.hide_btn, Qt.MouseButton.LeftButton)
    assert not solo_btn.isChecked()
    assert not any(layer.visible for layer in layers)
    assert layers.selection.active is second

    qtbot.mouseClick(solo_btn, Qt.MouseButton.LeftButton)
    # Layer removal flushes GL commands, which requires a context even offscreen.
    monkeypatch.setattr(widget.canvas._scene_canvas.context, "finish", lambda: None)
    layers.remove(third)
    added = view.viewer.add_points([[3, 3]])
    qtbot.mouseClick(solo_btn, Qt.MouseButton.LeftButton)
    assert [first.visible, second.visible, added.visible] == [False, False, True]

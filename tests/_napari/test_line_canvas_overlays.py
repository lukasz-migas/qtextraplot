"""Tests for overlay visuals and grid mode in qtextraplot's napari-plot line canvas."""

from __future__ import annotations

import pytest

pytest.importorskip("napari", reason="napari is not installed")
pytest.importorskip("napari_plot", reason="napari-plot is not installed")

from napari.components.overlays import TextOverlay
from qtpy.QtWidgets import QWidget

from qtextraplot._napari.line.wrapper import NapariLineView


@pytest.fixture
def view(qtbot, _mock_opengl_capabilities) -> NapariLineView:
    """Line view without toolbars."""
    parent = QWidget()
    qtbot.addWidget(parent)
    view = NapariLineView(parent, add_toolbars=False, connect_theme=False)
    qtbot.addWidget(view.widget)
    return view


def test_text_overlay_returns_first_cell_visual(view: NapariLineView) -> None:
    """`text_overlay` is the visual of the title text, one per overlay outside grid mode."""
    canvas = view.widget.canvas
    assert view.widget.text_overlay is canvas._overlay_to_visual[view.viewer.text_overlay][0]


def test_replacing_overlay_replaces_its_visual(view: NapariLineView) -> None:
    """Replacing an overlay under the same key closes the old visual and creates a new one."""
    canvas = view.widget.canvas
    first = TextOverlay(text="first", visible=True)
    view.viewer.canvas.overlays["note"] = first
    assert len(canvas._overlay_to_visual[first]) == 1

    second = TextOverlay(text="second", visible=True)
    view.viewer.canvas.overlays["note"] = second
    assert first not in canvas._overlay_to_visual
    assert canvas._overlay_to_visual[second][0].node.text == "second"

    del view.viewer.canvas.overlays["note"]
    assert second not in canvas._overlay_to_visual


def test_grid_mode_gives_each_line_a_cell(view: NapariLineView) -> None:
    """Grid mode works through the line view, with gridded overlays in every cell."""
    canvas = view.widget.canvas
    view.plot([0, 1, 2], [0, 1, 0], name="a", reuse=False)
    view.plot([0, 1, 2], [1, 0, 1], name="b", reuse=False)
    view.viewer.grid_lines.visible = True
    view.viewer.canvas.grid.enabled = True
    assert len(canvas._cells) == 2
    assert len(canvas._overlay_to_visual[view.viewer.grid_lines]) == 2

    view.viewer.canvas.grid.enabled = False
    assert len(canvas._cells) == 1

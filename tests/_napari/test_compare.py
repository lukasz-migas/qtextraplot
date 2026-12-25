"""Tests for the swipe, checkerboard and difference views of two image layers."""

from __future__ import annotations

import typing as ty

import numpy as np
import pytest
from napari._vispy.layers.tiled_image import TiledImageNode

from qtextraplot._napari.image._vispy.compare import (
    OPAQUE_GL_STATE,
    SUBTRACT_GL_STATE,
    CheckerboardFilter,
    DifferenceEncodeFilter,
    SwipeFilter,
)
from qtextraplot.napari import LayerComparison, NapariImageView


def _view(qtbot) -> NapariImageView:
    view = NapariImageView(add_dims=False, add_toolbars=False, allow_extraction=False)
    qtbot.addWidget(view.widget)
    return view


def _filters(comparison: LayerComparison) -> list[tuple[str, type]]:
    return [(layer.name, type(filt)) for layer, _node, filt in comparison._attached]


def test_modes_attach_filters_and_restore_layers(qtbot, _mock_opengl_capabilities) -> None:
    """Each mode attaches its filters to the right layer, and "none" gives blending back to napari."""
    view = _view(qtbot)
    bottom = view.viewer.add_image(np.zeros((8, 8), np.float32), name="bottom")
    top = view.viewer.add_image(np.ones((8, 8), np.float32), name="top", blending="additive")
    comparison = LayerComparison(view, bottom, top)
    top_visual = view.widget.canvas.layer_to_visual[top]
    assert comparison._attached == []

    comparison.mode = "swipe"
    # one filter per 2D node, since napari switches between the plain and the tiled node
    assert set(_filters(comparison)) == {("top", SwipeFilter)}
    assert "_on_blending_change" in top_visual.__dict__
    comparison.position = 0.25
    assert all(filt.position == 0.25 for *_rest, filt in comparison._attached)

    comparison.mode = "checkerboard"
    assert set(_filters(comparison)) == {("top", CheckerboardFilter)}
    comparison.tile_size = 4
    comparison.invert = True
    assert all(filt.tile_size == 4 and filt.invert for *_rest, filt in comparison._attached)

    comparison.mode = "difference"
    assert set(_filters(comparison)) == {("bottom", DifferenceEncodeFilter), ("top", DifferenceEncodeFilter)}
    bottom_visual = view.widget.canvas.layer_to_visual[bottom]
    # the bottom layer is drawn right after the top layer, also after napari reorders the layers
    assert bottom_visual.node.order > top_visual.node.order
    view.viewer.layers.move(0, 2)
    view.viewer.layers.move(1, 0)
    assert [layer.name for layer in view.viewer.layers] == ["bottom", "top"]
    assert bottom_visual.node.order > top_visual.node.order

    comparison.mode = "none"
    assert comparison._attached == []
    assert "_on_blending_change" not in top_visual.__dict__
    assert (bottom_visual.node.order, top_visual.node.order) == (0, 1)
    assert top.blending == "additive"

    with pytest.raises(ValueError, match="Invalid comparison mode"):
        comparison.mode = "blink"  # type: ignore[assignment]
    with pytest.raises(ValueError, match="positive"):
        comparison.tile_size = 0
    with pytest.raises(ValueError, match="Invalid orientation"):
        comparison.orientation = "diagonal"  # type: ignore[assignment]
    assert comparison.orientation == "vertical"


def test_removed_layer_ends_comparison(qtbot, _mock_opengl_capabilities) -> None:
    """Removing a compared layer restores the other one."""
    view = _view(qtbot)
    bottom = view.viewer.add_image(np.zeros((8, 8), np.float32), name="bottom")
    top = view.viewer.add_image(np.ones((8, 8), np.float32), name="top")
    comparison = LayerComparison(view, bottom, top)
    comparison.mode = "difference"
    view.viewer.layers.remove(top)
    assert comparison.layers == (bottom, None)
    assert comparison._attached == []
    assert "_on_blending_change" not in view.widget.canvas.layer_to_visual[bottom].__dict__

    comparison.set_layers(bottom, view.viewer.add_image(np.ones((8, 8), np.float32), name="new top"))
    assert {name for name, _kind in _filters(comparison)} == {"bottom", "new top"}
    comparison.close()
    assert comparison._attached == []


def test_blending_override_survives_napari_updates(qtbot, _mock_opengl_capabilities) -> None:
    """napari re-applies blending on visibility and order changes; the comparison keeps its own."""
    view = _view(qtbot)
    bottom = view.viewer.add_image(np.zeros((8, 8), np.float32), name="bottom")
    top = view.viewer.add_image(np.ones((8, 8), np.float32), name="top")
    comparison = LayerComparison(view, bottom, top)
    comparison.mode = "swipe"
    top_visual = view.widget.canvas.layer_to_visual[top]
    calls = []
    top_visual.node.set_gl_state = lambda **kwargs: calls.append(kwargs)  # type: ignore[method-assign]
    bottom.visible = False
    top.blending = "translucent"
    assert calls
    assert all(kwargs == OPAQUE_GL_STATE for kwargs in calls)


def test_3d_view_keeps_napari_blending(qtbot, _mock_opengl_capabilities) -> None:
    """The 3D nodes have no comparison filter, so their blending is not overridden."""
    view = _view(qtbot)
    bottom = view.viewer.add_image(np.zeros((8, 8), np.float32), name="bottom")
    top = view.viewer.add_image(np.ones((8, 8), np.float32), name="top")
    comparison = LayerComparison(view, bottom, top)
    comparison.mode = "difference"
    calls = []

    def _record() -> None:
        calls.clear()
        for layer in (bottom, top):
            node = view.widget.canvas.layer_to_visual[layer].node
            node.set_gl_state = lambda **kwargs: calls.append(kwargs)  # type: ignore[method-assign]
            layer.events.blending()

    view.viewer.dims.ndisplay = 3
    _record()
    assert len(calls) == 2
    assert OPAQUE_GL_STATE not in calls
    assert SUBTRACT_GL_STATE not in calls

    view.viewer.dims.ndisplay = 2
    _record()
    assert calls == [SUBTRACT_GL_STATE, OPAQUE_GL_STATE]


@pytest.mark.parametrize("tiled", [False, True])
def test_comparison_renders_expected_pixels(qtbot, tiled: bool) -> None:
    """The shaders compile and produce the expected colors (skipped where OpenGL rendering is unavailable)."""
    view = _view(qtbot)
    view.widget.resize(240, 240)
    view.widget.show()
    # the bottom layer is wider than the top layer, like a fixed image around a smaller moving image
    bottom = view.viewer.add_image(np.full((100, 140), 0.5, np.float32), contrast_limits=(0, 1), name="bottom")
    data = np.full((100, 100), 0.2, np.float32)
    data[:, :50] = 1.0
    top = view.viewer.add_image(data, contrast_limits=(0, 1), name="top", opacity=0.5, blending="additive")
    if tiled:
        # napari splits images above the texture size limit into tiles, so lower the limit
        for layer in (bottom, top):
            layer_node = view.widget.canvas.layer_to_visual[layer]._layer_node
            layer_node.MAX_TEXTURE_SIZE_2D = layer_node._tiledimage_node.tile_size = 40
            layer.data = layer.data.copy()
            assert isinstance(view.widget.canvas.layer_to_visual[layer].node, TiledImageNode)
    view.viewer.reset_view()
    canvas = view.widget.canvas._scene_canvas
    try:
        canvas.render()
    except Exception as exc:  # noqa: BLE001 - any OpenGL failure means this machine cannot render
        pytest.skip(f"OpenGL rendering is unavailable: {exc}")
    node = view.widget.canvas.layer_to_visual[bottom].node

    def pixel(y: float, x: float) -> tuple[int, ...]:
        """Color at data coordinate (y, x)."""
        qtbot.wait(10)
        image = canvas.render()
        ratio = image.shape[1] / canvas.size[0]
        cx, cy = node.get_transform("visual", "canvas").map([x, y])[:2]
        return tuple(int(v) for v in image[int(cy * ratio), int(cx * ratio), :3])

    def color(*rgb: int) -> ty.Any:
        """Expected color; rounding differs slightly between graphics drivers."""
        return pytest.approx(rgb, abs=2)

    before = pixel(50, 75)
    comparison = LayerComparison(view, bottom, top)
    comparison.mode = "swipe"
    # the top layer is drawn as is left of the line, the bottom layer right of it
    assert pixel(50, 30) == color(255, 255, 255)
    assert pixel(50, 75) == color(128, 128, 128)
    comparison.position = 0.75
    assert pixel(50, 60) == color(51, 51, 51)

    comparison.mode = "checkerboard"
    comparison.tile_size = 25
    assert pixel(10, 10) == color(255, 255, 255)  # square (0, 0) shows the top layer
    assert pixel(10, 35) == color(128, 128, 128)  # square (0, 1) shows the bottom layer
    assert pixel(35, 35) == color(255, 255, 255)
    comparison.invert = True
    assert pixel(10, 10) == color(128, 128, 128)

    comparison.mode = "difference"
    assert pixel(50, 25) == color(0, 128, 0)  # top brighter by 0.5
    assert pixel(50, 75) == color(77, 0, 77)  # bottom brighter by 0.3
    assert pixel(50, 120) == color(0, 0, 0)  # only the bottom layer has data here

    comparison.mode = "none"
    assert pixel(50, 75) == color(*before)  # back to additive blending at half opacity

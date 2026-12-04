"""Tests for the image cross-hair overlay."""

from __future__ import annotations

import pytest

napari = pytest.importorskip("napari", reason="napari is not installed")

from napari._vispy.utils.gl import BLENDING_MODES  # noqa: E402

from qtextraplot._napari._vispy.overlays.crosshair import VispyCrosshairOverlay  # noqa: E402
from qtextraplot._napari.components.overlays.crosshair import CrossHairOverlay  # noqa: E402
from qtextraplot._napari.image.wrapper import NapariImageView  # noqa: E402


def test_crosshair_drawn_without_depth_test() -> None:
    """The crosshair shares the image plane, so depth testing would hide it behind the image."""
    overlay = CrossHairOverlay()
    assert BLENDING_MODES[overlay.blending]["depth_test"] is False
    assert overlay.order >= 10**6


def test_crosshair_visual_applies_blending(qtbot, _mock_opengl_capabilities) -> None:
    """The vispy line must be created with depth test off, not only after a blending change."""
    view = NapariImageView(add_dims=False, add_toolbars=False, allow_extraction=False)
    qtbot.addWidget(view.widget)

    overlay = view.viewer.cross_hair
    overlay.visible = True  # napari only creates overlay visuals once they are visible
    visuals = view.widget.canvas._viewer_overlay_to_visual[overlay]
    assert visuals
    for visual in visuals:
        assert isinstance(visual, VispyCrosshairOverlay)
        for subvisual in visual.node._subvisuals:
            assert subvisual._vshare.gl_state.get("depth_test") is False

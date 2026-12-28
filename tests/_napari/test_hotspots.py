"""Tests for hiding hotspots in the image view."""

from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("napari", reason="napari is not installed")

from koyo.image import clip_hotspots

from qtextraplot._napari.image.utilities import get_hotspot_limits
from qtextraplot._napari.image.wrapper import NapariImageView


@pytest.fixture
def view(qtbot, _mock_opengl_capabilities) -> NapariImageView:
    """Image view without any controls."""
    view = NapariImageView(add_dims=False, add_toolbars=False, allow_extraction=False)
    qtbot.addWidget(view.widget)
    return view


def _make_image(scale: float = 1.0) -> np.ndarray:
    """Image with a hotspot and missing values."""
    image = np.random.default_rng(0).random((50, 50)) * scale
    image[10, 10] = 100 * scale
    image[0] = np.nan
    return image


@pytest.mark.parametrize("dtype", [np.float32, np.float64, np.uint16, np.int32])
def test_hotspot_limits_match_clipped_image(dtype) -> None:
    """The limits should span the same values as the clipped image."""
    image = np.random.default_rng(0).gamma(1.5, 100, (100, 100)).astype(dtype)
    image[5, 5] = 50_000

    limits, data_range = get_hotspot_limits(image)
    clipped = clip_hotspots(image.copy())

    assert limits == pytest.approx((clipped.min(), clipped.max()))
    assert data_range == (image.min(), image.max())


@pytest.mark.parametrize(
    ("image", "limits", "data_range"),
    [
        (np.zeros((4, 4)), (0, 1), (0, 1)),
        (np.full((4, 4), 5.0), (0, 5), (0, 5)),
        (np.full((4, 4), np.nan), (0, 1), (0, 1)),
        (np.array([[-3.0, -2.0], [-1.0, np.nan]]), (-3, -1), (-3, -1)),
        (np.array([[1.0, 1.0], [np.inf, -np.inf]]), (0, 1), (0, 1)),
    ],
)
def test_hotspot_limits_edge_cases(image, limits, data_range) -> None:
    """Constant, empty, negative and infinite values should give valid limits."""
    assert get_hotspot_limits(image) == (limits, data_range)


def test_plot_keeps_original_values(view) -> None:
    """New and updated layers should hide hotspots without changing the data."""
    for scale in (1.0, 10.0, 0.1):
        image = _make_image(scale)
        original = image.copy()

        layer = view.plot(image)

        np.testing.assert_array_equal(image, original)
        np.testing.assert_array_equal(layer.data, original)
        assert layer.contrast_limits[1] < scale
        assert layer.contrast_limits_range[1] == 100 * scale


def test_plot_without_clip_uses_full_range(view) -> None:
    """Turning the option off should bring hotspots back."""
    image = _make_image()
    view.plot(image)

    layer = view.plot(image, clip=False)

    assert layer.contrast_limits[1] == 100


def test_plot_explicit_contrast_limits_win(view) -> None:
    """Contrast limits specified by the user should not be replaced."""
    layer = view.plot(_make_image(), contrast_limits=(0, 10))

    assert layer.contrast_limits == [0, 10]


def test_plot_looks_the_same_as_clipped_image(view) -> None:
    """The colors should be the same as when the values are clipped."""
    image = _make_image()

    clipped = view.plot(clip_hotspots(image.copy()), clip=False).thumbnail.copy()
    unclipped = view.plot(image, clip=False).thumbnail.copy()
    hidden = view.plot(image).thumbnail.copy()

    np.testing.assert_array_equal(hidden, clipped)
    assert not np.array_equal(hidden, unclipped)


def test_plot_switches_between_rgb_and_intensity(view, monkeypatch) -> None:
    """Hotspots should stay hidden when an RGB image is replaced by an ion image."""
    # napari flushes OpenGL commands when a layer is removed, which needs a real context
    monkeypatch.setattr(view.widget.canvas._scene_canvas.context, "finish", lambda: None)
    rgb = np.random.default_rng(0).random((50, 50, 3))
    assert view.plot(rgb).rgb

    image = _make_image()
    layer = view.plot(image)
    assert not layer.rgb
    np.testing.assert_array_equal(layer.data, image)
    assert layer.contrast_limits[1] < 1

    assert view.plot(rgb).rgb

"""Colorbar overlay rendering tests."""

from __future__ import annotations

import typing as ty

import matplotlib as mpl
import numpy as np
import pytest
from matplotlib.text import Text
from vispy import config

from qtextraplot._napari._vispy.overlays import color_bar
from qtextraplot._napari._vispy.overlays.color_bar import ColorBar
from qtextraplot._napari.components.overlays.color_bar import ColorBarOverlay


@pytest.mark.parametrize(("configured_dpi", "expected_dpi"), [(144, 144), (None, 96)])
def test_colorbar_renders_without_system_display_dpi(
    monkeypatch: pytest.MonkeyPatch,
    configured_dpi: int | None,
    expected_dpi: int,
) -> None:
    """Render at configured or fallback DPI when Quartz cannot measure a display."""
    rendered_dpi: list[float] = []
    original_render = color_bar.render_image

    def unavailable_dpi(*, raise_error: bool = True) -> float:
        raise ZeroDivisionError

    def record_dpi(figure: mpl.figure.Figure, dpi: float) -> np.ndarray:
        rendered_dpi.append(dpi)
        return original_render(figure, dpi)

    monkeypatch.setattr(color_bar, "get_dpi", unavailable_dpi)
    monkeypatch.setattr(color_bar, "render_image", record_dpi)
    original_dpi = config["dpi"]
    visual = ColorBar()
    visual.colorbar_data = (("viridis", "Ion", (0.0, 100.0)),)
    try:
        config["dpi"] = configured_dpi
        image = visual._draw_colorbar()
    finally:
        config["dpi"] = original_dpi

    assert image is not None
    assert rendered_dpi == [expected_dpi]


def test_legacy_percentage_colorbar_renders_percent_ticks(monkeypatch) -> None:
    """Three-element colorbar items should retain percentage tick labels."""
    ticklabels: list[list[str]] = []
    monkeypatch.setattr(
        mpl.colorbar.Colorbar,
        "set_ticklabels",
        lambda _self, labels: ticklabels.append(list(labels)),
    )
    visual = ColorBar()
    visual.colorbar_data = (("viridis", "Ion", (0.0, 100.0)),)

    image = visual._draw_colorbar()

    assert image is not None
    assert ticklabels == [["0.0%", "100.0%"]]


def test_absolute_colorbar_renders_numeric_ticks_and_unit(monkeypatch) -> None:
    """Four-element colorbar items should show absolute limits and a unit label."""
    ticklabels: list[list[str]] = []
    labels: list[str] = []
    original_text = mpl.axes.Axes.text

    def _capture_text(
        self: mpl.axes.Axes,
        x: float,
        y: float,
        text: str,
        *args: ty.Any,
        **kwargs: ty.Any,
    ) -> Text:
        labels.append(str(text))
        return original_text(self, x, y, text, *args, **kwargs)

    monkeypatch.setattr(
        mpl.colorbar.Colorbar,
        "set_ticklabels",
        lambda _self, values: ticklabels.append(list(values)),
    )
    monkeypatch.setattr(mpl.axes.Axes, "text", _capture_text)
    payload = (("viridis", "Ion", (1.25, 9.5), "uM"),)
    overlay = ColorBarOverlay(data=payload)
    visual = ColorBar()
    visual.colorbar_data = overlay.data

    image = visual._draw_colorbar()

    assert image is not None
    assert ticklabels == [["1.25", "9.5"]]
    assert "Ion" in labels
    assert "uM" in labels

"""Tests for MPL view wrappers."""

from __future__ import annotations

import numpy as np
import pytest

from qtextraplot.mpl import ViewMplLine


def test_mpl_line_view_plot_update_and_reset(qtbot):
    view = ViewMplLine(None)
    qtbot.addWidget(view.widget)

    x = np.linspace(0, 1, 20)
    y = np.cos(x)
    view.plot(x, y, color="k")
    view.update(x, y + 1)
    view.add_vline(0.5, gid="marker")

    assert view.figure.get_line("marker") is not None

    view.reset()

    assert np.array_equal(view._data["x"], x)
    assert np.array_equal(view._data["y"], y + 1)


def test_mpl_line_view_imshow_caches_image(qtbot):
    view = ViewMplLine(None)
    qtbot.addWidget(view.widget)

    image = np.arange(16).reshape(4, 4)
    view.imshow(image)

    assert np.array_equal(view._data["image"], image)


def test_mpl_line_view_exposes_legend_visibility(qtbot) -> None:
    view = ViewMplLine(None)
    qtbot.addWidget(view.widget)
    view.figure.ax.plot([0, 1], [0, 1], label="profile")
    legend = view.figure.ax.legend()

    view.set_legend_visible(False)

    assert view.legend_visible is False
    assert legend.get_visible() is False


@pytest.mark.parametrize(
    ("extension", "signature"),
    [("png", b"\x89PNG"), ("pdf", b"%PDF"), ("svg", b"<?xml"), ("eps", b"%!PS"), ("jpeg", b"\xff\xd8")],
)
def test_mpl_save_figure_uses_file_extension(qtbot, tmp_path, extension: str, signature: bytes) -> None:
    """The exported file should have the format indicated by its extension."""
    view = ViewMplLine(None)
    qtbot.addWidget(view.widget)
    view.plot(np.arange(5), np.arange(5))

    path = tmp_path / f"figure.{extension}"
    view.on_save_figure(path=str(path))

    assert path.read_bytes().startswith(signature)


def test_mpl_savefig_explicit_format_wins(qtbot, tmp_path) -> None:
    """An explicitly requested format should override the file extension."""
    view = ViewMplLine(None)
    qtbot.addWidget(view.widget)
    view.plot(np.arange(5), np.arange(5))

    path = tmp_path / "figure.dat"
    view.figure.savefig(path, image_fmt="pdf")

    assert path.read_bytes().startswith(b"%PDF")

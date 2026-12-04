"""Public import surface tests."""

import pytest

from qtextraplot.mpl import ViewMplLine
from qtextraplot.napari import NapariImageView, set_layer_spatial_calibration
from qtextraplot.napari_plot import NapariLineView

pyqtgraph = pytest.importorskip("pyqtgraph")
vispy = pytest.importorskip("vispy")

from qtextraplot.pyqtgraph import ViewPyQtGraphImage, ViewPyQtGraphLine, ViewPyQtGraphScatter  # noqa: E402
from qtextraplot.vispy import PlotLine, PlotScatter, ViewVispyLine, ViewVispyScatter  # noqa: E402


def test_public_backend_imports():
    assert NapariImageView is not None
    assert set_layer_spatial_calibration is not None
    assert NapariLineView is not None
    assert ViewPyQtGraphLine is not None
    assert ViewPyQtGraphScatter is not None
    assert ViewPyQtGraphImage is not None
    assert ViewMplLine is not None
    assert PlotLine is not None
    assert PlotScatter is not None
    assert ViewVispyLine is not None
    assert ViewVispyScatter is not None

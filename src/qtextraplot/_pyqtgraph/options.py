"""Keyword options shared by the PyQtGraph plotting methods."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal, TypedDict, Union

import pyqtgraph as pg
from numpy.typing import ArrayLike, NDArray
from qtpy.QtCore import QRect, QRectF
from qtpy.QtGui import QColor

Color = Union[str, QColor, int, float, Sequence[float], NDArray]
LineStyle = Literal["solid", "dashed", "dash", "dotted", "dot", "dashdot"]
Aspect = Literal["equal", "auto"]


class PlotOptions(TypedDict, total=False):
    """Options shared by data items on the mixed canvas."""

    x_label: str | None
    y_label: str | None
    label: str | None
    opacity: float
    zorder: int


class LineOptions(PlotOptions, total=False):
    """Stroke options for line and step plots."""

    color: Color
    width: float
    style: LineStyle


class ScatterOptions(PlotOptions, total=False):
    """Marker options, including per-point colors and sizes."""

    color: Color | Sequence[Color]
    edge_color: Color | Sequence[Color] | None
    size: ArrayLike
    marker: str
    width: float


class FillOptions(PlotOptions, total=False):
    """Fill and outline options for areas and bars."""

    color: Color | None
    edge_color: Color | None


class HistogramOptions(FillOptions, total=False):
    """Binning and normalization options for a histogram."""

    value_range: tuple[float, float] | None
    density: bool
    weights: ArrayLike | None
    bottom: ArrayLike


class BarOptions(FillOptions, total=False):
    """Size and baseline options for vertical bars."""

    width: ArrayLike
    bottom: ArrayLike


class ErrorBarOptions(PlotOptions, total=False):
    """Stroke and cap options for error bars."""

    color: Color
    width: float
    cap_width: float | None


class ImageOptions(PlotOptions, total=False):
    """Display options for raster data."""

    auto_levels: bool
    cmap: str | pg.ColorMap | None
    levels: ArrayLike | None
    rect: QRect | QRectF | tuple[float, float, float, float] | None
    aspect: Aspect
    colorbar: bool
    colorbar_label: str | None


class ItemChanges(ImageOptions, total=False):
    """Data and style changes accepted by the corresponding item kind."""

    x: ArrayLike
    y: ArrayLike
    y1: ArrayLike
    y2: ArrayLike
    height: ArrayLike
    values: ArrayLike
    image: ArrayLike
    color: Color | Sequence[Color]
    edge_color: Color | Sequence[Color] | None
    width: ArrayLike
    style: LineStyle
    marker: str
    size: ArrayLike
    bottom: ArrayLike
    bins: int | str | ArrayLike
    value_range: tuple[float, float] | None
    density: bool
    weights: ArrayLike | None
    where: Literal["pre", "post", "edges"]
    xerr: ArrayLike | None
    yerr: ArrayLike | None
    cap_width: float | None
    xpos: float
    ypos: float
    pos: float
    angle: float
    movable: bool

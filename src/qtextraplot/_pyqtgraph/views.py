"""PyQtGraph-backed plotting views."""

from __future__ import annotations

import typing as ty
from dataclasses import dataclass
from html import escape
from numbers import Real
from pathlib import Path

import numpy as np
from koyo.secret import get_short_hash
from koyo.system import is_installed
from numpy.typing import ArrayLike
from qtpy.QtCore import QMutexLocker, QPoint, QRect, QRectF, Qt, Signal
from qtpy.QtGui import QCloseEvent, QColor, QMouseEvent, QWheelEvent
from qtpy.QtWidgets import QApplication, QGraphicsItem, QGraphicsRectItem, QRubberBand, QWidget

from qtextraplot.config import CANVAS
from qtextraplot.utils.views_base import MUTEX, ViewBase

if ty.TYPE_CHECKING:
    from qtpy.QtGui import QPen

if not is_installed("pyqtgraph"):
    raise ImportError("please install pyqtgraph using 'pip install pyqtgraph'")  # noqa: TRY003
import pyqtgraph as pg

from qtextraplot._pyqtgraph.options import (
    BarOptions,
    ErrorBarOptions,
    FillOptions,
    HistogramOptions,
    ImageOptions,
    ItemChanges,
    LineOptions,
    ScatterOptions,
)
from qtextraplot._pyqtgraph.overlays import FillBetweenItem, ImageItem, SeriesSample

_PlotItem = ty.TypeVar("_PlotItem", bound=QGraphicsItem)
_GRAY = pg.ColorMap((0.0, 1.0), ((0, 0, 0), (255, 255, 255)))


def _error_bounds(error: ArrayLike | None, size: int) -> tuple[ArrayLike | None, ArrayLike | None]:
    if error is None:
        return None, None
    values = np.asarray(error, dtype=float)
    if values.shape not in ((), (size,), (2, size)) or np.any(values < 0):
        raise ValueError("Errors must be nonnegative and have shape (), (N,), or (2, N).")  # noqa: TRY003
    if values.ndim == 2:
        return values[0], values[1]
    return values, values


def _mk_pen(color: ty.Any = "w", width: float = 1.0, style: str | None = None) -> QPen:
    """Create a pyqtgraph pen with optional line style."""
    style_map = {
        "solid": None,
        "dashed": "DashLine",
        "dash": "DashLine",
        "dotted": "DotLine",
        "dot": "DotLine",
        "dashdot": "DashDotLine",
    }
    kwargs: dict[str, ty.Any] = {"color": color, "width": width}
    if style:
        pen_style = style_map.get(style.lower())
        if pen_style:
            kwargs["style"] = getattr(pg.QtCore.Qt.PenStyle, pen_style)
    return pg.mkPen(**kwargs)


def _mk_brush(color: ty.Any = None):
    """Create a pyqtgraph brush."""
    if color is None:
        return pg.mkBrush(0, 0, 0, 0)
    return pg.mkBrush(color)


def _is_single_color(color: ty.Any) -> bool:
    """Return whether ``color`` describes one color rather than a color sequence."""
    if isinstance(color, (str, QColor)):
        return True
    return (
        isinstance(color, (tuple, np.ndarray))
        and len(color) in (3, 4)
        and all(isinstance(value, Real) for value in color)
    )


def _expand_colors(color: ty.Any, size: int) -> list[ty.Any]:
    """Expand a scalar color or validate a sequence of per-item colors."""
    if _is_single_color(color):
        return [color] * size
    colors = list(color)
    if len(colors) == 1:
        return colors * size
    if len(colors) != size:
        raise ValueError(f"Expected one color or {size} colors, received {len(colors)}.")  # noqa: TRY003
    return colors


def _normalize_marker(marker: str) -> str:
    """Translate common Matplotlib marker codes to PyQtGraph symbols."""
    return {"^": "t1", "D": "d"}.get(marker, marker)


def _coerce_image(image: np.ndarray) -> np.ndarray:
    """Prepare image data for pyqtgraph display."""
    image = np.asarray(image)
    if image.ndim == 3 and image.shape[2] in (3, 4):
        return np.swapaxes(image, 0, 1)
    return image.T


@dataclass
class RectPatchAdapter:
    """Adapter that gives a rectangle item an MPL-like update surface."""

    name: str | None
    item: QGraphicsRectItem

    def _rect(self) -> QRectF:
        return self.item.rect()

    def set_facecolor(self, color: ty.Any) -> None:
        self.item.setBrush(_mk_brush(color))

    def set_xy(self, xy: tuple[float, float]) -> None:
        rect = self._rect()
        self.item.setRect(QRectF(xy[0], xy[1], rect.width(), rect.height()))

    def set_x(self, x: float) -> None:
        rect = self._rect()
        self.item.setRect(QRectF(x, rect.y(), rect.width(), rect.height()))

    def set_y(self, y: float) -> None:
        rect = self._rect()
        self.item.setRect(QRectF(rect.x(), y, rect.width(), rect.height()))

    def set_width(self, width: float) -> None:
        rect = self._rect()
        self.item.setRect(QRectF(rect.x(), rect.y(), width, rect.height()))

    def set_height(self, height: float) -> None:
        rect = self._rect()
        self.item.setRect(QRectF(rect.x(), rect.y(), rect.width(), height))


@dataclass(frozen=True)
class LegendEntry:
    """Describe one backend-independent plot legend entry."""

    label: str
    color: ty.Any
    marker: str = "o"
    size: float = 8.0


class PyQtGraphCanvas(pg.PlotWidget):
    """Reusable pyqtgraph canvas with qtextraplot-style methods."""

    evt_wheel = Signal()
    evt_released = Signal()
    evt_range_changed = Signal(tuple)
    evt_ctrl_changed = Signal(bool)
    evt_ctrl_released = Signal(tuple)
    evt_ctrl_double_click = Signal(tuple)

    def __init__(self, parent: QWidget | None = None, *, title: str = "", x_label: str = "", y_label: str = ""):
        super().__init__(parent=parent, background=None)
        # PlotWidget exports PlotItem methods onto the instance, which would shadow this class's clear method.
        self.__dict__.pop("clear", None)
        self._ax = self.getPlotItem()
        self._title = title
        self._base_gid = "__base__"
        self._scatter_gid = "__scatter__"
        self._image_gid = "__image__"
        self._plot_items: dict[str, ty.Any] = {}
        self._annotation_items: dict[str, ty.Any] = {}
        self._patch_items: dict[str, RectPatchAdapter] = {}
        self._legend: pg.LegendItem | None = None
        self._legend_entries: tuple[LegendEntry, ...] = ()
        self._series_labels: dict[str, str] = {}
        self._legend_offset = (-10, 10)
        self._legend_visible = True
        self._colorbar: pg.ColorBarItem | None = None
        self._colorbar_gid: str | None = None
        self._ctrl_origin: QPoint | None = None
        self._ctrl_selector = QRubberBand(QRubberBand.Shape.Rectangle, self)
        self.showGrid(x=True, y=True, alpha=0.15)
        self.setMenuEnabled(False)
        self.setClipToView(True)
        self._ax.setDownsampling(auto=True, mode="peak")
        self._ax.setLabel("bottom", x_label)
        self._ax.setLabel("left", y_label)
        self.getViewBox().sigRangeChanged.connect(self._on_range_changed)
        CANVAS.evt_theme_changed.connect(self.update_theme)
        self.update_theme()

    def _on_range_changed(self, *_args: ty.Any) -> None:
        """Emit the current visible bounds after a range change."""
        self.evt_range_changed.emit(self.get_xy_limits())

    def _map_to_data(self, position: QPoint) -> tuple[float, float]:
        """Map a widget position to plot coordinates."""
        point = self.getViewBox().mapSceneToView(self.mapToScene(position))
        return float(point.x()), float(point.y())

    def update_theme(self) -> None:
        """Apply the active qtextraplot canvas theme."""
        background = CANVAS.as_hex("canvas")
        axis = CANVAS.as_hex("axis")
        self.setBackground(background)
        self._ax.setTitle(self._title or None, color=CANVAS.as_hex("label"))
        for name in ("bottom", "left"):
            axis_item = self._ax.getAxis(name)
            axis_item.setPen(axis)
            axis_item.setTextPen(axis)
        if self._legend is not None:
            self._legend.setBrush(background)
            self._legend.setLabelTextColor(CANVAS.as_hex("label"))
            for _, label in self._legend.items:
                label.setText(label.text)
        self._style_colorbar()

    def set_legend(self, entries: ty.Sequence[LegendEntry], *, offset: tuple[int, int] = (-10, 10)) -> None:
        """Replace the static legend entries and keep any registered series labels."""
        self._legend_entries = tuple(entries)
        self._legend_offset = offset
        if self._legend is not None:
            self._legend.setOffset(offset)
        self._refresh_legend()

    def set_legend_visible(self, visible: bool, *, offset: tuple[int, int] | None = None) -> None:
        """Show or hide the legend and optionally adjust its corner offset."""
        self._legend_visible = visible
        if offset is not None:
            self._legend_offset = offset
        if self._legend is not None:
            if offset is not None:
                self._legend.setOffset(offset)
            self._legend.setVisible(visible)

    def _refresh_legend(self) -> None:
        if not (self._legend_entries or self._series_labels):
            self._clear_legend()
            return
        if self._legend is None:
            self._legend = self._ax.addLegend(offset=self._legend_offset)
        self._legend.clear()
        self._legend.setBrush(CANVAS.as_hex("canvas"))
        self._legend.setLabelTextColor(CANVAS.as_hex("label"))
        for entry in self._legend_entries:
            item = pg.ScatterPlotItem(
                x=[],
                y=[],
                pen=pg.mkPen(entry.color),
                brush=pg.mkBrush(entry.color),
                symbol=_normalize_marker(entry.marker),
                size=entry.size,
            )
            self._legend.addItem(item, entry.label)
        for gid, label in self._series_labels.items():
            item = self._plot_items.get(gid)
            if item is not None:
                self._legend.addItem(SeriesSample(item), escape(label))
        self._legend.setVisible(self._legend_visible)

    def _set_series_label(self, gid: str, label: str | None, *, replaced: bool = False) -> None:
        previous = self._series_labels.get(gid)
        if label:
            self._series_labels[gid] = label
        else:
            self._series_labels.pop(gid, None)
        if label != previous or (replaced and label):
            self._refresh_legend()
        elif label and self._legend is not None:
            item = self._plot_items.get(gid)
            for sample, _ in self._legend.items:
                if sample.item is item:
                    sample.update()
                    break

    def _clear_legend(self) -> None:
        if self._legend is None:
            return
        self._legend.clear()
        scene = self._legend.scene()
        if scene is not None:
            scene.removeItem(self._legend)
        self._ax.legend = None
        self._legend = None

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Start Ctrl-drag selection or delegate normal interaction."""
        if event.button() == Qt.MouseButton.LeftButton and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._ctrl_origin = event.position().toPoint()
            self._ctrl_selector.setGeometry(QRect(self._ctrl_origin, self._ctrl_origin))
            self._ctrl_selector.show()
            self.evt_ctrl_changed.emit(True)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        """Update the Ctrl-drag selection rectangle."""
        if self._ctrl_origin is not None:
            self._ctrl_selector.setGeometry(QRect(self._ctrl_origin, event.position().toPoint()).normalized())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        """Finish selection and notify listeners after other releases."""
        if self._ctrl_origin is not None:
            end = event.position().toPoint()
            x0, y0 = self._map_to_data(self._ctrl_origin)
            x1, y1 = self._map_to_data(end)
            self._ctrl_origin = None
            self._ctrl_selector.hide()
            self.evt_ctrl_released.emit((min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)))
            self.evt_ctrl_changed.emit(False)
            self.evt_released.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)
        self.evt_released.emit()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        """Emit Ctrl-double-click coordinates or delegate normal interaction."""
        if event.button() == Qt.MouseButton.LeftButton and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.evt_ctrl_double_click.emit(self._map_to_data(event.position().toPoint()))
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        """Perform wheel interaction and notify listeners."""
        super().wheelEvent(event)
        self.evt_wheel.emit()

    def closeEvent(self, event: QCloseEvent) -> None:
        """Disconnect global theme callbacks before closing."""
        CANVAS.evt_theme_changed.disconnect(self.update_theme)
        super().closeEvent(event)

    @property
    def x_axis(self):
        """Compatibility shim for code that expects axis objects."""
        return self._ax.getAxis("bottom")

    @property
    def y_axis(self):
        """Compatibility shim for code that expects axis objects."""
        return self._ax.getAxis("left")

    def repaint(self, repaint: bool = True) -> None:
        """Refresh the widget."""
        if repaint:
            self.getViewBox().update()
            self.update()

    def clear(self) -> None:
        """Remove all data and annotations."""
        self._clear_plots()
        self._legend_entries = ()
        self._series_labels.clear()
        self._clear_legend()
        self._remove_colorbar()
        self.set_plot_title(self._title)

    def _clear_plots(self) -> None:
        self._ax.clear()
        self._plot_items.clear()
        self._annotation_items.clear()
        self._patch_items.clear()

    def copy_to_clipboard(self) -> None:
        """Copy the current canvas to the clipboard."""
        QApplication.clipboard().setPixmap(self.grab())

    def savefig(self, path: str | Path, *, image_format: str | None = None, **_: ty.Any) -> None:
        """Save a raster snapshot of the widget."""
        if not self.grab().save(str(path), image_format):
            raise OSError(f"Could not write plot image to {path}")  # noqa: TRY003

    def tight(self, _tight: bool = True) -> None:
        """Compatibility no-op."""

    def setup_interactivity(self, **_: ty.Any) -> None:
        """Compatibility no-op."""

    def set_plot_title(self, title: str, **_: ty.Any) -> None:
        """Set plot title."""
        self._title = title
        self._ax.setTitle(title or None, color=CANVAS.as_hex("label"))

    def _add_or_replace_item(self, registry: dict[str, ty.Any], gid: str, item: ty.Any) -> ty.Any:
        if gid == self._colorbar_gid and not isinstance(item, pg.ImageItem):
            self._remove_colorbar()
        self._remove_registered_item(registry, gid)
        registry[gid] = item
        self._ax.addItem(item)
        return item

    def _remove_registered_item(self, registry: dict[str, ty.Any], gid: str) -> None:
        existing = registry.pop(gid, None)
        if isinstance(existing, list):
            for child in existing:
                self._ax.removeItem(child)
        elif existing is not None:
            self._ax.removeItem(existing)

    def remove_gid(self, gid: str) -> None:
        """Remove any item registered under the given gid."""
        self._remove_registered_item(self._plot_items, gid)
        self._remove_registered_item(self._annotation_items, gid)
        patch = self._patch_items.pop(gid, None)
        if patch is not None:
            self._ax.removeItem(patch.item)
        self._set_series_label(gid, None)
        if gid == self._colorbar_gid:
            self._remove_colorbar()

    def plot_1d(
        self,
        x: np.ndarray,
        y: np.ndarray,
        *,
        gid: str | None = None,
        color: ty.Any = "w",
        width: float = 1.0,
        **kwargs: ty.Any,
    ):
        """Plot a primary line."""
        gid = gid or self._base_gid
        item = pg.PlotDataItem(x=np.asarray(x), y=np.asarray(y), pen=_mk_pen(color, width))
        return self._add_or_replace_item(self._plot_items, gid, item)

    def plot_1d_update_data(
        self,
        x: np.ndarray,
        y: np.ndarray,
        _x_label: str | None = None,
        _y_label: str | None = None,
        *,
        gid: str | None = None,
        color: ty.Any | None = None,
        width: float | None = None,
        **kwargs: ty.Any,
    ) -> None:
        """Update an existing line."""
        gid = gid or self._base_gid
        item = self._plot_items.get(gid)
        if item is None:
            raise AttributeError(f"No line registered for gid={gid!r}")  # noqa: TRY003
        item.setData(np.asarray(x), np.asarray(y))
        if color is not None or width is not None:
            pen = item.opts.get("pen", _mk_pen())
            width_value = width if width is not None else pen.widthF()
            color_value = color if color is not None else pen.color()
            item.setPen(_mk_pen(color_value, width_value))

    def plot_1d_add(
        self,
        x: np.ndarray,
        y: np.ndarray,
        color: ty.Any = "w",
        gid: str = "line",
        width: float = 1.0,
        zorder: int = 0,
        *,
        style: str | None = None,
        opacity: float = 1.0,
    ) -> pg.PlotDataItem:
        """Add another line to the plot."""
        item = self._plot_items.get(gid)
        x, y = np.asarray(x), np.asarray(y)
        if x.ndim != 1 or x.shape != y.shape:
            raise ValueError("Provide equally sized x and y vectors.")  # noqa: TRY003
        options = {"x": x, "y": y, "pen": _mk_pen(color, width, style)}
        if not isinstance(item, pg.PlotDataItem):
            item = pg.PlotDataItem(**options)
            self._add_or_replace_item(self._plot_items, gid, item)
        else:
            item.setData(**options)
        item.setZValue(zorder)
        item.setOpacity(opacity)
        return item

    def plot_1d_remove(self, gid: str) -> None:
        """Remove a line by gid."""
        self.remove_gid(gid)

    def plot_1d_update_color(self, gid: str, color: ty.Any) -> None:
        """Update line color."""
        item = self._plot_items[gid]
        pen = item.opts.get("pen", _mk_pen())
        item.setPen(_mk_pen(color, pen.widthF()))

    def plot_1d_update_line_width(self, line_width: float, gid: str | None = None) -> None:
        """Update line width."""
        item = self._plot_items[gid or self._base_gid]
        pen = item.opts.get("pen", _mk_pen())
        item.setPen(_mk_pen(pen.color(), line_width))

    def plot_1d_update_line_style(self, line_style: str, gid: str | None = None) -> None:
        """Update line style."""
        item = self._plot_items[gid or self._base_gid]
        pen = item.opts.get("pen", _mk_pen())
        item.setPen(_mk_pen(pen.color(), pen.widthF(), style=line_style))

    def plot_1d_update_line_alpha(self, line_alpha: float, gid: str | None = None) -> None:
        """Update line alpha."""
        item = self._plot_items[gid or self._base_gid]
        pen = item.opts.get("pen", _mk_pen())
        color = QColor(pen.color())
        color.setAlphaF(max(0.0, min(1.0, line_alpha)))
        item.setPen(_mk_pen(color, pen.widthF()))

    def plot_1d_centroid(self, x: np.ndarray, y: np.ndarray, gid: str = "centroids", **kwargs: ty.Any):
        """Add centroid markers."""
        item = pg.ScatterPlotItem(
            x=np.asarray(x),
            y=np.asarray(y),
            pen=_mk_pen(kwargs.get("color", "w"), kwargs.get("width", 1.0)),
            brush=_mk_brush(kwargs.get("color", "w")),
            size=kwargs.get("size", kwargs.get("width", 8)),
        )
        return self._add_or_replace_item(self._plot_items, gid, item)

    def plot_scatter(
        self,
        x: np.ndarray,
        y: np.ndarray,
        *,
        gid: str | None = None,
        color: ty.Any = "w",
        size: float | ArrayLike = 5,
        marker: str = "o",
        width: float = 1.0,
        edge_color: ty.Any = None,
        opacity: float = 1.0,
        zorder: int = 0,
        **kwargs: ty.Any,
    ) -> pg.ScatterPlotItem:
        """Plot scatter data."""
        gid = gid or self._scatter_gid
        x, y = np.asarray(x), np.asarray(y)
        if x.ndim != 1 or x.shape != y.shape:
            raise ValueError("Provide equally sized x and y vectors.")  # noqa: TRY003
        if np.shape(size) not in ((), x.shape):
            raise ValueError("Provide one size or one size per point.")  # noqa: TRY003
        brush = pg.mkBrush(color) if _is_single_color(color) else [pg.mkBrush(c) for c in _expand_colors(color, len(x))]
        outline = color if edge_color is None else edge_color
        if _is_single_color(outline):
            pen = pg.mkPen(outline, width=width)
        else:
            pen = [pg.mkPen(c, width=width) for c in _expand_colors(outline, len(x))]
        options = {
            "x": x,
            "y": y,
            "pen": pen,
            "brush": brush,
            "size": size,
            "symbol": _normalize_marker(marker),
        }
        item = self._plot_items.get(gid)
        if not isinstance(item, pg.ScatterPlotItem):
            item = pg.ScatterPlotItem(**options)
            self._add_or_replace_item(self._plot_items, gid, item)
        else:
            item.setData(**options)
        item.setOpacity(opacity)
        item.setZValue(zorder)
        return item

    def update_scatter(self, x: np.ndarray, y: np.ndarray, *, gid: str | None = None, **kwargs: ty.Any) -> None:
        """Update scatter data."""
        gid = gid or self._scatter_gid
        item = self._plot_items.get(gid)
        if item is None:
            raise AttributeError(f"No scatter registered for gid={gid!r}")  # noqa: TRY003
        item.setData(x=np.asarray(x), y=np.asarray(y), size=kwargs.get("size", item.opts.get("size", 5)))

    def imshow(
        self,
        image: np.ndarray,
        *,
        gid: str | None = None,
        auto_levels: bool = True,
        cmap: str | pg.ColorMap | None = None,
        colorbar: bool | None = None,
        colorbar_label: str | None = None,
        fit: bool = True,
        **kwargs: ty.Any,
    ) -> pg.ImageItem:
        """Display image data."""
        gid = gid or self._image_gid
        image = np.asarray(image)
        show_colorbar = gid == self._colorbar_gid if colorbar is None else colorbar
        if show_colorbar and image.ndim != 2:
            raise ValueError("A colorbar requires a two-dimensional intensity image.")  # noqa: TRY003
        if isinstance(cmap, str):
            cmap = pg.colormap.get(cmap)
        levels = kwargs.get("levels")
        item = self._plot_items.get(gid)
        if not isinstance(item, pg.ImageItem):
            item = ImageItem(axisOrder="col-major")
            item.setZValue(-100)
            item.display_changed.connect(self._sync_colorbar)
            self._add_or_replace_item(self._plot_items, gid, item)
        image_options = {} if levels is None else {"levels": levels}
        item.setImage(_coerce_image(image), autoLevels=auto_levels and levels is None, **image_options)
        item.setZValue(kwargs.get("zorder", item.zValue()))
        if cmap is not None:
            item.setColorMap(cmap)
        item.setOpacity(kwargs.get("opacity", 1.0))
        if "rect" in kwargs and kwargs["rect"] is not None:
            item.setRect(kwargs["rect"])
        aspect = kwargs.get("aspect", "equal")
        if aspect is not None:
            self.getViewBox().setAspectLocked(aspect == "equal")
        if show_colorbar:
            self._show_colorbar(gid, colorbar_label)
        elif gid == self._colorbar_gid:
            self._remove_colorbar()
        if fit:
            self._ax.enableAutoRange()
        return item

    def _show_colorbar(self, gid: str, label: str | None) -> None:
        if self._colorbar is None:
            self._colorbar = pg.ColorBarItem(interactive=False, colorMapMenu=False)
            self._colorbar.setImageItem([], insert_in=self._ax)
            self._style_colorbar()
        axis = self._colorbar.getAxis("left")
        if (gid != self._colorbar_gid or label is not None) and axis.labelText != (label or ""):
            axis.setLabel(label or "")
        self._colorbar_gid = gid
        self._sync_colorbar()

    def _sync_colorbar(self) -> None:
        bar = self._colorbar
        image = self._plot_items.get(self._colorbar_gid)
        if bar is None or not isinstance(image, pg.ImageItem):
            return
        levels = np.asarray(image.getLevels())
        if levels.shape != (2,) or not np.isfinite(levels).all():
            bar.hide()
            return
        low, high = map(float, levels)
        cmap = image.getColorMap() or _GRAY
        if low > high:
            low, high = high, low
            cmap = pg.ColorMap(1 - cmap.pos[::-1], cmap.getColors()[::-1])
        if bar.colorMap() != cmap:
            bar.setColorMap(cmap)
        if bar.levels() != (low, high):
            bar.setLevels((low, high))
        bar.show()

    def _style_colorbar(self) -> None:
        if self._colorbar is not None:
            pen = CANVAS.as_hex("axis")
            for name in ("left", "right", "top", "bottom"):
                axis = self._colorbar.getAxis(name)
                axis.setPen(pen)
                axis.setTextPen(pen)

    def _remove_colorbar(self) -> None:
        if self._colorbar is None:
            return
        self._ax.layout.removeItem(self._colorbar)
        self._ax.layout.setColumnFixedWidth(4, 0)
        scene = self._colorbar.scene()
        if scene is not None:
            scene.removeItem(self._colorbar)
        self._colorbar = None
        self._colorbar_gid = None

    def plot_bar(
        self,
        x: ArrayLike,
        height: ArrayLike,
        *,
        gid: str,
        width: ArrayLike = 0.8,
        bottom: ArrayLike = 0.0,
        color: ty.Any = None,
        edge_color: ty.Any = None,
        opacity: float = 1.0,
        zorder: int = 0,
    ) -> pg.BarGraphItem:
        """Draw vertical bars centered at x, starting at bottom."""
        x = np.atleast_1d(x)
        if x.ndim != 1:
            raise ValueError("Bar centers must be a scalar or vector.")  # noqa: TRY003
        item = pg.BarGraphItem(
            x=x,
            height=np.broadcast_to(height, x.shape),
            y0=np.broadcast_to(bottom, x.shape),
            width=np.broadcast_to(width, x.shape),
            brush=_mk_brush(CANVAS.as_hex("line") if color is None else color),
            pen=pg.mkPen(edge_color),
        )
        item.setOpacity(opacity)
        item.setZValue(zorder)
        return self._add_or_replace_item(self._plot_items, gid, item)

    def plot_histogram(
        self,
        values: ArrayLike,
        *,
        gid: str,
        bins: int | str | ArrayLike = 10,
        value_range: tuple[float, float] | None = None,
        density: bool = False,
        weights: ArrayLike | None = None,
        **style: ty.Any,
    ) -> pg.BarGraphItem:
        """Bin values with NumPy and draw bars matching the bin edges."""
        heights, edges = np.histogram(values, bins=bins, range=value_range, density=density, weights=weights)
        widths = np.diff(edges)
        return self.plot_bar(edges[:-1] + widths / 2, heights, gid=gid, width=widths, **style)

    def plot_step(
        self,
        x: ArrayLike,
        y: ArrayLike,
        *,
        gid: str,
        where: ty.Literal["pre", "post", "edges"] = "post",
        color: ty.Any = None,
        width: float = 1.0,
        style: str | None = None,
        opacity: float = 1.0,
        zorder: int = 0,
    ) -> pg.PlotCurveItem:
        """Draw a staircase. In edges mode, x contains one more value than y."""
        modes = {"pre": "left", "post": "right", "edges": "center"}
        if where not in modes:
            raise ValueError("where must be 'pre', 'post', or 'edges'.")  # noqa: TRY003
        x, y = np.asarray(x), np.asarray(y)
        if x.ndim != 1 or y.ndim != 1 or x.size != y.size + (where == "edges"):
            raise ValueError("x and y must match in length, with one extra x edge in edges mode.")  # noqa: TRY003
        pen = _mk_pen(CANVAS.as_hex("line") if color is None else color, width, style)
        item = pg.PlotCurveItem(x=x, y=y, pen=pen, stepMode=modes[where])
        item.setOpacity(opacity)
        item.setZValue(zorder)
        return self._add_or_replace_item(self._plot_items, gid, item)

    def plot_fill_between(
        self,
        x: ArrayLike,
        y1: ArrayLike,
        y2: ArrayLike,
        *,
        gid: str,
        color: ty.Any = None,
        edge_color: ty.Any = None,
        opacity: float = 0.25,
        zorder: int = -1,
    ) -> pg.FillBetweenItem:
        """Fill between two curves or scalar boundaries at x."""
        x = np.asarray(x)
        lower = pg.PlotCurveItem(x, np.broadcast_to(y1, x.shape))
        upper = pg.PlotCurveItem(x, np.broadcast_to(y2, x.shape))
        brush = _mk_brush(CANVAS.as_hex("line") if color is None else color)
        item = FillBetweenItem(lower, upper, brush=brush, pen=edge_color)
        item.setOpacity(opacity)
        item.setZValue(zorder)
        return self._add_or_replace_item(self._plot_items, gid, item)

    def plot_errorbar(
        self,
        x: ArrayLike,
        y: ArrayLike,
        *,
        gid: str,
        xerr: ArrayLike | None = None,
        yerr: ArrayLike | None = None,
        cap_width: float | None = None,
        color: ty.Any = None,
        width: float = 1.0,
        opacity: float = 1.0,
        zorder: int = 0,
    ) -> pg.ErrorBarItem:
        """Draw error bars from symmetric errors or pairs of lower and upper errors."""
        x, y = np.asarray(x), np.asarray(y)
        if x.ndim != 1 or x.shape != y.shape or (xerr is None and yerr is None):
            raise ValueError("Provide equally sized x and y vectors and at least one of xerr or yerr.")  # noqa: TRY003
        left, right = _error_bounds(xerr, x.size)
        bottom, top = _error_bounds(yerr, x.size)
        item = pg.ErrorBarItem(
            x=x,
            y=y,
            left=left,
            right=right,
            bottom=bottom,
            top=top,
            beam=cap_width,
            pen=_mk_pen(CANVAS.as_hex("line") if color is None else color, width),
        )
        item.setOpacity(opacity)
        item.setZValue(zorder)
        return self._add_or_replace_item(self._plot_items, gid, item)

    def update_image(self, image: np.ndarray, **kwargs: ty.Any) -> None:
        """Update image data."""
        self.imshow(image, **kwargs)

    def plot_add_infline(
        self,
        *,
        pos: float,
        angle: float,
        gid: str,
        color: ty.Any = "w",
        width: float = 1.0,
        movable: bool = False,
        **kwargs: ty.Any,
    ):
        """Add an infinite line annotation."""
        item = pg.InfiniteLine(pos=pos, angle=angle, movable=movable, pen=_mk_pen(color, width), **kwargs)
        return self._add_or_replace_item(self._annotation_items, gid, item)

    def plot_add_vline(self, xpos: float = 0, gid: str = "ax_vline", **kwargs: ty.Any):
        """Add a vertical line annotation."""
        return self.plot_add_infline(pos=xpos, angle=90, gid=gid, **kwargs)

    def plot_add_hline(self, ypos: float = 0, gid: str = "ax_hline", **kwargs: ty.Any):
        """Add a horizontal line annotation."""
        return self.plot_add_infline(pos=ypos, angle=0, gid=gid, **kwargs)

    def plot_add_varrow(self, xpos: float = 0, gid: str = "ax_varrow", color: ty.Any = "w"):
        """Add a vertical marker line."""
        line = self.plot_add_vline(xpos=xpos, gid=gid, color=color)
        line.addMarker("^", position=0.95)
        return line

    def plot_add_vlines(self, vlines: ty.Iterable[float], gid: str = "vlines", color: ty.Any = "w"):
        """Add multiple vertical lines."""
        positions = list(vlines)
        colors = _expand_colors(color, len(positions))
        items = [
            pg.InfiniteLine(pos=x, angle=90, movable=False, pen=_mk_pen(line_color, 1.0))
            for x, line_color in zip(positions, colors, strict=True)
        ]
        for item in self._annotation_items.pop(gid, []):
            self._ax.removeItem(item)
        self._annotation_items[gid] = items
        for item in items:
            self._ax.addItem(item)
        return items

    def plot_remove_line(self, gid: str) -> None:
        """Remove an annotation line."""
        item = self._annotation_items.pop(gid, None)
        if isinstance(item, list):
            for child in item:
                self._ax.removeItem(child)
            return
        if item is not None:
            self._ax.removeItem(item)

    def plot_add_patch(
        self,
        x: float,
        y: float,
        width: float,
        height: float | None = None,
        *,
        obj_name: str | None = None,
        color: ty.Any = "r",
        pickable: bool = True,
    ) -> RectPatchAdapter:
        """Add a rectangular annotation patch."""
        height = width if height is None else height
        item = QGraphicsRectItem(QRectF(x, y, width, height))
        item.setPen(_mk_pen(color, 1.0))
        item.setBrush(_mk_brush(color))
        if pickable:
            item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        adapter = RectPatchAdapter(obj_name, item)
        if obj_name:
            existing = self._patch_items.pop(obj_name, None)
            if existing is not None:
                self._ax.removeItem(existing.item)
            self._patch_items[obj_name] = adapter
        self._ax.addItem(item)
        return adapter

    def get_existing_patch(self, obj_name: str) -> RectPatchAdapter | None:
        """Get an existing patch."""
        return self._patch_items.get(obj_name)

    def plot_remove_patches(self, start_with: str | None = None, _repaint: bool = True) -> None:
        """Remove patches, optionally filtered by prefix."""
        for name in list(self._patch_items):
            if start_with is None or name.startswith(start_with):
                patch = self._patch_items.pop(name)
                self._ax.removeItem(patch.item)

    def get_xlim(self) -> tuple[float, float]:
        """Get x-axis limits."""
        return tuple(self._ax.viewRange()[0])

    def get_current_xlim(self) -> tuple[float, float]:
        """Get current x-axis limits."""
        return self.get_xlim()

    def get_ylim(self) -> tuple[float, float]:
        """Get y-axis limits."""
        return tuple(self._ax.viewRange()[1])

    def get_current_ylim(self) -> tuple[float, float]:
        """Get current y-axis limits."""
        return self.get_ylim()

    def get_xy_limits(self) -> tuple[float, float, float, float]:
        """Get current plot limits."""
        xmin, xmax = self.get_xlim()
        ymin, ymax = self.get_ylim()
        return xmin, xmax, ymin, ymax

    def get_xy_zoom(self) -> tuple[tuple[float, float], tuple[float, float]]:
        """Get current zoom state."""
        return self.get_xlim(), self.get_ylim()

    def on_zoom_x_axis(self, x_min: float, x_max: float) -> None:
        """Set x-axis range."""
        self.setXRange(x_min, x_max, padding=0)

    def on_zoom_y_axis(self, y_min: float, y_max: float) -> None:
        """Set y-axis range."""
        self.setYRange(y_min, y_max, padding=0)

    def on_set_x_axis(self, x_min: float, x_max: float) -> None:
        """Alias for x-axis zoom."""
        self.on_zoom_x_axis(x_min, x_max)

    def on_zoom_xy_axis(self, x_min: float, x_max: float, y_min: float, y_max: float) -> None:
        """Set x/y axis ranges."""
        self.setXRange(x_min, x_max, padding=0)
        self.setYRange(y_min, y_max, padding=0)

    def reset_limits(self, reset_x: bool = True, reset_y: bool = True, repaint: bool = True) -> None:
        """Reset view to fit all items."""
        if reset_x and reset_y:
            self.enableAutoRange()
        elif reset_x:
            self.enableAutoRange(axis=pg.ViewBox.XAxis)
        elif reset_y:
            self.enableAutoRange(axis=pg.ViewBox.YAxis)
        self.repaint(repaint)

    def on_reset_zoom(self) -> None:
        """Reset view to data bounds."""
        self.enableAutoRange()

    def set_xy_line_limits(self, reset_x: bool = True, reset_y: bool = True) -> None:
        """Compatibility alias used by existing views."""
        self.reset_limits(reset_x=reset_x, reset_y=reset_y, repaint=False)


class _BasePyQtGraphView(ViewBase):
    """Common base class for pyqtgraph-backed views.

    Pass ``show_toolbar=True`` to add controls around the canvas in ``widget``.
    ``figure`` provides direct access to the canvas in both modes.
    """

    def __init__(
        self,
        parent: QWidget | None,
        *args: ty.Any,
        show_toolbar: bool = False,
        **kwargs: ty.Any,
    ) -> None:
        super().__init__(parent, *args, **kwargs)
        self.PLOT_ID = get_short_hash()
        self.figure = PyQtGraphCanvas(parent, title=self.title, x_label=self.x_label or "", y_label=self.y_label or "")
        self.widget: QWidget = self.figure
        if show_toolbar:
            from qtextraplot._pyqtgraph.panel import PlotPanel

            self.widget = PlotPanel(self.figure, parent)

    def unregister(self):
        """Compatibility hook."""

    @property
    def x_label(self):
        """Return x-axis label."""
        return self._x_label

    @x_label.setter
    def x_label(self, value):
        if value == self._x_label:
            return
        self._x_label = value
        self.figure._ax.setLabel("bottom", value or "")
        self._update()

    @property
    def y_label(self):
        """Return y-axis label."""
        return self._y_label

    @y_label.setter
    def y_label(self, value):
        if value == self._y_label:
            return
        self._y_label = value
        self.figure._ax.setLabel("left", value or "")
        self._update()

    def _sync_labels(self) -> None:
        """Push cached labels into the pyqtgraph axes."""
        self.figure._ax.setLabel("bottom", self._x_label or "")
        self.figure._ax.setLabel("left", self._y_label or "")

    def figure_update(self, add_zoom: bool = True, repaint: bool = True, tight: bool = True):
        """Update and repaint figure."""
        self.figure.tight(tight)
        if add_zoom:
            self.figure.reset_limits(repaint=False)
        self.figure.repaint(repaint)

    def set_title(self, title, repaint: bool = True, tight: bool = True, **kwargs):
        """Set title on the plot."""
        self.figure.set_plot_title(title, **kwargs)
        self.figure.tight(tight)
        self.figure.repaint(repaint)

    def add_line(
        self,
        x,
        y,
        color: str = "r",
        gid: str = "gid",
        zorder: int = 5,
        repaint: bool = True,
        label: str = "",
    ):
        """Add line."""
        del label
        self.figure.plot_1d_add(x, y, color=color, gid=gid, zorder=zorder)
        self.figure.set_xy_line_limits()
        self.figure.repaint(repaint)

    def add_centroids(self, x: np.ndarray, y: np.ndarray, gid: str, repaint: bool = True):
        """Add centroid markers."""
        self.figure.plot_1d_centroid(x, y, gid=gid)
        self.figure.repaint(repaint)

    def remove_gid(self, gid: str, repaint: bool = True):
        """Remove any gid."""
        self.figure.remove_gid(gid)
        self.figure.repaint(repaint)

    def remove_line(self, gid: str, repaint: bool = True):
        """Remove line."""
        self.figure.plot_1d_remove(gid)
        self.figure.set_xy_line_limits()
        self.figure.repaint(repaint)

    def update_line_color(self, gid: str, color: ty.Union[str, np.ndarray], repaint: bool = True):
        """Update line color."""
        self.figure.plot_1d_update_color(gid, color)
        self.figure.repaint(repaint)

    def update_line_width(self, width: float = 1.0, gid: str | None = None, repaint: bool = True):
        """Update line width."""
        self.figure.plot_1d_update_line_width(width, gid)
        self.figure.repaint(repaint)

    def update_line_style(self, style: str = "solid", gid: str | None = None, repaint: bool = True):
        """Update line style."""
        self.figure.plot_1d_update_line_style(style, gid)
        self.figure.repaint(repaint)

    def update_line_alpha(self, alpha: float = 1.0, gid: str | None = None, repaint: bool = True):
        """Update line alpha."""
        self.figure.plot_1d_update_line_alpha(alpha, gid)
        self.figure.repaint(repaint)

    def _update(self):
        """Update plot with current data."""
        if "x" in self._data and "y" in self._data:
            self.update(self._data["x"], self._data["y"], **self._plt_kwargs)


class ViewPyQtGraphCanvas(_BasePyQtGraphView):
    """Combine differently styled plot types on one set of axes."""

    PLOT_TYPE = "mixed"

    def __init__(self, parent: QWidget | None = None, *args: ty.Any, **kwargs: ty.Any) -> None:
        super().__init__(parent, *args, **kwargs)
        self._items_state: dict[str, tuple[ty.Callable[..., QGraphicsItem], dict[str, ty.Any]]] = {}

    def set_labels(self, **kwargs: ty.Any) -> None:
        """Set axis labels immediately without rebuilding any items."""
        super().set_labels(**kwargs)
        self._sync_labels()

    def _draw_item(
        self,
        draw: ty.Callable[..., _PlotItem],
        gid: str,
        repaint: bool,
        *,
        preserve_view: bool = False,
        update_aspect: bool = False,
        **options: ty.Any,
    ) -> _PlotItem:
        with QMutexLocker(MUTEX):
            canvas = self.figure
            previous = self.get_item(gid)
            visible = previous is None or previous.isVisible()
            former_colorbar_gid = canvas._colorbar_gid
            labels = {key: options.pop(key) for key in ("x_label", "y_label", "z_label") if key in options}
            draw_options = dict(options)
            if draw in (canvas.plot_add_vline, canvas.plot_add_hline, canvas.plot_add_infline):
                label = None
            else:
                label = draw_options.pop("label", None)
            if preserve_view and draw == canvas.imshow:
                draw_options["fit"] = False
                if not update_aspect:
                    draw_options["aspect"] = None
            item = draw(gid=gid, **draw_options)
            other_registry = canvas._annotation_items if canvas._plot_items.get(gid) is item else canvas._plot_items
            canvas._remove_registered_item(other_registry, gid)
            if preserve_view:
                item.setVisible(visible)
            canvas._set_series_label(gid, label, replaced=item is not previous)
            if canvas._colorbar_gid == gid and former_colorbar_gid != gid and former_colorbar_gid in self._items_state:
                self._items_state[former_colorbar_gid][1]["colorbar"] = False
            if labels:
                self.set_labels(**labels)
            self._items_state[gid] = (draw, options)
            self.figure.repaint(repaint)
        return item

    def get_item(self, gid: str) -> QGraphicsItem | None:
        """Return a registered plot or single annotation, or None if it is absent."""
        item = self.figure._plot_items.get(gid, self.figure._annotation_items.get(gid))
        return item if isinstance(item, QGraphicsItem) else None

    def update_item(self, gid: str, *, repaint: bool = True, **changes: ty.Unpack[ItemChanges]) -> QGraphicsItem:
        """Update a registered item, keeping its visibility, view, and omitted options.

        Returns the current native item, which may be a replacement.
        Axes with automatic ranging enabled continue to follow the data.
        """
        draw, options = self._items_state[gid]
        return self._draw_item(
            draw,
            gid,
            repaint,
            preserve_view=True,
            update_aspect="aspect" in changes,
            **(options | changes),
        )

    def set_item_visible(self, gid: str, visible: bool) -> None:
        """Show or hide a registered item, keeping its data and styling."""
        item = self.get_item(gid)
        if item is None:
            raise KeyError(gid)
        item.setVisible(visible)

    def set_legend_visible(self, visible: bool, *, offset: tuple[int, int] | None = None) -> None:
        """Show or hide series labels and optionally change their corner offset."""
        self.figure.set_legend_visible(visible, offset=offset)

    def plot(
        self,
        x: ArrayLike,
        y: ArrayLike | None = None,
        repaint: bool = True,
        forced_kwargs: dict | None = None,
        gid: str = "__base__",
        **kwargs: ty.Unpack[LineOptions],
    ) -> pg.PlotDataItem:
        """Draw a line with color, width, style, opacity, and zorder options.

        Pass a single sequence to plot it against its zero-based index.
        """
        kwargs.update(forced_kwargs or {})
        if y is None:
            y = np.asarray(x)
            x = np.arange(y.size)
        keys = ("color", "width", "style", "opacity", "zorder", "x_label", "y_label", "label")
        options = {key: kwargs[key] for key in keys if key in kwargs}
        options.setdefault("color", CANVAS.as_hex("line"))
        item = self._draw_item(
            self.figure.plot_1d_add,
            gid,
            repaint,
            x=np.asarray(x),
            y=np.asarray(y),
            **options,
        )
        self.figure.set_xy_line_limits()
        return item

    def update(
        self,
        x: ArrayLike,
        y: ArrayLike,
        repaint: bool = True,
        *,
        gid: str = "__base__",
        **kwargs: ty.Unpack[LineOptions],
    ) -> pg.PlotDataItem:
        """Update an existing line by gid and retain its styling."""
        draw, options = self._items_state[gid]
        if draw != self.figure.plot_1d_add:
            raise TypeError(f"Item {gid!r} is not a line. Use update_item for other plot types.")  # noqa: TRY003
        return self._draw_item(
            self.figure.plot_1d_add,
            gid,
            repaint,
            **(options | kwargs | {"x": np.asarray(x), "y": np.asarray(y)}),
            preserve_view=True,
        )

    def scatter(
        self,
        x: ArrayLike,
        y: ArrayLike,
        repaint: bool = True,
        gid: str = "__scatter__",
        **kwargs: ty.Unpack[ScatterOptions],
    ) -> pg.ScatterPlotItem:
        """Draw points with scalar or per-point colors and sizes, plus marker and edge options."""
        kwargs.setdefault("color", CANVAS.as_hex("scatter"))
        return self._draw_item(self.figure.plot_scatter, gid, repaint, x=np.asarray(x), y=np.asarray(y), **kwargs)

    def imshow(
        self,
        image: ArrayLike,
        repaint: bool = True,
        gid: str = "__image__",
        **kwargs: ty.Unpack[ImageOptions],
    ) -> pg.ImageItem:
        """Draw an image and optionally show its intensity scale with colorbar=True."""
        return self._draw_item(self.figure.imshow, gid, repaint, image=np.asarray(image), **kwargs)

    def bar(
        self,
        x: ArrayLike,
        height: ArrayLike,
        *,
        gid: str = "bar",
        repaint: bool = True,
        **options: ty.Unpack[BarOptions],
    ) -> pg.BarGraphItem:
        """Draw bars centered at x. Customize width, bottom, color, edge_color, opacity, or zorder."""
        return self._draw_item(self.figure.plot_bar, gid, repaint, x=x, height=height, **options)

    def hist(
        self,
        values: ArrayLike,
        *,
        bins: int | str | ArrayLike = 10,
        gid: str = "hist",
        repaint: bool = True,
        **options: ty.Unpack[HistogramOptions],
    ) -> pg.BarGraphItem:
        """Draw a histogram with bins, value_range, density, weights, and bar styling."""
        return self._draw_item(self.figure.plot_histogram, gid, repaint, values=values, bins=bins, **options)

    def step(
        self,
        x: ArrayLike,
        y: ArrayLike,
        *,
        where: ty.Literal["pre", "post", "edges"] = "post",
        gid: str = "step",
        repaint: bool = True,
        **options: ty.Unpack[LineOptions],
    ) -> pg.PlotCurveItem:
        """Draw a step plot with where='pre', 'post', or 'edges' and line styling."""
        return self._draw_item(self.figure.plot_step, gid, repaint, x=x, y=y, where=where, **options)

    def fill_between(
        self,
        x: ArrayLike,
        y1: ArrayLike,
        y2: ArrayLike,
        *,
        gid: str = "band",
        repaint: bool = True,
        **options: ty.Unpack[FillOptions],
    ) -> pg.FillBetweenItem:
        """Shade between two curves or scalar boundaries with color, edge_color, opacity, and zorder."""
        return self._draw_item(self.figure.plot_fill_between, gid, repaint, x=x, y1=y1, y2=y2, **options)

    def errorbar(
        self,
        x: ArrayLike,
        y: ArrayLike,
        *,
        xerr: ArrayLike | None = None,
        yerr: ArrayLike | None = None,
        gid: str = "errorbar",
        repaint: bool = True,
        **options: ty.Unpack[ErrorBarOptions],
    ) -> pg.ErrorBarItem:
        """Draw error bars. Pass a scalar, a vector, or a pair of lower and upper error vectors."""
        return self._draw_item(self.figure.plot_errorbar, gid, repaint, x=x, y=y, xerr=xerr, yerr=yerr, **options)

    def add_line(
        self,
        x: ArrayLike,
        y: ArrayLike,
        color: str = "r",
        gid: str = "gid",
        zorder: int = 5,
        repaint: bool = True,
        label: str = "",
    ) -> pg.PlotDataItem:
        """Add a secondary line."""
        return self.plot(x, y, repaint=repaint, gid=gid, color=color, zorder=zorder, label=label)

    def add_centroids(self, x: np.ndarray, y: np.ndarray, gid: str, repaint: bool = True) -> pg.ScatterPlotItem:
        """Add centroid markers."""
        return self._draw_item(self.figure.plot_1d_centroid, gid, repaint, x=np.asarray(x), y=np.asarray(y))

    def add_vline(
        self,
        xpos: float = 0,
        gid: str = "ax_vline",
        repaint: bool = True,
        **kwargs: ty.Any,
    ) -> pg.InfiniteLine:
        """Add a vertical annotation."""
        return self._draw_item(self.figure.plot_add_vline, gid, repaint, xpos=xpos, **kwargs)

    def add_hline(
        self,
        ypos: float = 0,
        gid: str = "ax_hline",
        repaint: bool = True,
        **kwargs: ty.Any,
    ) -> pg.InfiniteLine:
        """Add a horizontal annotation."""
        return self._draw_item(self.figure.plot_add_hline, gid, repaint, ypos=ypos, **kwargs)

    def add_infline(
        self,
        *,
        pos: float,
        angle: float,
        gid: str = "infline",
        repaint: bool = True,
        **kwargs: ty.Any,
    ) -> pg.InfiniteLine:
        """Add a generic infinite line annotation."""
        return self._draw_item(self.figure.plot_add_infline, gid, repaint, pos=pos, angle=angle, **kwargs)

    def remove_gid(self, gid: str, repaint: bool = True) -> None:
        """Remove an item by gid and discard its stored options."""
        self.figure.remove_gid(gid)
        self._items_state.pop(gid, None)
        self.figure.repaint(repaint)

    def remove_line(self, gid: str, repaint: bool = True) -> None:
        """Remove a line and reset the plot limits."""
        self.remove_gid(gid, repaint=False)
        self.figure.set_xy_line_limits()
        self.figure.repaint(repaint)

    def clear(self) -> None:
        """Clear the canvas and stored item state."""
        self._items_state.clear()
        self._data.clear()
        self.figure.clear()
        self.figure.PLOT_TYPE = None

    def reset(self) -> None:
        """Rebuild registered items while keeping their visibility and display settings."""
        with QMutexLocker(MUTEX):
            visibility = {
                gid: item.isVisible() for gid in self._items_state if (item := self.get_item(gid)) is not None
            }
            self.figure._clear_plots()
        for gid, (draw, options) in list(self._items_state.items()):
            item = self._draw_item(draw, gid, False, preserve_view=True, **options)
            item.setVisible(visibility.get(gid, True))
        self.figure.repaint()


class ViewPyQtGraphLine(_BasePyQtGraphView):
    """PyQtGraph line view."""

    PLOT_TYPE = "line"

    def plot(self, x, y, repaint: bool = True, forced_kwargs: dict | None = None, **kwargs: ty.Any) -> None:
        """Plot a line."""
        del forced_kwargs
        with QMutexLocker(MUTEX):
            self.set_labels(**kwargs)
            self._sync_labels()
            try:
                self.update(x, y, repaint=repaint, **kwargs)
            except AttributeError:
                plot_kwargs = dict(kwargs)
                self.figure.clear()
                self.figure.plot_1d(
                    x,
                    y,
                    color=plot_kwargs.pop("color", "w"),
                    width=plot_kwargs.pop("width", 1.0),
                    **plot_kwargs,
                )
                self.figure.repaint(repaint)
                self._data.update(x=np.asarray(x), y=np.asarray(y))
                self._plt_kwargs = dict(kwargs)

    def update(self, x, y, repaint: bool = True, **kwargs: ty.Any) -> None:
        """Update line data."""
        self.set_labels(**kwargs)
        self._sync_labels()
        update_kwargs = dict(kwargs)
        self.figure.plot_1d_update_data(
            x,
            y,
            color=update_kwargs.pop("color", None),
            width=update_kwargs.pop("width", None),
            **update_kwargs,
        )
        self.figure.set_xy_line_limits(reset_y=True)
        self.figure.repaint(repaint)
        self._data.update(x=np.asarray(x), y=np.asarray(y))
        self._plt_kwargs = dict(kwargs)

    def reset(self):
        """Reset the view from cached data."""
        self.light_clear()
        if "x" in self._data and "y" in self._data:
            self.plot(self._data["x"], self._data["y"], **self._plt_kwargs)

    def imshow(self, image: np.ndarray, axis: bool = False, **kwargs: ty.Any) -> None:
        """Display an image in the same canvas."""
        del axis
        self.figure.clear()
        self.figure.imshow(image, **kwargs)
        self.figure.repaint()


class ViewPyQtGraphScatter(_BasePyQtGraphView):
    """PyQtGraph scatter view."""

    PLOT_TYPE = "scatter"

    def plot(self, x, y, repaint: bool = True, forced_kwargs: dict | None = None, **kwargs: ty.Any) -> None:
        """Plot scatter data."""
        del forced_kwargs
        with QMutexLocker(MUTEX):
            self.set_labels(**kwargs)
            self._sync_labels()
            try:
                self.update(x, y, repaint=repaint, **kwargs)
            except AttributeError:
                plot_kwargs = dict(kwargs)
                self.figure.clear()
                self.figure.plot_scatter(x, y, **plot_kwargs)
                self.figure.repaint(repaint)
                self._data.update(x=np.asarray(x), y=np.asarray(y))
                self._plt_kwargs = dict(kwargs)

    def update(self, x, y, repaint: bool = True, **kwargs: ty.Any) -> None:
        """Update scatter data."""
        self.set_labels(**kwargs)
        self._sync_labels()
        self.figure.update_scatter(x, y, **kwargs)
        self.figure.repaint(repaint)
        self._data.update(x=np.asarray(x), y=np.asarray(y))
        self._plt_kwargs = dict(kwargs)


class ViewPyQtGraphImage(_BasePyQtGraphView):
    """PyQtGraph image view."""

    PLOT_TYPE = "image"

    def plot(
        self,
        image: np.ndarray,
        repaint: bool = True,
        forced_kwargs: dict | None = None,
        **kwargs: ty.Any,
    ) -> None:
        """Plot image data."""
        del forced_kwargs
        with QMutexLocker(MUTEX):
            self.set_labels(**kwargs)
            self._sync_labels()
            self.figure.imshow(image, **kwargs)
            self.figure.repaint(repaint)
            self._data.update(image=np.asarray(image))
            self._plt_kwargs = dict(kwargs)

    def imshow(self, image: np.ndarray, axis: bool = False, **kwargs: ty.Any) -> None:
        """Display image data."""
        del axis
        self.plot(image, **kwargs)

    def update(self, image: np.ndarray, repaint: bool = True, **kwargs: ty.Any) -> None:
        """Update image data."""
        with QMutexLocker(MUTEX):
            self.set_labels(**kwargs)
            self._sync_labels()
            self.figure.update_image(image, **kwargs)
            self.figure.repaint(repaint)
            self._data.update(image=np.asarray(image))
            self._plt_kwargs = dict(kwargs)

    def reset(self):
        """Reset the image from cached data."""
        self.light_clear()
        if "image" in self._data:
            self.plot(self._data["image"], **self._plt_kwargs)

"""Swipe, side-by-side, blink, checkerboard and difference views of two images in a plain Qt widget."""

from __future__ import annotations

import math
import typing as ty

import numpy as np
import qtextra.helpers as hp
from qtextra.config import THEMES
from qtpy.QtCore import QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from qtpy.QtGui import (
    QColor,
    QFontMetrics,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPolygonF,
    QResizeEvent,
    QWheelEvent,
)
from qtpy.QtWidgets import QSizePolicy, QWidget

__all__ = ("COMPARE_VIEW_MODES", "QtCompareView")

CompareViewMode = ty.Literal["swipe", "side_by_side", "blink", "checkerboard", "difference"]
Orientation = ty.Literal["vertical", "horizontal"]
Contrast = ty.Literal["shared", "individual"]
Limits = tuple[float, float]

COMPARE_VIEW_MODES: dict[CompareViewMode, str] = {
    "swipe": "Swipe",
    "side_by_side": "Side by side",
    "blink": "Blink",
    "checkerboard": "Checkerboard",
    "difference": "Difference",
}
MODE_TOOLTIPS: dict[CompareViewMode, str] = {
    "swipe": "Drag a line across the view to uncover the other image",
    "side_by_side": "Show both images next to each other, with linked zoom, pan and cursor",
    "blink": "Alternate between the two images",
    "checkerboard": "Alternate the two images between squares",
    "difference": "Show where the two images differ",
}
ORIENTATIONS: tuple[Orientation, ...] = ("vertical", "horizontal")
SQUARES_RANGE = (2, 40)
# the fastest rate alternates less than three times per second, the accepted limit for flashing content
BLINK_RANGE = (200, 5000)
MAX_ZOOM = 64.0
# same meaning as in the difference view of LayerComparison
LEFT_BRIGHTER = "#00ff00"
RIGHT_BRIGHTER = "#ff00ff"
NO_DIFFERENCE = "#000000"


# Pixels --------------------------------------------------------------------------------------------------------------
def _check_image(data: ty.Any, name: str) -> np.ndarray:
    """Return a private copy of an image, after checking its shape and type."""
    array = np.array(data)
    if array.dtype.kind not in "buif":
        raise TypeError(f"The {name} image must be numeric, got an array of type '{array.dtype}'.")  # noqa: TRY003
    if array.ndim not in (2, 3) or (array.ndim == 3 and array.shape[2] not in (3, 4)):
        raise ValueError(  # noqa: TRY003
            f"The {name} image must have the shape (rows, columns) or (rows, columns, 3 or 4), got {array.shape}.",
        )
    if array.size == 0:
        raise ValueError(f"The {name} image is empty, its shape is {array.shape}.")  # noqa: TRY003
    if array.ndim == 3 and array.dtype != np.uint8 and array.dtype.kind != "f":
        raise ValueError(  # noqa: TRY003
            f"The {name} RGB image must be of type uint8, or float with values between 0 and 1, got '{array.dtype}'.",
        )
    return array


def _check_limits(limits: ty.Sequence[float]) -> Limits:
    low, high = (float(value) for value in limits)
    if not (math.isfinite(low) and math.isfinite(high) and low < high):
        raise ValueError(f"Contrast limits must be two finite, increasing numbers, got ({low}, {high}).")  # noqa: TRY003
    return low, high


def _finite_range(data: np.ndarray) -> Limits | None:
    """Return the smallest and largest finite values, or None without any."""
    finite = data[np.isfinite(data)] if data.dtype.kind == "f" else data
    return (float(finite.min()), float(finite.max())) if finite.size else None


def _joint_limits(ranges: ty.Iterable[Limits | None]) -> Limits:
    """Return limits which cover all ranges and are never of zero width."""
    known = [range_ for range_ in ranges if range_ is not None]
    if not known:
        return 0.0, 1.0
    low, high = min(range_[0] for range_ in known), max(range_[1] for range_ in known)
    return (low, high) if low < high else (low, low + max(1.0, abs(low)))


def _normalize(data: np.ndarray, limits: Limits) -> np.ndarray:
    """Scale values between the limits to 0-1; NaN stays NaN."""
    low, high = limits
    scaled = data.astype(np.result_type(data.dtype, np.float32))
    scaled -= low
    scaled /= high - low
    return np.clip(scaled, 0.0, 1.0, out=scaled)


def _pack_argb(rgba: np.ndarray) -> np.ndarray:
    """Pack uint8 RGBA into premultiplied 32-bit pixels, the format in which Qt draws fastest."""
    alpha = rgba[..., 3].astype(np.uint32)
    packed = alpha << 24
    for channel, shift in ((0, 16), (1, 8), (2, 0)):
        packed |= ((rgba[..., channel] * alpha + 127) // 255) << shift
    return packed


def _rgb_to_rgba(data: np.ndarray) -> np.ndarray:
    """Return uint8 RGBA; pixels with a NaN channel are transparent."""
    rgba = np.full((*data.shape[:2], 4), 255, dtype=np.uint8)
    channels = data.shape[2]
    if data.dtype == np.uint8:
        rgba[..., :channels] = data
        return rgba
    missing = np.isnan(data).any(axis=2)
    rgba[..., :channels] = np.rint(np.clip(np.nan_to_num(data), 0.0, 1.0) * 255)
    rgba[missing] = 0
    return rgba


def _named_colormap(name: str) -> np.ndarray:
    """Look a colormap up in matplotlib, then in napari, whichever is installed."""
    steps = np.linspace(0.0, 1.0, 256)
    installed = []
    try:
        from matplotlib import colormaps
    except ImportError:
        pass
    else:
        installed.append("matplotlib")
        if name in colormaps:
            return np.asarray(colormaps[name](steps))
    try:
        from napari.utils.colormaps import ensure_colormap
    except ImportError:
        pass
    else:
        installed.append("napari")
        try:
            return np.asarray(ensure_colormap(name).map(steps))
        except KeyError:
            pass
    if installed:
        raise ValueError(f"There is no colormap called '{name}' in {' or '.join(installed)}.")  # noqa: TRY003
    raise ValueError(  # noqa: TRY003
        f"Cannot look up the colormap '{name}' because neither matplotlib nor napari is installed."
        " Pass an (N, 3) or (N, 4) array of colors instead.",
    )


def _make_lut(colormap: str | np.ndarray | None) -> np.ndarray:
    """Return packed colors, followed by one transparent entry for NaN."""
    if colormap is None:
        colors = np.repeat(np.arange(256, dtype=np.uint8)[:, np.newaxis], 3, axis=1)
    else:
        colors = _named_colormap(colormap) if isinstance(colormap, str) else np.asarray(colormap)
        if colors.ndim != 2 or colors.shape[0] == 0 or colors.shape[1] not in (3, 4) or colors.dtype.kind not in "uif":
            raise ValueError(  # noqa: TRY003
                f"A colormap must be a numeric array of the shape (N, 3) or (N, 4), got {colors.shape}.",
            )
        top = 1.0 if colors.dtype.kind == "f" else 255
        if not (colors.min() >= 0 and colors.max() <= top):
            raise ValueError("Colormap values must be floats from 0 to 1 or integers from 0 to 255.")  # noqa: TRY003
        colors = np.rint(colors * 255 if colors.dtype.kind == "f" else colors).astype(np.uint8)
    rgba = np.zeros((len(colors) + 1, 4), dtype=np.uint8)
    rgba[:-1, 3] = 255
    rgba[:-1, : colors.shape[1]] = colors
    return _pack_argb(rgba)


def _to_qimage(argb: np.ndarray) -> QImage:
    height, width = argb.shape
    pixels = memoryview(argb).cast("B")
    # the copy owns its pixels, so the array can be released
    return QImage(pixels, width, height, 4 * width, QImage.Format.Format_ARGB32_Premultiplied).copy()


class _Pyramid:
    """Display-ready image with halved copies, so that a zoomed-out view is fast and averages instead of skipping."""

    def __init__(self, image: QImage) -> None:
        self.size = image.size()
        self._levels = [image]

    def level(self, index: int) -> QImage:
        """Return the image halved `index` times, or the smallest one."""
        while len(self._levels) <= index:
            last = self._levels[-1]
            if last.width() == 1 and last.height() == 1:
                break
            size = QSize((last.width() + 1) // 2, (last.height() + 1) // 2)
            self._levels.append(
                last.scaled(size, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation),
            )
        return self._levels[min(index, len(self._levels) - 1)]


class _ImagePair:
    """Two images aligned at the top-left corner, and the pictures made from them on first use."""

    def __init__(self, left: np.ndarray, right: np.ndarray) -> None:
        self.arrays = (left, right)
        self.width = max(left.shape[1], right.shape[1])
        self.height = max(left.shape[0], right.shape[0])
        self._ranges = [_finite_range(array) if array.ndim == 2 else None for array in self.arrays]
        self._limits: tuple[Limits, Limits] = ((0.0, 1.0), (0.0, 1.0))
        self._lut = np.empty(0, dtype=np.uint32)
        self._pictures: dict[str, _Pyramid] = {}

    def limits(self, fixed: Limits | None, contrast: Contrast) -> tuple[Limits, Limits]:
        """Return the limits applied to the left and right image."""
        if fixed is not None:
            return fixed, fixed
        if contrast == "shared":
            shared = _joint_limits(self._ranges)
            return shared, shared
        return _joint_limits(self._ranges[:1]), _joint_limits(self._ranges[1:])

    def set_display(self, limits: tuple[Limits, Limits], lut: np.ndarray) -> None:
        """Set how values turn into colors and drop the pictures made so far."""
        self._limits = limits
        self._lut = lut
        self._pictures.clear()

    def drop_checkerboard(self) -> None:
        """Forget the checkerboard, after a change in the number of squares."""
        self._pictures.pop("checkerboard", None)

    def picture(self, kind: str, squares: int = 0) -> _Pyramid:
        """Return the picture "left", "right", "checkerboard" or "difference"."""
        if kind not in self._pictures:
            if kind == "checkerboard":
                image = self._checkerboard(squares)
            elif kind == "difference":
                image = self._difference()
            else:
                image = self._display(0 if kind == "left" else 1)
            self._pictures[kind] = _Pyramid(image)
        return self._pictures[kind]

    def value(self, index: int, row: int, col: int) -> ty.Any:
        """Return the value of one image at a pixel, or None outside of the image."""
        array = self.arrays[index]
        if row >= array.shape[0] or col >= array.shape[1]:
            return None
        value = array[row, col].tolist()
        return tuple(value) if isinstance(value, list) else value

    def _display(self, index: int) -> QImage:
        array = self.arrays[index]
        if array.ndim == 3:
            return _to_qimage(_pack_argb(_rgb_to_rgba(array)))
        n_colors = len(self._lut) - 1
        scaled = _normalize(array, self._limits[index])
        missing = np.isnan(scaled)
        scaled *= n_colors
        scaled[missing] = 0
        entries = np.minimum(scaled.astype(np.intp), n_colors - 1)
        entries[missing] = n_colors
        return _to_qimage(self._lut[entries])

    def _intensity(self, index: int) -> tuple[np.ndarray, np.ndarray]:
        """Return the 0-1 intensity on the union of both images, and where the image has data."""
        array = self.arrays[index]
        if array.ndim == 3:
            rgba = _rgb_to_rgba(array)
            values = rgba[..., :3].max(axis=2) / np.float32(255)
            present = rgba[..., 3] > 0
        else:
            values = _normalize(array, self._limits[index])
            present = ~np.isnan(values)
        intensity = np.zeros((self.height, self.width), dtype=np.float32)
        covered = np.zeros((self.height, self.width), dtype=bool)
        region = (slice(array.shape[0]), slice(array.shape[1]))
        intensity[region] = np.where(present, values, 0)
        covered[region] = present
        return intensity, covered

    def _difference(self) -> QImage:
        left, left_covered = self._intensity(0)
        right, right_covered = self._intensity(1)
        signed = np.rint((left - right) * 255).astype(np.int32)
        size = np.abs(signed).astype(np.uint32)
        argb = np.where(signed > 0, size << 8, (size << 16) | size)
        argb |= np.uint32(0xFF000000)
        argb[~(left_covered | right_covered)] = 0
        return _to_qimage(argb)

    def _checkerboard(self, squares: int) -> QImage:
        left, right = self.picture("left").level(0), self.picture("right").level(0)
        image = QImage(self.width, self.height, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        side = max(max(self.width, self.height) / squares, 1.0)
        rows = [round(index * side) for index in range(math.ceil(self.height / side) + 1)]
        cols = [round(index * side) for index in range(math.ceil(self.width / side) + 1)]
        painter = QPainter(image)
        for i, (top, bottom) in enumerate(zip(rows[:-1], rows[1:])):
            for j, (start, stop) in enumerate(zip(cols[:-1], cols[1:])):
                source = left if (i + j) % 2 == 0 else right
                cell = QRect(start, top, stop - start, bottom - top) & source.rect()
                if not cell.isEmpty():
                    painter.drawImage(cell.topLeft(), source, cell)
        painter.end()
        return image


def _format_value(value: ty.Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, tuple):
        return "(" + ", ".join(_format_value(channel) for channel in value) + ")"
    return f"{value:.4g}" if isinstance(value, float) else str(value)


# Canvas --------------------------------------------------------------------------------------------------------------
class _CompareCanvas(QWidget):
    """Draws the pair and handles the mouse. The state is changed by `QtCompareView`, which holds the public API.

    The view is described by the image point in the middle of a pane and the scale in logical pixels per image pixel,
    so it is the same in both panes and survives resizing. Without them, the view fits the images to the pane.
    """

    evt_hover = Signal(object)
    evt_position_changed = Signal(float)
    evt_view_changed = Signal(object)

    MARGIN = 8
    PANE_GAP = 4
    GRIP_RADIUS = 13
    GRAB_DISTANCE = 6

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.pair: _ImagePair | None = None
        self.names = ("Before", "After")
        self.mode: CompareViewMode = "swipe"
        self.orientation: Orientation = "vertical"
        self.position = 0.5
        self.squares = 8
        self.show_right = False  # image visible in the blink mode
        self.peek = False  # the right image is shown alone
        self._center: tuple[float, float] | None = None
        self._scale = 1.0
        self._last_view: tuple[float, float, float, float] | None = None
        self._cursor: QPointF | None = None
        self._hover: tuple[int, int] | None = None
        self._drag: ty.Literal["divider", "pan"] | None = None
        self._drag_from = QPointF()
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(160, 120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName("Image comparison")
        THEMES.evt_theme_changed.connect(self._on_theme_changed)

    def sizeHint(self) -> QSize:
        """Size hint."""
        return QSize(640, 480)

    # Geometry
    def panes(self) -> list[QRectF]:
        """Return the areas in which images are drawn."""
        if self.mode != "side_by_side":
            return [QRectF(self.rect())]
        width = (self.width() - self.PANE_GAP) // 2
        return [QRectF(x, 0, width, self.height()) for x in (0, width + self.PANE_GAP)]

    def view(self) -> tuple[tuple[float, float], float]:
        """Return the image point in the middle of each pane and the scale."""
        if self._center is not None:
            return self._center, self._scale
        width, height = (self.pair.width, self.pair.height) if self.pair else (1, 1)
        pane = self.panes()[0]
        scale = min(
            max(pane.width() - 2 * self.MARGIN, 1.0) / width,
            max(pane.height() - 2 * self.MARGIN, 1.0) / height,
        )
        return (width / 2, height / 2), scale

    def origin(self, pane: QRectF, ratio: float) -> QPointF:
        """Return where the corner of the images is, on a whole device pixel so that a 1:1 view is exact."""
        (x, y), scale = self.view()
        center = pane.center()
        return QPointF(
            round((center.x() - x * scale) * ratio) / ratio,
            round((center.y() - y * scale) * ratio) / ratio,
        )

    def pane_at(self, pos: QPointF) -> QRectF | None:
        """Return the pane under a point of the widget."""
        return next((pane for pane in self.panes() if pane.contains(pos)), None)

    def image_point(self, pos: QPointF) -> tuple[float, float] | None:
        """Return the image coordinates (x, y) under a point of the widget."""
        pane = self.pane_at(pos)
        if pane is None:
            return None
        origin, scale = self.origin(pane, self.devicePixelRatioF()), self.view()[1]
        return (pos.x() - origin.x()) / scale, (pos.y() - origin.y()) / scale

    def pixel_at(self, pos: QPointF) -> tuple[int, int] | None:
        """Return the (row, col) under a point of the widget, or None outside of both images."""
        # images are sampled at the middle of a screen pixel, so look there to agree with what is drawn
        half = 0.5 / self.devicePixelRatioF()
        point = self.image_point(pos + QPointF(half, half))
        if self.pair is None or point is None:
            return None
        col, row = math.floor(point[0]), math.floor(point[1])
        return (row, col) if 0 <= row < self.pair.height and 0 <= col < self.pair.width else None

    def view_rect(self) -> tuple[float, float, float, float]:
        """Return the visible region as (x, y, width, height) in image pixels."""
        (x, y), scale = self.view()
        pane = self.panes()[0]
        width, height = pane.width() / scale, pane.height() / scale
        return x - width / 2, y - height / 2, width, height

    def fit(self, values_changed: bool = False) -> None:
        """Fit the images to the pane, also after it is resized."""
        self._center = None
        self.refresh(values_changed)

    def set_view(self, center: tuple[float, float], scale: float) -> None:
        """Move the view, keeping a part of the images in reach."""
        if self.pair is None:
            return
        scale = self._limit_scale(scale)
        pane = self.panes()[0]
        reach_x, reach_y = 0.45 * pane.width() / scale, 0.45 * pane.height() / scale
        self._center = (
            min(max(center[0], -reach_x), self.pair.width + reach_x),
            min(max(center[1], -reach_y), self.pair.height + reach_y),
        )
        self._scale = scale
        self.refresh()

    def _limit_scale(self, scale: float) -> float:
        """Keep the images at least 16 pixels large and one image pixel at most 64."""
        ratio = self.devicePixelRatioF()
        longest = max(self.pair.width, self.pair.height) if self.pair is not None else 1
        # a tiny image is fitted at a larger scale, from which zooming in must not shrink it
        largest = max(MAX_ZOOM / ratio, self.view()[1])
        return min(max(scale, min(16 / longest, 1 / ratio)), largest)

    def zoom_by(self, factor: float, pos: QPointF | None = None) -> None:
        """Zoom about a point of the widget, by default the middle."""
        center, scale = self.view()
        pane = self.pane_at(pos) if pos is not None else None
        point = self.image_point(pos) if pos is not None else None
        scale = self._limit_scale(scale * factor)
        if pos is not None and pane is not None and point is not None:
            offset = pane.center() - pos
            center = (point[0] + offset.x() / scale, point[1] + offset.y() / scale)
        self.set_view(center, scale)

    def refresh(self, values_changed: bool = False) -> None:
        """Repaint, and report a moved view or another pixel or other values under the cursor."""
        self.update()
        view = self.view_rect() if self.pair is not None else None
        if view != self._last_view:
            self._last_view = view
            if view is not None:
                self.evt_view_changed.emit(view)
        self.update_hover(values_changed)

    # Hover
    def hover_info(self) -> tuple[int, int, ty.Any, ty.Any] | None:
        """Return the hovered (row, col, left value, right value)."""
        if self.pair is None or self._hover is None:
            return None
        row, col = self._hover
        return row, col, self.pair.value(0, row, col), self.pair.value(1, row, col)

    def update_hover(self, values_changed: bool = False) -> None:
        """Report the pixel under the cursor, when it or its values changed."""
        hover = self.pixel_at(self._cursor) if self._cursor is not None else None
        if hover != self._hover or (values_changed and hover is not None):
            self._hover = hover
            self.evt_hover.emit(self.hover_info())
            self.update()

    # Mouse
    def divider(self, ratio: float) -> float:
        """Return the coordinate of the divider."""
        length = self.width() if self.orientation == "vertical" else self.height()
        return round(self.position * length * ratio) / ratio

    def _on_divider(self, pos: QPointF) -> bool:
        if self.pair is None or self.mode != "swipe" or self.peek:
            return False
        middle, across = (self.height() / 2, pos.y()) if self.orientation == "vertical" else (self.width() / 2, pos.x())
        along = pos.x() if self.orientation == "vertical" else pos.y()
        on_grip = abs(across - middle) <= self.GRIP_RADIUS
        return abs(along - self.divider(1.0)) <= (self.GRIP_RADIUS if on_grip else self.GRAB_DISTANCE)

    def _update_cursor(self, pos: QPointF) -> None:
        if self._drag == "pan":
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        elif self._drag == "divider" or self._on_divider(pos):
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.unsetCursor()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Start to move the divider or to pan."""
        if self.pair is None or event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        self._drag = "divider" if self._on_divider(event.position()) else "pan"
        self._drag_from = event.position()
        self._update_cursor(event.position())

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        """Move the divider, pan or report the pixel under the cursor."""
        pos = event.position()
        self._cursor = pos
        if self._drag == "divider":
            fraction = pos.x() / self.width() if self.orientation == "vertical" else pos.y() / self.height()
            self.evt_position_changed.emit(fraction)
        elif self._drag == "pan" and pos != self._drag_from:
            (x, y), scale = self.view()
            delta = pos - self._drag_from
            self._drag_from = pos
            self.set_view((x - delta.x() / scale, y - delta.y() / scale), scale)
        self._update_cursor(pos)
        self.update_hover()
        if self.mode == "side_by_side":
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        """Finish a drag."""
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = None
            self._update_cursor(event.position())

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        """Fit the images."""
        if self.pair is not None and event.button() == Qt.MouseButton.LeftButton:
            self.fit()

    def wheelEvent(self, event: QWheelEvent) -> None:
        """Zoom about the cursor."""
        delta = event.angleDelta().y()
        if self.pair is None or not delta:
            super().wheelEvent(event)
            return
        self._cursor = event.position()
        self.zoom_by(1.2 ** (delta / 120), event.position())
        event.accept()

    def leaveEvent(self, event: ty.Any) -> None:
        """Forget the hovered pixel."""
        self._cursor = None
        self.update_hover()
        super().leaveEvent(event)

    def focusOutEvent(self, event: ty.Any) -> None:
        """Stop showing the right image alone, since the release of the key goes elsewhere."""
        self.peek = False
        self.update()
        super().focusOutEvent(event)

    def focusInEvent(self, event: ty.Any) -> None:
        """Show the focus frame."""
        self.update()
        super().focusInEvent(event)

    def resizeEvent(self, event: QResizeEvent) -> None:
        """Report the new visible region."""
        super().resizeEvent(event)
        self.refresh()

    def _on_theme_changed(self) -> None:
        self.update()

    # Painting
    def render_image(self, ratio: float | None = None) -> QImage:
        """Return the current view, without the cursor and focus marks."""
        ratio = ratio or self.devicePixelRatioF()
        image = QImage(
            math.ceil(self.width() * ratio),
            math.ceil(self.height() * ratio),
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        image.setDevicePixelRatio(ratio)
        painter = QPainter(image)
        painter.setFont(self.font())
        self._paint(painter, ratio)
        painter.end()
        return image

    def paintEvent(self, event: QPaintEvent) -> None:
        """Paint the comparison."""
        painter = QPainter(self)
        ratio = self.devicePixelRatioF()
        self._paint(painter, ratio)
        if self.pair is not None:
            if self.mode == "side_by_side" and self._hover is not None:
                self._paint_crosshairs(painter, ratio)
            self._paint_readout(painter)
        if self.hasFocus():
            painter.setPen(QPen(THEMES.get_qt_color("highlight"), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(QRectF(self.rect()).adjusted(1, 1, -1, -1))

    def _paint(self, painter: QPainter, ratio: float) -> None:
        painter.fillRect(self.rect(), THEMES.get_qt_color("background"))
        pair = self.pair
        if pair is None:
            painter.setPen(THEMES.get_qt_color("text"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No images to compare")
            return
        area = QRectF(self.rect())
        left_name, right_name = self.names
        if self.peek:
            self._draw(painter, pair.picture("right"), area, area, ratio)
            self._draw_labels(painter, area, [(right_name, None)])
        elif self.mode == "swipe":
            self._paint_swipe(painter, pair, ratio)
        elif self.mode == "side_by_side":
            for pane, kind, name in zip(self.panes(), ("left", "right"), self.names):
                self._draw(painter, pair.picture(kind), pane, pane, ratio)
                self._draw_labels(painter, pane, [(name, None)])
            gap = QRectF(self.panes()[0].right(), 0, self.PANE_GAP, self.height())
            painter.fillRect(gap, THEMES.get_qt_color("foreground"))
        elif self.mode == "blink":
            self._draw(painter, pair.picture("right" if self.show_right else "left"), area, area, ratio)
            self._draw_labels(painter, area, [(right_name if self.show_right else left_name, None)])
        elif self.mode == "checkerboard":
            self._draw(painter, pair.picture("checkerboard", self.squares), area, area, ratio)
            self._draw_labels(painter, area, [(f"Top-left square: {left_name}", None)])
        else:
            self._draw(painter, pair.picture("difference"), area, area, ratio)
            legend: list[tuple[str, str | None]] = [
                (f"{left_name} brighter", LEFT_BRIGHTER),
                (f"{right_name} brighter", RIGHT_BRIGHTER),
                ("No difference", NO_DIFFERENCE),
            ]
            self._draw_labels(painter, area, legend)

    def _paint_swipe(self, painter: QPainter, pair: _ImagePair, ratio: float) -> None:
        area = QRectF(self.rect())
        first, second = QRectF(area), QRectF(area)
        at = self.divider(ratio)
        vertical = self.orientation == "vertical"
        if vertical:
            first.setRight(at)
            second.setLeft(at)
        else:
            first.setBottom(at)
            second.setTop(at)
        self._draw(painter, pair.picture("left"), area, first, ratio)
        self._draw(painter, pair.picture("right"), area, second, ratio)
        self._draw_labels(painter, first, [(self.names[0], None)])
        self._draw_labels(painter, second, [(self.names[1], None)], right=vertical, bottom=not vertical)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        surface, ink = THEMES.get_qt_color("background"), THEMES.get_qt_color("text")
        ends = (QPointF(at, 0), QPointF(at, area.height())) if vertical else (QPointF(0, at), QPointF(area.width(), at))
        for color, width in ((ink, 4), (surface, 2)):
            painter.setPen(QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
            painter.drawLine(*ends)
        painter.translate((ends[0] + ends[1]) / 2)
        if not vertical:
            painter.rotate(90)
        painter.setPen(QPen(ink, 1))
        painter.setBrush(surface)
        painter.drawEllipse(QPointF(0, 0), self.GRIP_RADIUS, self.GRIP_RADIUS)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(ink)
        for side in (-1, 1):
            painter.drawPolygon(QPolygonF([QPointF(3 * side, -4), QPointF(3 * side, 4), QPointF(8 * side, 0)]))
        painter.restore()

    def _draw(self, painter: QPainter, picture: _Pyramid, pane: QRectF, clip: QRectF, ratio: float) -> None:
        """Draw the part of a picture which is inside of `clip`."""
        if clip.isEmpty():
            return
        origin, scale = self.origin(pane, ratio), self.view()[1]
        zoom = scale * ratio
        image = picture.level(max(0, math.floor(math.log2(1 / zoom) + 1e-9)))
        # size of one source pixel on screen
        step_x = scale * picture.size.width() / image.width()
        step_y = scale * picture.size.height() / image.height()
        start_x = math.floor((clip.left() - origin.x()) / step_x) - 1
        start_y = math.floor((clip.top() - origin.y()) / step_y) - 1
        stop_x = math.ceil((clip.right() - origin.x()) / step_x) + 1
        stop_y = math.ceil((clip.bottom() - origin.y()) / step_y) + 1
        source = QRect(start_x, start_y, stop_x - start_x, stop_y - start_y) & image.rect()
        if source.isEmpty():
            return
        target = QRectF(
            origin.x() + source.x() * step_x,
            origin.y() + source.y() * step_y,
            source.width() * step_x,
            source.height() * step_y,
        )
        painter.save()
        painter.setClipRect(clip)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, zoom < 1)
        painter.drawImage(target, image, QRectF(source))
        painter.restore()

    def _draw_labels(
        self,
        painter: QPainter,
        area: QRectF,
        labels: list[tuple[str, str | None]],
        right: bool = False,
        bottom: bool = False,
    ) -> None:
        """Draw names, each with an optional color sample, in a corner of `area`; those without room are left out."""
        metrics = QFontMetrics(painter.font())
        height = metrics.height() + 6
        x, y = area.left() + self.MARGIN, area.top() + self.MARGIN
        if bottom:
            y = area.bottom() - self.MARGIN - height
        for text, color in labels:
            sample = 0 if color is None else metrics.height()
            text = metrics.elidedText(text, Qt.TextElideMode.ElideRight, 220)
            width = metrics.horizontalAdvance(text) + 16 + sample
            if right:
                x = area.right() - self.MARGIN - width
            elif x > area.left() + self.MARGIN and x + width > area.right() - self.MARGIN:
                x = area.left() + self.MARGIN
                y += height + 4
            pill = QRectF(x, y, width, height)
            if area.contains(pill):
                self._draw_pill(painter, pill, text, color, sample)
            x += width + 4

    @staticmethod
    def _draw_pill(painter: QPainter, pill: QRectF, text: str, color: str | None = None, sample: int = 0) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        surface, ink = THEMES.get_qt_color("background"), THEMES.get_qt_color("text")
        surface.setAlphaF(0.88)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(surface)
        painter.drawRoundedRect(pill, 4, 4)
        painter.setPen(QPen(ink, 1))
        if color is not None:
            side = sample * 0.6
            painter.setBrush(QColor(color))
            painter.drawRect(QRectF(pill.left() + 8, pill.center().y() - side / 2, side, side))
        painter.drawText(pill.adjusted(8 + sample, 0, -8, 0), Qt.AlignmentFlag.AlignVCenter, text)
        painter.restore()

    def _paint_readout(self, painter: QPainter) -> None:
        text = self.readout()
        if not text or self._cursor is None:
            return
        metrics = QFontMetrics(painter.font())
        width, height = metrics.horizontalAdvance(text) + 16, metrics.height() + 6
        pill = QRectF(self.MARGIN, self.height() - self.MARGIN - height, width, height)
        if self.mode == "swipe" and self.orientation == "horizontal":
            # the lower left corner holds the name of the right image
            pill.moveRight(self.width() - self.MARGIN)
        if pill.contains(self._cursor):
            pill.translate(0, -(height + self.MARGIN))
        self._draw_pill(painter, pill, text)

    def readout(self) -> str:
        """Return the pixel and values under the cursor as text."""
        info = self.hover_info()
        if info is None:
            return ""
        row, col, left, right = info
        return f"x {col}, y {row}: {_format_value(left)} | {_format_value(right)}"

    def _paint_crosshairs(self, painter: QPainter, ratio: float) -> None:
        """Mark the same image point in both panes."""
        point = self.image_point(self._cursor) if self._cursor is not None else None
        if point is None:
            return
        scale = self.view()[1]
        painter.save()
        for pane in self.panes():
            origin = self.origin(pane, ratio)
            x = round((origin.x() + point[0] * scale) * ratio) / ratio
            y = round((origin.y() + point[1] * scale) * ratio) / ratio
            painter.setClipRect(pane)
            for color, width in ((THEMES.get_qt_color("background"), 3), (THEMES.get_qt_color("text"), 1)):
                painter.setPen(QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
                painter.drawLine(QPointF(pane.left(), y), QPointF(x - 6, y))
                painter.drawLine(QPointF(x + 6, y), QPointF(pane.right(), y))
                painter.drawLine(QPointF(x, pane.top()), QPointF(x, y - 6))
                painter.drawLine(QPointF(x, y + 6), QPointF(x, pane.bottom()))
        painter.restore()


# Widget --------------------------------------------------------------------------------------------------------------
class QtCompareView(QWidget):
    """Judge the difference between two images, for example before and after a correction.

    The images are aligned at the top-left corner in pixel coordinates; if their shapes differ, the view covers both
    and only the image that has a pixel is shown there. In the difference view, matching pixels are black, pixels
    where the left image is brighter are green and pixels where the right image is brighter are magenta.

    To compare two layers of a napari viewer, use `qtextraplot._napari.image.compare.LayerComparison`, which has the
    same modes and colors.

    Parameters
    ----------
    parent
        Parent widget.
    mode
        One of "swipe", "side_by_side", "blink", "checkerboard" and "difference".
    contrast_limits
        Values shown as the first and last color of the colormap, for both 2D images. By default they are the smallest
        and largest finite values.
    contrast
        Without `contrast_limits`, "shared" uses the joint range of both images, so that equal values have equal
        colors, and "individual" uses the range of each image.
    colormap
        Colors of 2D images: None for grayscale, an (N, 3) or (N, 4) array, or the name of a matplotlib or napari
        colormap if either is installed.
    show_toolbar
        Show the row with the mode selector and the view controls.
    """

    evt_mode_changed = Signal(str)
    evt_position_changed = Signal(float)
    # (x, y, width, height) of the visible region in image pixels
    evt_view_changed = Signal(object)
    # (row, col, left value, right value), or None outside of both images
    evt_hover = Signal(object)

    KEY_STEP = 0.02

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        mode: CompareViewMode = "swipe",
        contrast_limits: Limits | None = None,
        contrast: Contrast = "shared",
        colormap: str | np.ndarray | None = None,
        show_toolbar: bool = True,
    ) -> None:
        super().__init__(parent)
        self._fixed_limits: Limits | None = None
        self._contrast: Contrast = "shared"
        self._lut = _make_lut(colormap)
        self._paused = False
        self._blink_timer = QTimer(self)
        self._blink_timer.setInterval(600)
        self._blink_timer.timeout.connect(self._on_blink)

        self._canvas = _CompareCanvas(self)
        self._canvas.evt_position_changed.connect(self.set_position)
        self._canvas.evt_view_changed.connect(self.evt_view_changed)
        self._canvas.evt_hover.connect(self.evt_hover)
        self.setFocusProxy(self._canvas)
        self._toolbar = self._make_toolbar()
        self._toolbar.setVisible(show_toolbar)
        hp.make_v_layout(self._toolbar, self._canvas, stretch_id=1, spacing=4, margin=0, parent=self)

        self.set_contrast_limits(contrast_limits, contrast)
        self._check_mode(mode)
        self._canvas.mode = mode
        self._sync_toolbar()

    def _make_toolbar(self) -> QWidget:
        toolbar = QWidget(self)
        self._mode_toggle = hp.make_toggle(toolbar, *COMPARE_VIEW_MODES.values(), value="Swipe")
        self._mode_toggle.setFixedHeight(32)
        self._mode_toggle.setStyleSheet("QLabel { padding: 0px 6px; }")  # keeps the text off the edges
        for index, (button, tooltip) in enumerate(zip(self._mode_toggle.buttons, MODE_TOOLTIPS.values())):
            button.setToolTip(f"{tooltip} (press {index + 1})")
        self._mode_toggle.button_group.idClicked.connect(self._on_mode_clicked)

        self._orientation_btn = hp.make_qta_btn(
            toolbar,
            "mdi6.arrow-split-horizontal",
            func=self._on_turn_divider,
            size_preset="average",
        )
        self._pause_btn = hp.make_qta_btn(toolbar, "mdi6.pause", func=self._on_toggle_pause, size_preset="average")
        self._interval_spin = hp.make_int_spin_box(
            toolbar,
            *BLINK_RANGE,
            step_size=100,
            value=self._blink_timer.interval(),
            suffix=" ms",
            tooltip="Time for which each image is shown",
            expand=False,
            keyboard_tracking=False,
            func=self.set_blink_interval,
        )
        self._squares_spin = hp.make_int_spin_box(
            toolbar,
            *SQUARES_RANGE,
            value=self._canvas.squares,
            suffix=" squares",
            tooltip="Number of squares along the longer side of the images",
            expand=False,
            keyboard_tracking=False,
            func=self.set_squares,
        )
        self._interval_spin.setFixedSize(134, 26)
        self._squares_spin.setFixedSize(164, 26)
        self._fit_btn = hp.make_qta_btn(
            toolbar,
            "zoom_out",
            tooltip="Fit the images to the view (double click)",
            func=self.fit,
            size_preset="average",
        )
        self._actual_btn = hp.make_btn(
            toolbar,
            "1:1",
            tooltip="Show each image pixel as one screen pixel",
            func=self._on_actual_size,
        )
        self._actual_btn.setFixedSize(64, 26)

        # one page per kind of control, so that the width of the toolbar does not depend on the mode
        self._control_pages: dict[CompareViewMode, int] = {"swipe": 1, "blink": 2, "checkerboard": 3}
        self._controls = hp.make_stacked_widget(QWidget(toolbar), parent=toolbar)
        for widgets in ((self._orientation_btn,), (self._pause_btn, self._interval_spin), (self._squares_spin,)):
            page = QWidget(toolbar)
            hp.make_h_layout(*widgets, spacing=6, margin=0, stretch_after=True, parent=page)
            self._controls.addWidget(page)
        # the stylesheet lets spin boxes shrink until their text is cut off
        self._controls.setFixedWidth(164)

        layout = hp.make_h_layout(self._mode_toggle, self._controls, spacing=6, margin=0, parent=toolbar)
        layout.addStretch(1)
        layout.addWidget(self._fit_btn)
        layout.addWidget(self._actual_btn)
        return toolbar

    # Images ----------------------------------------------------------------------------------------------------------
    def set_images(
        self,
        left: np.ndarray,
        right: np.ndarray,
        left_name: str = "Before",
        right_name: str = "After",
    ) -> None:
        """Show two images; they are copied, so later changes to the arrays do not affect the view.

        The zoom and the visible region are kept when the new images cover the same area as the previous ones.

        Parameters
        ----------
        left, right
            2D arrays of any numeric type or bool, or RGB(A) arrays of type uint8 or of floats, which are clipped to
            0-1. A 2D and an RGB image can be combined. NaN is transparent.
        left_name, right_name
            Names shown next to the images.
        """
        pair = _ImagePair(_check_image(left, "left"), _check_image(right, "right"))
        pair.set_display(pair.limits(self._fixed_limits, self._contrast), self._lut)
        previous = self._canvas.pair
        self._canvas.pair = pair
        self._canvas.names = (left_name, right_name)
        self._sync_toolbar()
        if previous is None or (previous.width, previous.height) != (pair.width, pair.height):
            self._canvas.fit(values_changed=True)
        else:
            self._canvas.refresh(values_changed=True)

    def clear(self) -> None:
        """Remove both images."""
        self._canvas.pair = None
        self._sync_toolbar()
        self._canvas.fit()

    @property
    def contrast_limits(self) -> tuple[Limits, Limits] | None:
        """Limits applied to the left and right image, or None without images."""
        pair = self._canvas.pair
        return None if pair is None else pair.limits(self._fixed_limits, self._contrast)

    def set_contrast_limits(self, limits: ty.Sequence[float] | None = None, contrast: Contrast = "shared") -> None:
        """Set the limits of both 2D images; None uses the "shared" or "individual" finite range of the images."""
        if contrast not in ("shared", "individual"):
            raise ValueError(f"Invalid contrast '{contrast}', expected 'shared' or 'individual'.")  # noqa: TRY003
        self._fixed_limits = None if limits is None else _check_limits(limits)
        self._contrast = contrast
        self._apply_display()

    def set_colormap(self, colormap: str | np.ndarray | None) -> None:
        """Set the colors of 2D images: None for grayscale, an (N, 3) or (N, 4) array, or a colormap name."""
        self._lut = _make_lut(colormap)
        self._apply_display()

    def _apply_display(self) -> None:
        limits = self.contrast_limits
        if self._canvas.pair is not None and limits is not None:
            self._canvas.pair.set_display(limits, self._lut)
            self._canvas.update()

    # Modes -----------------------------------------------------------------------------------------------------------
    @staticmethod
    def _check_mode(mode: str) -> None:
        if mode not in COMPARE_VIEW_MODES:
            raise ValueError(f"Invalid comparison mode '{mode}', expected one of {tuple(COMPARE_VIEW_MODES)}.")  # noqa: TRY003

    @property
    def mode(self) -> CompareViewMode:
        """Current comparison mode."""
        return self._canvas.mode

    def set_mode(self, mode: CompareViewMode) -> None:
        """Set the comparison mode."""
        self._check_mode(mode)
        if mode == self.mode:
            return
        self._canvas.mode = mode
        self._canvas.peek = False
        self._canvas.show_right = False
        self._sync_toolbar()
        self._canvas.refresh()
        self.evt_mode_changed.emit(mode)

    @property
    def position(self) -> float:
        """Position of the divider as a fraction of the view, from the left or the top."""
        return self._canvas.position

    def set_position(self, position: float) -> None:
        """Set the position of the divider as a fraction of the view, from the left or the top."""
        position = min(max(float(position), 0.0), 1.0)
        if position == self.position:
            return
        self._canvas.position = position
        self._canvas.update()
        self.evt_position_changed.emit(position)

    @property
    def orientation(self) -> Orientation:
        """Orientation of the divider."""
        return self._canvas.orientation

    def set_orientation(self, orientation: Orientation) -> None:
        """Set the orientation of the divider; the left image is on the left of it or above it."""
        if orientation not in ORIENTATIONS:
            raise ValueError(  # noqa: TRY003
                f"Invalid orientation '{orientation}', expected 'vertical' or 'horizontal'.",
            )
        self._canvas.orientation = orientation
        self._canvas.update()
        self._sync_toolbar()

    @property
    def blink_interval(self) -> int:
        """Time for which each image is shown in the blink mode, in milliseconds."""
        return self._blink_timer.interval()

    def set_blink_interval(self, interval: int) -> None:
        """Set the time for which each image is shown in the blink mode, in milliseconds (200 to 5000)."""
        self._blink_timer.setInterval(min(max(int(interval), BLINK_RANGE[0]), BLINK_RANGE[1]))
        self._sync_toolbar()

    @property
    def blink_paused(self) -> bool:
        """Whether the blink mode stays on one image."""
        return self._paused

    def set_blink_paused(self, paused: bool) -> None:
        """Stay on the visible image of the blink mode, or continue to alternate."""
        self._paused = bool(paused)
        self._sync_toolbar()

    @property
    def squares(self) -> int:
        """Number of checkerboard squares along the longer side of the images."""
        return self._canvas.squares

    def set_squares(self, squares: int) -> None:
        """Set the number of checkerboard squares along the longer side of the images (2 to 40)."""
        self._canvas.squares = min(max(int(squares), SQUARES_RANGE[0]), SQUARES_RANGE[1])
        if self._canvas.pair is not None:
            self._canvas.pair.drop_checkerboard()
        self._canvas.update()
        self._sync_toolbar()

    # View ------------------------------------------------------------------------------------------------------------
    @property
    def zoom(self) -> float:
        """Size of one image pixel in screen pixels; 1 is a 1:1 view, also on high-DPI screens."""
        return self._canvas.view()[1] * self._canvas.devicePixelRatioF()

    def set_zoom(self, zoom: float) -> None:
        """Set the size of one image pixel in screen pixels, keeping the middle of the view."""
        if self._canvas.pair is not None:
            self._canvas.set_view(self._canvas.view()[0], float(zoom) / self._canvas.devicePixelRatioF())

    def fit(self) -> None:
        """Fit the images to the view, and keep them fitted when it is resized."""
        self._canvas.fit()

    def to_image(self) -> QImage:
        """Return the current view, with the names and the divider but without the cursor marks."""
        layout = self.layout()
        if not self.isVisible() and layout is not None:
            layout.activate()
        return self._canvas.render_image()

    # Events ----------------------------------------------------------------------------------------------------------
    def _sync_toolbar(self) -> None:
        """Show the state in the toolbar and run the timer only while the images alternate."""
        mode, has_images = self.mode, self._canvas.pair is not None
        self._mode_toggle.buttons[list(COMPARE_VIEW_MODES).index(mode)].setChecked(True)
        self._controls.setCurrentIndex(self._control_pages.get(mode, 0))
        turned = "horizontal" if self.orientation == "vertical" else "vertical"
        self._orientation_btn.set_qta(f"mdi6.arrow-split-{turned}")
        self._orientation_btn.setToolTip(f"Use a {turned} divider")
        self._pause_btn.set_qta("mdi6.play" if self._paused else "mdi6.pause")
        self._pause_btn.setToolTip("Continue (press Space)" if self._paused else "Pause (press Space)")
        with hp.qt_signals_blocked(self._interval_spin, self._squares_spin):
            self._interval_spin.setValue(self.blink_interval)
            self._squares_spin.setValue(self.squares)
        for button in (self._fit_btn, self._actual_btn):
            button.setEnabled(has_images)
        blinking = mode == "blink" and has_images and not self._paused and self.isVisible()
        if blinking != self._blink_timer.isActive():
            if blinking:
                self._blink_timer.start()
            else:
                self._blink_timer.stop()

    def _on_mode_clicked(self, index: int) -> None:
        self.set_mode(list(COMPARE_VIEW_MODES)[index])

    def _on_turn_divider(self) -> None:
        self.set_orientation("horizontal" if self.orientation == "vertical" else "vertical")

    def _on_toggle_pause(self) -> None:
        self.set_blink_paused(not self._paused)

    def _on_actual_size(self) -> None:
        self.set_zoom(1.0)

    def _on_blink(self) -> None:
        self._canvas.show_right = not self._canvas.show_right
        self._canvas.update()

    def showEvent(self, event: ty.Any) -> None:
        """Start to alternate if needed."""
        super().showEvent(event)
        self._sync_toolbar()

    def hideEvent(self, event: ty.Any) -> None:
        """Stop the timer."""
        super().hideEvent(event)
        self._blink_timer.stop()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Pick a mode (1-5), move the divider (arrows), zoom (+ and -), pause or show the right image (Space)."""
        key = event.key()
        steps = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}
        if self.orientation == "horizontal":
            steps.update({Qt.Key.Key_Up: -1, Qt.Key.Key_Down: 1})
        if Qt.Key.Key_1 <= key <= Qt.Key.Key_5:
            self.set_mode(list(COMPARE_VIEW_MODES)[int(key) - int(Qt.Key.Key_1)])
        elif key in steps and self.mode == "swipe":
            self.set_position(self.position + steps[Qt.Key(key)] * self.KEY_STEP)
        elif key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal, Qt.Key.Key_Minus):
            self._canvas.zoom_by(1 / 1.2 if key == Qt.Key.Key_Minus else 1.2)
        elif key == Qt.Key.Key_Space and self.mode == "blink":
            if not event.isAutoRepeat():
                self._on_toggle_pause()
        elif key == Qt.Key.Key_Space and self.mode != "side_by_side":
            self._canvas.peek = True
            self._canvas.update()
        else:
            super().keyPressEvent(event)

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        """Return from the right image to the comparison."""
        if event.key() == Qt.Key.Key_Space and self._canvas.peek:
            if not event.isAutoRepeat():
                self._canvas.peek = False
                self._canvas.update()
            return
        super().keyReleaseEvent(event)

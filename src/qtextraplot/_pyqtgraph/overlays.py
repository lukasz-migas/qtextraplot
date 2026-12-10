"""Native PyQtGraph items with the notifications needed by plot overlays."""

from __future__ import annotations

import typing as ty

import pyqtgraph as pg
from numpy.typing import ArrayLike
from pyqtgraph.graphicsItems.LegendItem import ItemSample
from pyqtgraph.graphicsItems.ScatterPlotItem import drawSymbol
from qtpy.QtCore import QObject, QRectF, Qt, Signal
from qtpy.QtGui import QKeyEvent, QPainter
from qtpy.QtWidgets import QGraphicsItem

from qtextraplot.config import CANVAS


class ImageItem(pg.ImageItem):
    """Image item that reports changes to its display scale."""

    display_changed = Signal()

    def setLevels(self, levels: ArrayLike | None, update: bool = True) -> None:
        """Set display levels and notify any color scale."""
        super().setLevels(levels, update=update)
        self.display_changed.emit()

    def setColorMap(self, colorMap: pg.ColorMap | str) -> None:
        """Set the colormap and notify any color scale."""
        super().setColorMap(colorMap)
        self.display_changed.emit()


class _Visibility(QObject):
    changed = Signal()


class FillBetweenItem(pg.FillBetweenItem):
    """Filled path that can notify a legend when its visibility changes."""

    def __init__(self, *args: ty.Any, **kwargs: ty.Any) -> None:
        super().__init__(*args, **kwargs)
        self._visibility = _Visibility()

    @property
    def visibleChanged(self) -> ty.Any:
        """Return the signal emitted when the item visibility changes."""
        return self._visibility.changed

    def itemChange(self, change: QGraphicsItem.GraphicsItemChange, value: ty.Any) -> ty.Any:
        """Forward Qt's visibility notification to legend samples."""
        if change == self.GraphicsItemChange.ItemVisibleHasChanged and hasattr(self, "_visibility"):
            self._visibility.changed.emit()
        return super().itemChange(change, value)


class SeriesSample(ItemSample):
    """Draw a representative style for a live item and toggle its visibility."""

    def __init__(self, item: QGraphicsItem) -> None:
        super().__init__(item)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setToolTip("Show or hide this series")
        if hasattr(item, "visibleChanged"):
            item.visibleChanged.connect(self.update)
        if hasattr(item, "opacityChanged"):
            item.opacityChanged.connect(self.update)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Toggle series visibility with Space or Enter."""
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.item.setVisible(not self.item.isVisible())
            self.update()
            self.sigClicked.emit(self.item)
            event.accept()
        else:
            super().keyPressEvent(event)

    def paint(self, painter: QPainter, *_args: ty.Any) -> None:
        """Render a line, marker, or swatch using the current item's style."""
        item = self.item
        visible = item.isVisible()
        painter.save()
        painter.setOpacity(item.opacity() if visible else 0.3)
        if isinstance(item, pg.ScatterPlotItem):
            if item.data.size:
                point = item.data[0]
                marker = point["symbol"] if point["symbol"] is not None else item.opts["symbol"]
                pen = point["pen"] if point["pen"] is not None else item.opts["pen"]
                brush = point["brush"] if point["brush"] is not None else item.opts["brush"]
                painter.save()
                painter.translate(10, 10)
                drawSymbol(painter, marker, 10, pg.mkPen(pen), pg.mkBrush(brush))
                painter.restore()
        elif isinstance(item, (pg.BarGraphItem, pg.FillBetweenItem, pg.ImageItem)):
            if isinstance(item, pg.ImageItem):
                cmap = item.getColorMap()
                color = cmap.map(0.65, mode="qcolor") if cmap is not None else "#888888"
                painter.setPen(pg.mkPen(None))
                painter.setBrush(pg.mkBrush(color))
            elif isinstance(item, pg.BarGraphItem):
                painter.setPen(pg.mkPen(item.opts["pen"]))
                painter.setBrush(pg.mkBrush(item.opts["brush"]))
            else:
                painter.setPen(item.pen())
                painter.setBrush(item.brush())
            painter.drawRect(QRectF(2, 4, 16, 12))
        else:
            painter.setPen(pg.mkPen(item.opts["pen"]))
            painter.drawLine(1, 10, 19, 10)
        if not visible:
            painter.setOpacity(1)
            painter.setPen(pg.mkPen(CANVAS.as_hex("axis")))
            painter.drawLine(3, 17, 17, 3)
        if self.hasFocus():
            painter.setOpacity(1)
            painter.setPen(pg.mkPen(CANVAS.as_hex("axis"), style=Qt.PenStyle.DotLine))
            painter.setBrush(pg.mkBrush(None))
            painter.drawRect(QRectF(0.5, 0.5, 19, 19))
        painter.restore()

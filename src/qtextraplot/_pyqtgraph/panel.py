"""Optional navigation and export controls for PyQtGraph views."""

from __future__ import annotations

import typing as ty
from pathlib import Path

import pyqtgraph as pg
from qtextra import helpers as hp
from qtpy.QtCore import QEvent, QObject, QPointF, Qt
from qtpy.QtGui import QActionGroup
from qtpy.QtWidgets import QFileDialog, QMessageBox, QToolBar, QToolButton, QWidget

from qtextraplot.config import CANVAS

if ty.TYPE_CHECKING:
    from qtextraplot._pyqtgraph.views import PyQtGraphCanvas


class PlotPanel(QWidget):
    """Display a PyQtGraph canvas with navigation, inspection, and export controls."""

    def __init__(self, canvas: PyQtGraphCanvas, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._canvas = canvas
        self._view_box = canvas.getViewBox()
        toolbar = QToolBar("Plot controls", self)
        toolbar.setAccessibleName("Plot controls")
        toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        toolbar.setMovable(False)

        fit = toolbar.addAction("Fit")
        fit.setToolTip("Fit the view to the plotted data")
        fit.triggered.connect(canvas.on_reset_zoom)
        toolbar.addSeparator()

        drag_modes = QActionGroup(toolbar)
        self._pan = toolbar.addAction("Pan")
        self._zoom = toolbar.addAction("Box zoom")
        for action, tooltip in (
            (self._pan, "Drag to pan. Scroll to zoom."),
            (self._zoom, "Drag a rectangle to zoom into it."),
        ):
            action.setCheckable(True)
            action.setToolTip(tooltip)
            drag_modes.addAction(action)
        self._pan.triggered.connect(lambda: self._view_box.setMouseMode(pg.ViewBox.PanMode))
        self._zoom.triggered.connect(lambda: self._view_box.setMouseMode(pg.ViewBox.RectMode))
        self._view_box.sigStateChanged.connect(self._sync_mouse_mode)
        self._sync_mouse_mode()
        toolbar.addSeparator()

        grid = toolbar.addAction("Grid")
        grid.setCheckable(True)
        grid.setChecked(True)
        grid.setToolTip("Show the plot grid")
        grid.toggled.connect(lambda visible: canvas.showGrid(x=visible, y=visible))
        self._crosshair_action = toolbar.addAction("Crosshair")
        self._crosshair_action.setCheckable(True)
        self._crosshair_action.setToolTip("Draw guide lines at the pointer")
        self._crosshair_action.toggled.connect(self._toggle_crosshair)
        toolbar.addSeparator()

        copy = toolbar.addAction("Copy image")
        copy.triggered.connect(canvas.copy_to_clipboard)
        save = toolbar.addAction("Save image...")
        save.triggered.connect(self._save_image)

        for action in toolbar.actions():
            if not action.isSeparator():
                button = toolbar.widgetForAction(action)
                button.setProperty("plotControl", True)
                button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
                button.setAccessibleName(action.text())
        overflow = toolbar.findChild(QToolButton, "qt_toolbar_ext_button")
        if overflow is not None:
            overflow.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            overflow.setAccessibleName("More plot controls")
            overflow.setToolTip("More plot controls")
            QWidget.setTabOrder(toolbar.widgetForAction(save), overflow)
        toolbar.setStyleSheet("""
            QToolButton[plotControl="true"] {
                padding: 5px 8px;
                margin: 2px 1px;
                border: 1px solid transparent;
                border-radius: 3px;
            }
            QToolButton[plotControl="true"]:hover {
                color: palette(text);
                background: palette(base);
            }
            QToolButton[plotControl="true"]:checked,
            QToolButton[plotControl="true"]:pressed {
                color: palette(text);
                background: palette(base);
                border-color: palette(highlight);
            }
            QToolButton#qt_toolbar_ext_button {
                background: palette(base);
                border: 1px solid transparent;
                border-radius: 3px;
            }
            QToolButton[plotControl="true"]:focus,
            QToolButton#qt_toolbar_ext_button:focus {
                border-color: palette(button-text);
            }
        """)

        self._coordinates = hp.make_label(self, "X: -    Y: -")
        self._coordinates.setAccessibleName("Pointer coordinates")
        self._coordinates.setContentsMargins(8, 2, 8, 2)
        hp.make_v_layout(toolbar, canvas, self._coordinates, stretch_id=1, margin=0, spacing=0, parent=self)

        self._vertical = pg.InfiniteLine(angle=90)
        self._horizontal = pg.InfiniteLine(angle=0)
        for line in (self._vertical, self._horizontal):
            line.setZValue(1000)
            line.hide()
            self._view_box.addItem(line, ignoreBounds=True)
        self._update_crosshair_pen()
        CANVAS.evt_theme_changed.connect(self._update_crosshair_pen)
        canvas.scene().sigMouseMoved.connect(self._track_pointer)
        canvas.viewport().installEventFilter(self)

    def _sync_mouse_mode(self, _view_box: pg.ViewBox | None = None) -> None:
        is_zoom = self._view_box.getState(copy=False)["mouseMode"] == pg.ViewBox.RectMode
        self._zoom.setChecked(is_zoom)
        self._pan.setChecked(not is_zoom)

    def _update_crosshair_pen(self) -> None:
        pen = pg.mkPen(CANVAS.as_hex("axis"), style=Qt.PenStyle.DashLine)
        self._vertical.setPen(pen)
        self._horizontal.setPen(pen)

    def _toggle_crosshair(self, visible: bool) -> None:
        if not visible:
            self._vertical.hide()
            self._horizontal.hide()

    def _track_pointer(self, position: QPointF) -> None:
        if not self._view_box.sceneBoundingRect().contains(position):
            self._clear_pointer()
            return
        point = self._view_box.mapSceneToView(position)
        self._coordinates.setText(f"X: {point.x():.6g}    Y: {point.y():.6g}")
        if self._crosshair_action.isChecked():
            self._vertical.setPos(point.x())
            self._horizontal.setPos(point.y())
            self._vertical.show()
            self._horizontal.show()

    def _clear_pointer(self) -> None:
        self._coordinates.setText("X: -    Y: -")
        self._vertical.hide()
        self._horizontal.hide()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Clear pointer graphics when leaving or hiding the canvas viewport."""
        if event.type() in (QEvent.Type.Leave, QEvent.Type.Hide):
            self._clear_pointer()
        return super().eventFilter(watched, event)

    def _save_image(self) -> None:
        dialog = QFileDialog(self, "Save plot image")
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setNameFilter("PNG image (*.png)")
        dialog.setDefaultSuffix("png")
        accepted = dialog.exec()
        paths = dialog.selectedFiles()
        dialog.deleteLater()
        if accepted and paths:
            try:
                self._canvas.savefig(Path(paths[0]), image_format="PNG")
            except OSError as error:
                QMessageBox.warning(self, "Could not save plot", str(error))

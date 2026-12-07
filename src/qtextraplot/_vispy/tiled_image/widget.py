"""Qt-embeddable tiled image widget for large sparse images."""

from __future__ import annotations

import typing as ty

import numpy as np
from qtpy.QtCore import QTimer
from scipy import sparse
from vispy.scene import AxisWidget, SceneCanvas, ViewBox
from vispy.util import keys

from qtextraplot._vispy.camera import BoxZoomCameraMixin
from qtextraplot._vispy.models.extents import Extents
from qtextraplot._vispy.tiled_image._pyramid import SparsePyramid
from qtextraplot._vispy.tiled_image._tile_visual import TiledImageVisual


class TiledImageWidget(SceneCanvas, BoxZoomCameraMixin):
    """Qt widget for displaying very large sparse images with non-uniform axes.

    Uses a multi-resolution pyramid approach: when zoomed out, a low-resolution
    overview is shown. As the user zooms in, progressively higher resolution
    tiles are loaded and displayed. Empty (zero) tiles are skipped entirely.

    Non-uniform pixel sizes on the x-axis (e.g. m/z) are handled by mapping
    each tile to its correct world-space rectangle.

    Parameters
    ----------
    parent : QWidget or None
        Parent Qt widget.
    facecolor : str
        Background color of the canvas.
    x_label : str
        Label for the x-axis (e.g. "m/z").
    y_label : str
        Label for the y-axis (e.g. "Drift time (ms)").
    tile_size : int
        Tile size in pixels for the pyramid.
    """

    camera_kwargs: ty.ClassVar[dict[str, ty.Any]] = {
        "color": (0.0, 0.0, 0.0, 0.3),
        "border_color": "white",
        "is_1d": False,
    }
    view_kwargs: ty.ClassVar[dict[str, ty.Any]] = {"row": 0, "col": 1}

    def __init__(
        self,
        parent=None,
        facecolor: str = "black",
        x_label: str = "",
        y_label: str = "",
        tile_size: int = 256,
        **kwargs,
    ) -> None:
        SceneCanvas.__init__(self, keys="interactive", parent=parent, decorate=False)
        self.unfreeze()
        self._send_hover_events = True

        self._tile_size = tile_size
        self._tiled_visual: TiledImageVisual | None = None
        self._pyramid: SparsePyramid | None = None

        # Layout
        self.grid = self.central_widget.add_grid(spacing=0, bgcolor=facecolor)
        self.view: ViewBox = self.grid.add_view(**self.view_kwargs)
        self._extents = Extents()
        self._kwargs = {"facecolor": facecolor, "x_label": x_label, "y_label": y_label}

        # Camera
        BoxZoomCameraMixin.__init__(self, **self.camera_kwargs)
        self.callbacks = kwargs.pop("callbacks", {})
        self._kwargs.update(**kwargs)

        # Events
        self.events.mouse_double_click.connect(self._on_mouse_double_click)
        self.events.key_press.connect(self._on_key_press)
        self.events.key_release.connect(self._on_key_release)

        # Debounce timer for tile updates
        self._tile_update_timer = QTimer()
        self._tile_update_timer.setSingleShot(True)
        self._tile_update_timer.setInterval(50)  # ms
        self._tile_update_timer.timeout.connect(self._do_tile_update)

        # Connect camera zoom events
        self.view.camera.events.zoom.connect(self._schedule_tile_update)

        # Key state
        self._key_control = False
        self._key_shift = False
        self._key_alt = False

        # Axes
        self.x_axis = None
        self.y_axis = None

    def _setup_axes(
        self,
        label_color: str = "#FFFFFF",
        x_label: str = "",
        y_label: str = "",
        font_size: int = 10,
        axis_label_margin: int = 50,
    ) -> None:
        """Set up x/y axes."""
        if self.x_axis is not None:
            return  # Already initialized

        self.x_axis = AxisWidget(
            orientation="bottom",
            axis_label=x_label,
            axis_font_size=font_size,
            axis_label_margin=axis_label_margin,
            tick_label_margin=20,
            axis_color=label_color,
            text_color=label_color,
        )
        self.x_axis.height_max = 80
        self.grid.add_widget(self.x_axis, row=1, col=1)

        self.y_axis = AxisWidget(
            axis_label=y_label,
            axis_font_size=font_size,
            axis_label_margin=axis_label_margin,
            tick_label_margin=10,
            axis_color=label_color,
            text_color=label_color,
        )
        self.y_axis.width_max = 80
        self.grid.add_widget(self.y_axis, row=0, col=0)

        self.x_axis.link_view(self.view)
        self.y_axis.link_view(self.view)

    @property
    def callbacks(self):
        return self.view.camera.callbacks

    @callbacks.setter
    def callbacks(self, value):
        self.view.camera.callbacks = value

    @property
    def camera(self):
        return self.view.camera

    def set_data(
        self,
        data: sparse.spmatrix,
        x_values: np.ndarray,
        y_values: np.ndarray | None = None,
        colormap: str = "viridis",
        clim: tuple[float, float] | None = None,
    ) -> None:
        """Set the sparse image data and build the pyramid.

        Parameters
        ----------
        data : sparse.spmatrix
            Sparse matrix of shape (n_rows, n_cols). Can be CSR or CSC.
        x_values : np.ndarray
            World coordinate for each column (e.g. m/z values).
            Must be monotonically increasing.
        y_values : np.ndarray or None
            World coordinate for each row (e.g. drift time bins).
            If None, defaults to arange(n_rows).
        colormap : str
            VisPy colormap name (default 'viridis').
        clim : tuple[float, float] or None
            Contrast limits. If None, auto-computed from data range.
        """
        # Clear previous
        self.clear()

        # Build pyramid
        self._pyramid = SparsePyramid(data, x_values, y_values, tile_size=self._tile_size)

        # Setup axes
        facecolor = self._kwargs.get("facecolor", "black")
        label_color = "#000000" if facecolor in ("white", "#FFFFFF") else "#FFFFFF"
        self._setup_axes(
            label_color=label_color,
            x_label=self._kwargs.get("x_label", ""),
            y_label=self._kwargs.get("y_label", ""),
        )

        # Create tiled visual
        self._tiled_visual = TiledImageVisual(
            self._pyramid,
            colormap=colormap,
            clim=clim,
            parent=self.view.scene,
        )

        # Set view to full extent
        x0, x1 = self._pyramid.x_map.world_extent
        y0, y1 = self._pyramid.y_map.world_extent
        self._extents.reset()
        self._extents.add_range(x0, x1, y0, y1)
        self.set_xy_view(x0, x1, y0, y1)

        # Initial tile load
        self._do_tile_update()

    def set_colormap(self, colormap: str) -> None:
        """Change the colormap."""
        if self._tiled_visual is not None:
            self._tiled_visual.colormap = colormap

    def set_clim(self, clim: tuple[float, float]) -> None:
        """Change the contrast limits."""
        if self._tiled_visual is not None:
            self._tiled_visual.clim = clim

    def set_xy_view(self, x_min: float, x_max: float, y_min: float, y_max: float) -> None:
        """Set camera view to given world-space range."""
        self.view.camera.simple_zoom(x_min, x_max, y_min, y_max)
        self.view.camera.set_extents(x_min, x_max, y_min, y_max)
        self.view.camera.set_default_state()

    def _schedule_tile_update(self, event=None) -> None:
        """Schedule a debounced tile update."""
        self._tile_update_timer.start()

    def _do_tile_update(self) -> None:
        """Actually update the visible tiles based on current camera."""
        if self._tiled_visual is None:
            return

        rect = self.view.camera.rect
        canvas_size = self.size

        self._tiled_visual.update_tiles(
            world_x0=rect.left,
            world_x1=rect.right,
            world_y0=rect.bottom,
            world_y1=rect.top,
            screen_width=canvas_size[0],
            screen_height=canvas_size[1],
        )
        self.update()

    def clear(self) -> None:
        """Clear the current image."""
        self._extents.reset()
        if self._tiled_visual is not None:
            self._tiled_visual.clear()
            self._tiled_visual.parent = None
            self._tiled_visual = None
        self._pyramid = None

    def on_resize(self, event) -> None:
        """Handle canvas resize."""
        super().on_resize(event)
        self._schedule_tile_update()

    def _on_mouse_double_click(self, event):
        if event.button == 1:
            self.view.camera.reset()
            self._schedule_tile_update()

    def _on_key_press(self, event):
        self._key_control = keys.CONTROL in event.modifiers
        self._key_shift = keys.SHIFT in event.modifiers
        self._key_alt = keys.ALT in event.modifiers

    def _on_key_release(self, event):
        self._key_control = keys.CONTROL in event.modifiers
        self._key_shift = keys.SHIFT in event.modifiers
        self._key_alt = keys.ALT in event.modifiers

    def savefig(self, path, dpi: int = 150, **kwargs) -> None:
        """Export figure."""
        from imageio import imwrite

        im_array = self.render()
        imwrite(path, im_array, dpi=(dpi, dpi))

    def repaint(self, repaint: bool = True) -> None:
        """Repaint."""
        if repaint:
            self.update()

    def get_xy_limits(self) -> tuple[float, float, float, float]:
        """Get x/y-axis limits."""
        return self._extents.get_xy()

    def get_xy_zoom(self) -> tuple[float, float, float, float]:
        """Get current zoom level."""
        return self.camera.extent


if __name__ == "__main__":  # pragma: no cover
    import sys

    from qtpy.QtWidgets import QApplication, QDialog, QVBoxLayout

    app = QApplication.instance() or QApplication(sys.argv)

    # Create demo sparse data simulating a mass spec / ion mobility image
    # 300k scans x 4k m/z bins, ~0.1% fill rate
    n_scans = 10_000  # smaller for demo; real data would be 300k
    n_mz_bins = 4_000

    # Non-uniform m/z axis: quadratic spacing (pixels get wider at higher m/z)
    mz_start = 100.0
    mz_end = 2000.0
    t = np.linspace(0, 1, n_mz_bins)
    mz_values = mz_start + (mz_end - mz_start) * t**2  # quadratic spacing

    # Drift time axis (uniform)
    dt_values = np.linspace(0.5, 50.0, n_scans)

    # Generate sparse data with a few "hot spots"
    rng = np.random.default_rng(42)
    nnz = int(n_scans * n_mz_bins * 0.001)  # 0.1% fill
    rows = rng.integers(0, n_scans, nnz)
    cols = rng.integers(0, n_mz_bins, nnz)
    vals = rng.exponential(100, nnz).astype(np.float32)

    # Add some structured features (diagonal band, spots)
    for i in range(200):
        r = int(n_scans * 0.3 + i * 10)
        c = int(n_mz_bins * 0.2 + i * 5)
        if r < n_scans and c < n_mz_bins:
            rows = np.append(rows, np.clip(rng.integers(r - 20, r + 20, 50), 0, n_scans - 1))
            cols = np.append(cols, np.clip(rng.integers(c - 5, c + 5, 50), 0, n_mz_bins - 1))
            vals = np.append(vals, rng.exponential(500, 50).astype(np.float32))

    data = sparse.csr_matrix((vals, (rows, cols)), shape=(n_scans, n_mz_bins))

    print(f"Data shape: {data.shape}, nnz: {data.nnz} ({100 * data.nnz / (n_scans * n_mz_bins):.3f}%)")
    print(f"m/z range: {mz_values[0]:.1f} - {mz_values[-1]:.1f}")
    print(f"Drift time range: {dt_values[0]:.1f} - {dt_values[-1]:.1f}")

    # Create widget
    dlg = QDialog()
    dlg.setWindowTitle("Tiled Sparse Image Viewer")
    dlg.resize(1200, 800)

    layout = QVBoxLayout()
    widget = TiledImageWidget(
        parent=dlg,
        facecolor="black",
        x_label="m/z",
        y_label="Drift time (ms)",
    )
    layout.addWidget(widget.native)
    dlg.setLayout(layout)

    widget.set_data(data, mz_values, dt_values, colormap="viridis")

    dlg.show()
    sys.exit(app.exec_())

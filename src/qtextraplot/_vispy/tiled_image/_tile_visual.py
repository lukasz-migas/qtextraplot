"""VisPy visuals for individual tiles and the tiled image composite."""

from __future__ import annotations

import numpy as np
from vispy.color import get_colormap
from vispy.scene import Node
from vispy.scene.visuals import Image as ImageNode
from vispy.visuals.transforms import STTransform

from qtextraplot._vispy.tiled_image._pyramid import SparsePyramid
from qtextraplot._vispy.tiled_image._tile_manager import TileManager
from qtextraplot._vispy.tiled_image._types import TileData, TileKey


def _apply_colormap(
    data: np.ndarray,
    colormap_name: str,
    clim: tuple[float, float],
) -> np.ndarray:
    """Apply a vispy colormap to 2D data, returning RGBA uint8 array.

    Parameters
    ----------
    data : np.ndarray
        2D float32 array.
    colormap_name : str
        Name of a vispy colormap (e.g. 'viridis', 'inferno').
    clim : tuple[float, float]
        Contrast limits (min, max). Values are clipped and normalized to [0, 1].

    Returns
    -------
    np.ndarray
        RGBA uint8 array of shape (h, w, 4).
    """
    cmin, cmax = clim
    if cmax <= cmin:
        cmax = cmin + 1.0

    normalized = np.clip((data - cmin) / (cmax - cmin), 0.0, 1.0)

    cmap = get_colormap(colormap_name)
    rgba_float = cmap.map(normalized.ravel())  # (n, 4)
    rgba = (rgba_float * 255).astype(np.uint8).reshape(data.shape[0], data.shape[1], 4)

    # Make zero/background pixels fully transparent
    mask = data <= 0
    rgba[mask, 3] = 0

    return rgba


class TileVisual:
    """Wrapper around a VisPy Image node for a single tile.

    Positions the tile in world space using an STTransform based on its
    world-space rectangle. Handles non-uniform pixel widths automatically
    since the world_rect already accounts for them.
    """

    def __init__(
        self,
        tile_data: TileData,
        colormap: str,
        clim: tuple[float, float],
        parent_node: Node,
    ) -> None:
        self.key = tile_data.key
        self._tile_data = tile_data

        rgba = _apply_colormap(tile_data.data, colormap, clim)

        self._image_node = ImageNode(
            data=rgba,
            parent=parent_node,
            interpolation="nearest",
            method="auto",
        )

        # Position tile in world space
        data_h, data_w = tile_data.data.shape
        world_w = tile_data.world_x1 - tile_data.world_x0
        world_h = tile_data.world_y1 - tile_data.world_y0

        # STTransform: scale from pixel-space [0..data_w, 0..data_h] to world-space rect
        sx = world_w / max(1, data_w)
        sy = world_h / max(1, data_h)
        self._image_node.transform = STTransform(
            scale=(sx, sy),
            translate=(tile_data.world_x0, tile_data.world_y0),
        )

    def update_colormap(self, colormap: str, clim: tuple[float, float]) -> None:
        """Re-render the tile with new colormap/contrast."""
        rgba = _apply_colormap(self._tile_data.data, colormap, clim)
        self._image_node.set_data(rgba)

    def remove(self) -> None:
        """Remove this tile from the scene graph."""
        self._image_node.parent = None


class TiledImageVisual(Node):
    """VisPy scene node that manages all visible tile visuals.

    Acts as the parent node for all tile Image visuals. When the camera
    changes, call `update_tiles()` to refresh which tiles are visible.
    """

    def __init__(
        self,
        pyramid: SparsePyramid,
        colormap: str = "viridis",
        clim: tuple[float, float] | None = None,
        parent: Node | None = None,
    ) -> None:
        super().__init__(parent=parent)
        self._pyramid = pyramid
        self._tile_manager = TileManager(pyramid)
        self._active_tiles: dict[TileKey, TileVisual] = {}
        self._colormap = colormap
        self._clim = clim if clim is not None else pyramid.data_range

    @property
    def colormap(self) -> str:
        return self._colormap

    @colormap.setter
    def colormap(self, value: str) -> None:
        if value == self._colormap:
            return
        self._colormap = value
        for tile_vis in self._active_tiles.values():
            tile_vis.update_colormap(self._colormap, self._clim)

    @property
    def clim(self) -> tuple[float, float]:
        return self._clim

    @clim.setter
    def clim(self, value: tuple[float, float]) -> None:
        if value == self._clim:
            return
        self._clim = value
        for tile_vis in self._active_tiles.values():
            tile_vis.update_colormap(self._colormap, self._clim)

    def update_tiles(
        self,
        world_x0: float,
        world_x1: float,
        world_y0: float,
        world_y1: float,
        screen_width: int,
        screen_height: int,
    ) -> None:
        """Update visible tiles based on current camera view.

        Parameters
        ----------
        world_x0, world_x1, world_y0, world_y1 : float
            Visible region in world coordinates.
        screen_width, screen_height : int
            Canvas size in pixels.
        """
        to_add, to_remove = self._tile_manager.update_visible(
            world_x0, world_x1, world_y0, world_y1, screen_width, screen_height,
        )

        # Remove tiles that are no longer visible
        for key in to_remove:
            tile_vis = self._active_tiles.pop(key, None)
            if tile_vis is not None:
                tile_vis.remove()

        # Add new visible tiles
        for key in to_add:
            if key in self._active_tiles:
                continue
            tile_data = self._tile_manager.get_tile(key)
            if tile_data is not None:
                self._active_tiles[key] = TileVisual(tile_data, self._colormap, self._clim, parent_node=self)

    def clear(self) -> None:
        """Remove all tiles from the scene."""
        for tile_vis in self._active_tiles.values():
            tile_vis.remove()
        self._active_tiles.clear()
        self._tile_manager.clear_cache()

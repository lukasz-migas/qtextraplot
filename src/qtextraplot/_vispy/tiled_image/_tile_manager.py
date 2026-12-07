"""Tile visibility management and LRU caching."""

from __future__ import annotations

import math
from collections import OrderedDict

from qtextraplot._vispy.tiled_image._pyramid import SparsePyramid
from qtextraplot._vispy.tiled_image._types import TileData, TileKey


class TileManager:
    """Determines which tiles are visible and manages an LRU cache.

    Parameters
    ----------
    pyramid : SparsePyramid
        The multi-resolution pyramid to fetch tiles from.
    cache_size : int
        Maximum number of tiles to keep in the LRU cache.
    """

    def __init__(self, pyramid: SparsePyramid, cache_size: int = 512) -> None:
        self._pyramid = pyramid
        self._cache: OrderedDict[TileKey, TileData | None] = OrderedDict()
        self._cache_size = cache_size
        self._current_tiles: set[TileKey] = set()
        self._current_level: int = -1

    @property
    def current_level(self) -> int:
        """Currently displayed pyramid level."""
        return self._current_level

    def update_visible(
        self,
        world_x0: float,
        world_x1: float,
        world_y0: float,
        world_y1: float,
        screen_width: int,
        screen_height: int,
    ) -> tuple[list[TileKey], list[TileKey]]:
        """Compute which tiles should be visible.

        Parameters
        ----------
        world_x0, world_x1 : float
            Visible x-range in world coordinates.
        world_y0, world_y1 : float
            Visible y-range in world coordinates.
        screen_width, screen_height : int
            Canvas size in pixels.

        Returns
        -------
        to_add : list[TileKey]
            Tiles that need to be added to the scene.
        to_remove : list[TileKey]
            Tiles that should be removed from the scene.
        """
        if screen_width <= 0 or screen_height <= 0:
            return [], list(self._current_tiles)

        # Ensure correct ordering
        if world_x0 > world_x1:
            world_x0, world_x1 = world_x1, world_x0
        if world_y0 > world_y1:
            world_y0, world_y1 = world_y1, world_y0

        # Determine optimal pyramid level
        world_width = world_x1 - world_x0
        world_per_pixel = world_width / max(1, screen_width)
        level = self._pyramid.optimal_level(world_per_pixel)
        self._current_level = level

        # Get coordinate maps for this level
        x_map = self._pyramid._x_maps[level]
        y_map = self._pyramid._y_maps[level]

        # Map world rect to pixel range at this level
        col_start = max(0, int(math.floor(x_map.world_to_pixel(world_x0))))
        col_end = min(x_map.size, int(math.ceil(x_map.world_to_pixel(world_x1))) + 1)
        row_start = max(0, int(math.floor(y_map.world_to_pixel(world_y0))))
        row_end = min(y_map.size, int(math.ceil(y_map.world_to_pixel(world_y1))) + 1)

        # Enumerate tiles that overlap the visible region
        ts = self._pyramid.tile_size
        grid_rows, grid_cols = self._pyramid.tile_grid_shape(level)

        tile_row_start = max(0, col_start // ts - 1)  # -1 for prefetch margin
        tile_row_end = min(grid_rows, (row_end + ts - 1) // ts + 1)
        tile_col_start = max(0, row_start // ts - 1)
        tile_col_end = min(grid_cols, (col_end + ts - 1) // ts + 1)

        # Fix: rows are y, cols are x
        tile_r_start = max(0, row_start // ts)
        tile_r_end = min(grid_rows, (row_end + ts - 1) // ts)
        tile_c_start = max(0, col_start // ts)
        tile_c_end = min(grid_cols, (col_end + ts - 1) // ts)

        needed: set[TileKey] = set()
        for tr in range(tile_r_start, tile_r_end):
            for tc in range(tile_c_start, tile_c_end):
                needed.add(TileKey(level, tr, tc))

        # Diff against current set
        to_add = list(needed - self._current_tiles)
        to_remove = list(self._current_tiles - needed)
        self._current_tiles = needed

        return to_add, to_remove

    def get_tile(self, key: TileKey) -> TileData | None:
        """Get tile data from cache or compute from pyramid.

        Returns None for empty tiles (all zeros).
        """
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]

        tile = self._pyramid.get_tile(key)
        self._cache[key] = tile

        # Evict oldest entries if cache is full
        while len(self._cache) > self._cache_size:
            self._cache.popitem(last=False)

        return tile

    def clear_cache(self) -> None:
        """Clear the tile cache and current tile set."""
        self._cache.clear()
        self._current_tiles.clear()
        self._current_level = -1

"""Sparse image pyramid for multi-resolution rendering."""

from __future__ import annotations

import math

import numpy as np
from scipy import sparse

from qtextraplot._vispy.tiled_image._coordinate_map import NonUniformCoordinateMap
from qtextraplot._vispy.tiled_image._types import PyramidLevel, TileData, TileKey


def _downsample_sparse_max(
    matrix: sparse.spmatrix, axis_0_factor: int = 2, axis_1_factor: int = 2,
) -> sparse.csc_matrix:
    """Downsample a sparse matrix by taking the max of each block.

    Parameters
    ----------
    matrix : sparse.spmatrix
        Input sparse matrix.
    axis_0_factor : int
        Downsample factor along rows.
    axis_1_factor : int
        Downsample factor along columns.

    Returns
    -------
    sparse.csc_matrix
        Downsampled matrix.
    """
    coo = sparse.coo_matrix(matrix)
    if coo.nnz == 0:
        new_rows = math.ceil(matrix.shape[0] / axis_0_factor)
        new_cols = math.ceil(matrix.shape[1] / axis_1_factor)
        return sparse.csc_matrix((new_rows, new_cols), dtype=matrix.dtype)

    new_row = coo.row // axis_0_factor
    new_col = coo.col // axis_1_factor

    new_rows = math.ceil(matrix.shape[0] / axis_0_factor)
    new_cols = math.ceil(matrix.shape[1] / axis_1_factor)

    # Use linear index for grouping
    linear_idx = new_row.astype(np.int64) * new_cols + new_col.astype(np.int64)

    # Sort by linear index to group duplicates
    order = np.argsort(linear_idx)
    linear_sorted = linear_idx[order]
    data_sorted = coo.data[order]

    # Find group boundaries
    unique_mask = np.empty(len(linear_sorted), dtype=bool)
    unique_mask[0] = True
    unique_mask[1:] = linear_sorted[1:] != linear_sorted[:-1]

    # Take cumulative max within groups using reduceat
    group_starts = np.flatnonzero(unique_mask)
    max_vals = np.maximum.reduceat(data_sorted, group_starts)

    # Reconstruct row/col from unique linear indices
    unique_linear = linear_sorted[group_starts]
    out_row = (unique_linear // new_cols).astype(np.int32)
    out_col = (unique_linear % new_cols).astype(np.int32)

    result = sparse.coo_matrix((max_vals, (out_row, out_col)), shape=(new_rows, new_cols))
    return result.tocsc()


class SparsePyramid:
    """Multi-resolution pyramid built from a sparse 2D matrix.

    Builds downsampled versions of the data at each level, keeping data sparse
    until tiles are requested. Supports non-uniform coordinate axes.

    Parameters
    ----------
    data : sparse.spmatrix
        Sparse matrix of shape (n_rows, n_cols). Can be CSR or CSC.
        Rows typically represent scans/frames, columns represent m/z bins.
    x_values : np.ndarray
        World coordinate for each column (e.g. m/z values). Shape: (n_cols,).
        Must be monotonically increasing. Pixel widths may be non-uniform.
    y_values : np.ndarray or None
        World coordinate for each row (e.g. drift time or scan index).
        Shape: (n_rows,). If None, defaults to arange(n_rows).
    tile_size : int
        Size of each tile in pixels (tiles are tile_size x tile_size).
    max_levels : int or None
        Maximum number of pyramid levels. If None, computed automatically
        so the coarsest level fits within ~2 tiles.
    """

    def __init__(
        self,
        data: sparse.spmatrix,
        x_values: np.ndarray,
        y_values: np.ndarray | None = None,
        tile_size: int = 256,
        max_levels: int | None = None,
    ) -> None:
        self.tile_size = tile_size

        # Convert to CSC for efficient column slicing
        self._base_matrix = sparse.csc_matrix(data)
        n_rows, n_cols = self._base_matrix.shape

        # Build coordinate maps
        self.x_map = NonUniformCoordinateMap(np.asarray(x_values, dtype=np.float64))
        if y_values is None:
            y_values = np.arange(n_rows, dtype=np.float64)
        self.y_map = NonUniformCoordinateMap(np.asarray(y_values, dtype=np.float64))

        if self.x_map.size != n_cols:
            raise ValueError(f"x_values length ({self.x_map.size}) != data columns ({n_cols})")
        if self.y_map.size != n_rows:
            raise ValueError(f"y_values length ({self.y_map.size}) != data rows ({n_rows})")

        # Compute data range for contrast limits
        if self._base_matrix.nnz > 0:
            self._data_min = float(self._base_matrix.data.min())
            self._data_max = float(self._base_matrix.data.max())
        else:
            self._data_min = 0.0
            self._data_max = 1.0

        # Build pyramid levels
        if max_levels is None:
            min_dim = min(n_rows, n_cols)
            max_levels = max(1, int(math.log2(max(1, min_dim / tile_size))) + 1)
        max_levels = max(1, max_levels)

        self.levels: list[PyramidLevel] = []
        self._x_maps: list[NonUniformCoordinateMap] = []
        self._y_maps: list[NonUniformCoordinateMap] = []
        self._build_levels(max_levels)

    @property
    def data_range(self) -> tuple[float, float]:
        """Min and max non-zero data values."""
        return self._data_min, self._data_max

    @property
    def n_levels(self) -> int:
        """Number of pyramid levels."""
        return len(self.levels)

    def _build_levels(self, max_levels: int) -> None:
        """Build all pyramid levels by successive downsampling."""
        current = self._base_matrix
        factor = 1

        for level_idx in range(max_levels):
            self.levels.append(
                PyramidLevel(
                    shape=current.shape,
                    matrix=current,
                    downsample_factor=factor,
                ),
            )
            self._x_maps.append(self.x_map.downsample(factor))
            self._y_maps.append(self.y_map.downsample(factor))

            # Stop if already small enough
            if current.shape[0] <= self.tile_size and current.shape[1] <= self.tile_size:
                break

            # Downsample for next level
            current = _downsample_sparse_max(current, 2, 2)
            factor *= 2

    def tile_grid_shape(self, level: int) -> tuple[int, int]:
        """Number of tile rows and columns at a given level."""
        shape = self.levels[level].shape
        return (
            math.ceil(shape[0] / self.tile_size),
            math.ceil(shape[1] / self.tile_size),
        )

    def get_tile(self, key: TileKey) -> TileData | None:
        """Extract a single tile as a dense array.

        Returns None if the tile region is entirely zero (empty).
        """
        if key.level < 0 or key.level >= self.n_levels:
            return None

        level = self.levels[key.level]
        ts = self.tile_size

        r0 = key.row * ts
        r1 = min(r0 + ts, level.shape[0])
        c0 = key.col * ts
        c1 = min(c0 + ts, level.shape[1])

        if r0 >= level.shape[0] or c0 >= level.shape[1]:
            return None

        # Extract sparse sub-matrix
        tile_sparse = level.matrix[r0:r1, c0:c1]
        if tile_sparse.nnz == 0:
            return None

        dense = tile_sparse.toarray().astype(np.float32)

        # Compute world-space rect using coordinate maps at this level
        x_map = self._x_maps[key.level]
        y_map = self._y_maps[key.level]

        wx0, wx1 = x_map.pixel_edges_for_range(c0, c1)
        wy0, wy1 = y_map.pixel_edges_for_range(r0, r1)

        return TileData(
            key=key,
            data=dense,
            world_x0=wx0,
            world_y0=wy0,
            world_x1=wx1,
            world_y1=wy1,
        )

    def optimal_level(self, world_per_screen_pixel: float) -> int:
        """Pick the pyramid level where ~1 data pixel maps to ~1 screen pixel.

        Parameters
        ----------
        world_per_screen_pixel : float
            World-space units per screen pixel at current zoom.

        Returns
        -------
        int
            The best pyramid level index.
        """
        # Average pixel width at level 0
        base_avg_width = (self.x_map.world_extent[1] - self.x_map.world_extent[0]) / max(1, self.x_map.size)

        best_level = 0
        for i in range(self.n_levels):
            level_avg_width = base_avg_width * self.levels[i].downsample_factor
            if level_avg_width >= world_per_screen_pixel:
                best_level = i
                break
            best_level = i

        return best_level

"""Type definitions for tiled image viewer."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import sparse


@dataclass(frozen=True)
class TileKey:
    """Unique identifier for a tile in the pyramid."""

    level: int  # pyramid level (0 = full resolution)
    row: int  # tile row index within that level
    col: int  # tile col index within that level


@dataclass
class TileData:
    """Dense tile data with its world-space position."""

    key: TileKey
    data: np.ndarray  # dense (tile_h, tile_w) float32
    world_x0: float  # left edge in world coordinates
    world_y0: float  # bottom edge in world coordinates
    world_x1: float  # right edge in world coordinates
    world_y1: float  # top edge in world coordinates


@dataclass
class PyramidLevel:
    """One level of the image pyramid."""

    shape: tuple[int, int]  # (n_rows, n_cols)
    matrix: sparse.csc_matrix  # sparse data at this level
    downsample_factor: int  # 2^level relative to level 0

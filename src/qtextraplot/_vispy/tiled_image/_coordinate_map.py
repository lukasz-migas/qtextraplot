"""Non-uniform coordinate mapping between pixel indices and world coordinates."""

from __future__ import annotations

import numpy as np


class NonUniformCoordinateMap:
    """Bidirectional mapping between pixel indices and world coordinates.

    Handles the non-linear m/z axis where pixel widths increase progressively.
    Each pixel i has a center at `values[i]` and edges computed from midpoints
    between adjacent centers.

    Parameters
    ----------
    values : np.ndarray
        World coordinate at each pixel center. Must be monotonically increasing.
        Shape: (n_pixels,)
    """

    def __init__(self, values: np.ndarray) -> None:
        self._values = np.asarray(values, dtype=np.float64)
        n = len(self._values)
        if n < 1:
            raise ValueError("values must have at least one element")

        # Compute pixel edges (n+1 edges for n pixels)
        # Edge between pixel i and i+1 is the midpoint of their centers
        self._edges = np.empty(n + 1, dtype=np.float64)
        if n == 1:
            # Single pixel: assume width of 1.0
            self._edges[0] = self._values[0] - 0.5
            self._edges[1] = self._values[0] + 0.5
        else:
            midpoints = 0.5 * (self._values[:-1] + self._values[1:])
            # First edge: extrapolate left
            self._edges[0] = self._values[0] - (midpoints[0] - self._values[0])
            # Last edge: extrapolate right
            self._edges[-1] = self._values[-1] + (self._values[-1] - midpoints[-1])
            # Interior edges
            self._edges[1:-1] = midpoints

        self._widths = np.diff(self._edges)

    @property
    def size(self) -> int:
        """Number of pixels."""
        return len(self._values)

    @property
    def values(self) -> np.ndarray:
        """Pixel center coordinates."""
        return self._values

    @property
    def edges(self) -> np.ndarray:
        """Pixel edge coordinates (size + 1)."""
        return self._edges

    @property
    def widths(self) -> np.ndarray:
        """Width of each pixel in world coordinates."""
        return self._widths

    @property
    def world_extent(self) -> tuple[float, float]:
        """Total world range (leftmost edge to rightmost edge)."""
        return float(self._edges[0]), float(self._edges[-1])

    def pixel_to_world(self, pixel_index: float | np.ndarray) -> float | np.ndarray:
        """Map fractional pixel index to world coordinate via interpolation."""
        return np.interp(pixel_index, np.arange(self.size), self._values)

    def world_to_pixel(self, world_coord: float | np.ndarray) -> float | np.ndarray:
        """Map world coordinate to fractional pixel index.

        Uses searchsorted on edges, then linearly interpolates within the pixel.
        """
        world_coord = np.asarray(world_coord, dtype=np.float64)
        scalar = world_coord.ndim == 0
        world_coord = np.atleast_1d(world_coord)

        # Find which pixel bin the world coordinate falls in
        bin_idx = np.searchsorted(self._edges, world_coord, side="right") - 1
        bin_idx = np.clip(bin_idx, 0, self.size - 1)

        # Fractional position within the pixel
        left_edge = self._edges[bin_idx]
        width = self._widths[bin_idx]
        frac = np.where(width > 0, (world_coord - left_edge) / width, 0.5)

        result = bin_idx + frac
        return float(result) if scalar else result

    def pixel_edges_for_range(self, start: int, end: int) -> tuple[float, float]:
        """Return world-space left and right edges for pixel range [start, end).

        Parameters
        ----------
        start : int
            First pixel index (inclusive).
        end : int
            Last pixel index (exclusive).

        Returns
        -------
        left, right : float
            World coordinates of the range edges.
        """
        start = max(0, min(start, self.size))
        end = max(0, min(end, self.size))
        return float(self._edges[start]), float(self._edges[end])

    def downsample(self, factor: int) -> NonUniformCoordinateMap:
        """Return a new coordinate map for a downsampled level.

        Groups `factor` adjacent pixels and uses their mean center as the new
        pixel center. This preserves the world-space extent.

        Parameters
        ----------
        factor : int
            Downsample factor (e.g. 2 for 2x downsampling).
        """
        if factor <= 1:
            return self

        n = self.size
        n_new = (n + factor - 1) // factor  # ceil division
        new_values = np.empty(n_new, dtype=np.float64)

        for i in range(n_new):
            start = i * factor
            end = min(start + factor, n)
            new_values[i] = np.mean(self._values[start:end])

        return NonUniformCoordinateMap(new_values)

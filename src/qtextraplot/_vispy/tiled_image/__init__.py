"""Tiled image viewer for large sparse images with non-uniform axes."""

from qtextraplot._vispy.tiled_image._coordinate_map import NonUniformCoordinateMap
from qtextraplot._vispy.tiled_image._pyramid import SparsePyramid
from qtextraplot._vispy.tiled_image._tile_visual import TiledImageVisual
from qtextraplot._vispy.tiled_image._types import PyramidLevel, TileData, TileKey
from qtextraplot._vispy.tiled_image.widget import TiledImageWidget

__all__ = [
    "NonUniformCoordinateMap",
    "PyramidLevel",
    "SparsePyramid",
    "TileData",
    "TileKey",
    "TiledImageVisual",
    "TiledImageWidget",
]

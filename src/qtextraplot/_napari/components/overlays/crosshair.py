"""Cross-hair."""

from enum import Enum

from napari.components.overlays import SceneOverlay
from napari.layers.base._base_constants import Blending
from napari.utils.colormaps.standardize_color import transform_color
from napari.utils.events.custom_types import Array
from pydantic import field_validator


class Shape(str, Enum):
    """Shape of the cross hair."""

    CROSSHAIR = "crosshair"
    BOX = "box"


class CrossHairOverlay(SceneOverlay):
    """Crosshair object."""

    # no depth test - the crosshair lies in the same plane as the image and would otherwise be hidden by it
    blending: Blending = Blending.TRANSLUCENT_NO_DEPTH
    width: int = 1
    color: Array[float, (4,)] = (1.0, 0.0, 0.0, 1.0)
    position: tuple[float, float] = (0, 0)
    window: int = 1
    shape: Shape = Shape.BOX
    auto_hide: bool = True

    @field_validator("color", mode="before")
    @classmethod
    def _coerce_color(cls, v):
        return transform_color(v)[0]

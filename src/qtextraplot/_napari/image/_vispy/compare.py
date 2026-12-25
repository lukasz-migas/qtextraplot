"""Vispy filters that compare two overlapping image layers on the GPU.

The swipe and checkerboard filters discard fragments of the top image so that the bottom image shows through. The
difference filter re-encodes both images so that a subtractive blend gives a signed difference.
"""

from __future__ import annotations

import typing as ty

from vispy.visuals.filters.base_filter import Filter
from vispy.visuals.shaders import Function, Varying

if ty.TYPE_CHECKING:
    from vispy.visuals import Visual

Orientation = ty.Literal["vertical", "horizontal"]

_VERTEX_CODE = """
void pass_position() {
    $v_position = gl_Position;
}
"""


class _PositionFilter(Filter):
    """Filter whose fragment shader receives the fragment position in clip space as `$v_position`."""

    FRAG_CODE = ""

    def __init__(self) -> None:
        super().__init__(
            vcode=Function(_VERTEX_CODE),
            vhook="post",
            vpos=1,
            fcode=Function(self.FRAG_CODE),
            fhook="pre",
            fpos=1,
        )
        position = Varying("v_position", "vec4")
        self.vshader["v_position"] = position
        self.fshader["v_position"] = position


class SwipeFilter(_PositionFilter):
    """Show the image only on one side of a line across the view.

    Parameters
    ----------
    position
        Position of the line as a fraction of the view, from the left (vertical line) or from the top (horizontal
        line).
    orientation
        "vertical" keeps the part left of the line, "horizontal" keeps the part above it.
    """

    FRAG_CODE = """
    void swipe() {
        vec2 ndc = $v_position.xy / $v_position.w;
        if (dot(ndc, $direction) > 2.0 * $position - 1.0) {
            discard;
        }
    }
    """

    def __init__(self, position: float = 0.5, orientation: Orientation = "vertical") -> None:
        super().__init__()
        self.position = position
        self.orientation = orientation

    @property
    def position(self) -> float:
        """Position of the line as a fraction of the view."""
        return self._position

    @position.setter
    def position(self, value: float) -> None:
        self._position = min(max(float(value), 0.0), 1.0)
        self.fshader["position"] = self._position

    @property
    def orientation(self) -> Orientation:
        """Orientation of the line."""
        return self._orientation

    @orientation.setter
    def orientation(self, value: Orientation) -> None:
        if value not in ("vertical", "horizontal"):
            raise ValueError(f"Invalid orientation '{value}', expected 'vertical' or 'horizontal'.")  # noqa: TRY003
        self._orientation = value
        # clip-space y points up, so the distance from the top of the view is -y
        self.fshader["direction"] = (1.0, 0.0) if value == "vertical" else (0.0, -1.0)


class CheckerboardFilter(_PositionFilter):
    """Show the image only on alternate squares of a checkerboard fixed to the scene.

    Parameters
    ----------
    tile_size
        Side of one square in scene (world) units, so the squares stay on the same part of the image while panning
        and zooming.
    invert
        Show the image on the other set of squares.
    """

    FRAG_CODE = """
    void checkerboard() {
        vec4 scene = $itransform($v_position);
        vec2 cell = floor(scene.xy / scene.w / $tile_size);
        if (abs(mod(cell.x + cell.y, 2.0) - $keep) > 0.5) {
            discard;
        }
    }
    """

    def __init__(self, tile_size: float = 100.0, invert: bool = False) -> None:
        super().__init__()
        self.tile_size = tile_size
        self.invert = invert

    def _attach(self, visual: Visual) -> None:
        super()._attach(visual)
        self.fshader["itransform"] = visual.get_transform("render", "scene")

    @property
    def tile_size(self) -> float:
        """Side of one square in scene units."""
        return self._tile_size

    @tile_size.setter
    def tile_size(self, value: float) -> None:
        if value <= 0:
            raise ValueError("Tile size must be positive.")  # noqa: TRY003
        self._tile_size = float(value)
        self.fshader["tile_size"] = self._tile_size

    @property
    def invert(self) -> bool:
        """Whether the image is shown on the other set of squares."""
        return self._invert

    @invert.setter
    def invert(self, value: bool) -> None:
        self._invert = bool(value)
        self.fshader["keep"] = 1.0 if self._invert else 0.0


class DifferenceEncodeFilter(Filter):
    """Re-encode a displayed intensity v as the color (1 - v, v, 1 - v) for the difference view.

    When image B is drawn with a reverse-subtract blend over image A, both encoded this way, the red and blue
    channels hold max(B - A, 0) and the green channel max(A - B, 0). Matching pixels turn black, pixels where B is
    brighter turn magenta, and pixels where A is brighter turn green.

    The intensity is the brightest color channel, which equals the contrast-limited value for gray and single-hue
    colormaps.
    """

    FRAG_CODE = """
    void encode_difference() {
        float value = max(max(gl_FragColor.r, gl_FragColor.g), gl_FragColor.b);
        gl_FragColor = vec4(1.0 - value, value, 1.0 - value, 1.0);
    }
    """

    def __init__(self) -> None:
        # run after the colormap and the other post filters, such as opacity
        super().__init__(fcode=Function(self.FRAG_CODE), fhook="post", fpos=100)


# blending of the top image in the swipe and checkerboard views: draw it as is, ignoring opacity and blending mode
OPAQUE_GL_STATE: dict[str, ty.Any] = {
    "depth_test": False,
    "cull_face": False,
    "blend": True,
    "blend_func": ("one", "zero", "one", "zero"),
    "blend_equation": "func_add",
}
# blending of the image drawn second in the difference view: subtract it from what is drawn before and keep the alpha
SUBTRACT_GL_STATE: dict[str, ty.Any] = {
    "depth_test": False,
    "cull_face": False,
    "blend": True,
    "blend_func": ("one", "one", "zero", "one"),
    "blend_equation": "func_reverse_subtract",
}

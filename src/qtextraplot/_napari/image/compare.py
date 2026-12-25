"""Swipe, checkerboard and difference views of two image layers in one napari viewer."""

from __future__ import annotations

import typing as ty
from contextlib import suppress

from napari._vispy.layers.tiled_image import TiledImageNode
from napari.layers import Image

from qtextraplot._napari.image._vispy.compare import (
    OPAQUE_GL_STATE,
    SUBTRACT_GL_STATE,
    CheckerboardFilter,
    DifferenceEncodeFilter,
    Orientation,
    SwipeFilter,
)

if ty.TYPE_CHECKING:
    from napari._vispy.layers.base import VispyBaseLayer
    from vispy.visuals.filters.base_filter import Filter

    from qtextraplot._napari.image.wrapper import NapariImageView

CompareMode = ty.Literal["none", "swipe", "checkerboard", "difference"]
COMPARE_MODES: tuple[CompareMode, ...] = ("none", "swipe", "checkerboard", "difference")


class LayerComparison:
    """Compare two image layers of one viewer on the GPU, with a swipe, checkerboard or difference view.

    In the swipe and checkerboard views the `top` layer, which must be above the `bottom` layer, is drawn opaque on
    one side of the line or on alternate squares, and the bottom layer shows elsewhere.

    In the difference view, matching pixels are black, pixels where the bottom layer is brighter are magenta and
    pixels where the top layer is brighter are green. The bottom layer is drawn right after the top layer and
    subtracted from it, so the view is black where only the bottom layer has data and shows the top layer in the
    same colors where only the top layer has data. Use the layer that covers the whole region, such as the fixed
    image of a registration, as the bottom layer.

    Only the vispy nodes are changed. Layer properties such as opacity, blending, colormap and order keep their
    values and take effect again when the mode returns to "none". Other visible image layers drawn between the two
    layers also take part in the difference, so hide them for a clean difference view.

    The comparison only applies to the 2D view. In the 3D view both layers are drawn as usual.

    Parameters
    ----------
    view
        Viewer that shows both layers.
    bottom, top
        Layers to compare; they can also be set later with `set_layers`.
    """

    def __init__(self, view: NapariImageView, bottom: Image | None = None, top: Image | None = None) -> None:
        self._view = view
        self._bottom: Image | None = None
        self._top: Image | None = None
        self._mode: CompareMode = "none"
        self._position = 0.5
        self._orientation: Orientation = "vertical"
        self._tile_size = 100.0
        self._invert = False
        # filters attached to each vispy node and vispy layers whose blending is overridden, with their layer
        self._attached: list[tuple[Image, ty.Any, Filter]] = []
        self._patched: list[tuple[Image, VispyBaseLayer]] = []
        view.viewer.layers.events.removed.connect(self._on_layer_removed)
        if bottom is not None and top is not None:
            self.set_layers(bottom, top)

    @property
    def mode(self) -> CompareMode:
        """Current comparison mode."""
        return self._mode

    @mode.setter
    def mode(self, value: CompareMode) -> None:
        if value not in COMPARE_MODES:
            raise ValueError(f"Invalid comparison mode '{value}', expected one of {COMPARE_MODES}.")  # noqa: TRY003
        self._mode = value
        self._apply()

    @property
    def layers(self) -> tuple[Image | None, Image | None]:
        """Bottom and top layer."""
        return self._bottom, self._top

    @property
    def position(self) -> float:
        """Position of the swipe line as a fraction of the view, from the left or the top."""
        return self._position

    @position.setter
    def position(self, value: float) -> None:
        self._position = min(max(float(value), 0.0), 1.0)
        self._update_filters(SwipeFilter, position=self._position)

    @property
    def orientation(self) -> Orientation:
        """Orientation of the swipe line."""
        return self._orientation

    @orientation.setter
    def orientation(self, value: Orientation) -> None:
        if value not in ("vertical", "horizontal"):
            raise ValueError(f"Invalid orientation '{value}', expected 'vertical' or 'horizontal'.")  # noqa: TRY003
        self._orientation = value
        self._update_filters(SwipeFilter, orientation=value)

    @property
    def tile_size(self) -> float:
        """Side of one checkerboard square in world units."""
        return self._tile_size

    @tile_size.setter
    def tile_size(self, value: float) -> None:
        if value <= 0:
            raise ValueError("Tile size must be positive.")  # noqa: TRY003
        self._tile_size = float(value)
        self._update_filters(CheckerboardFilter, tile_size=self._tile_size)

    @property
    def invert(self) -> bool:
        """Show the top layer on the other set of checkerboard squares."""
        return self._invert

    @invert.setter
    def invert(self, value: bool) -> None:
        self._invert = bool(value)
        self._update_filters(CheckerboardFilter, invert=self._invert)

    def set_layers(self, bottom: Image | None, top: Image | None) -> None:
        """Compare `top` drawn over `bottom`; the current mode is applied to the new layers."""
        for layer in (bottom, top):
            if layer is not None and not isinstance(layer, Image):
                raise TypeError(f"Only image layers can be compared, got {type(layer).__name__}.")  # noqa: TRY003
        self._remove()
        self._bottom, self._top = bottom, top
        self._apply()

    def close(self) -> None:
        """Restore both layers and stop following the viewer."""
        self._remove()
        self._bottom = self._top = None
        with suppress(TypeError, ValueError):
            self._view.viewer.layers.events.removed.disconnect(self._on_layer_removed)

    def _vispy_layer(self, layer: Image | None) -> VispyBaseLayer | None:
        if layer is None:
            return None
        return self._view.widget.canvas.layer_to_visual.get(layer)

    @staticmethod
    def _nodes(vispy_layer: VispyBaseLayer) -> list[ty.Any]:
        """Return every 2D node of the layer, since napari swaps between them when the data shape changes."""
        layer_node = getattr(vispy_layer, "_layer_node", None)
        nodes = [getattr(layer_node, name, None) for name in ("_image_node", "_tiledimage_node")]
        nodes = [node for node in nodes if node is not None]
        return nodes or [vispy_layer.node]

    def _attach(self, layer: Image, make_filter: ty.Callable[[], Filter]) -> None:
        vispy_layer = self._vispy_layer(layer)
        for node in self._nodes(vispy_layer):  # type: ignore[arg-type]
            filt = make_filter()
            node.attach(filt)
            self._attached.append((layer, node, filt))

    def _override_blending(self, layer: Image, gl_state: dict[str, ty.Any]) -> None:
        """Replace the blending napari sets, which it re-applies on reorder, visibility and display changes."""
        vispy_layer = self._vispy_layer(layer)
        nodes = self._nodes(vispy_layer)  # type: ignore[arg-type]

        def _on_blending_change(_event: ty.Any = None) -> None:
            if vispy_layer.node not in nodes:
                # the 3D node has no comparison filter, so it keeps the blending of napari
                type(vispy_layer)._on_blending_change(vispy_layer)
                return
            vispy_layer.node.set_gl_state(**gl_state)
            self._sync_order()
            vispy_layer.node.update()

        vispy_layer._on_blending_change = _on_blending_change  # type: ignore[method-assign,union-attr]
        self._patched.append((layer, vispy_layer))  # type: ignore[arg-type]
        _on_blending_change()

    def _apply(self) -> None:
        self._remove()
        bottom, top = self._bottom, self._top
        if self._mode == "none" or bottom is None or top is None:
            return
        if self._vispy_layer(bottom) is None or self._vispy_layer(top) is None:
            return
        if self._mode == "swipe":
            self._attach(top, lambda: SwipeFilter(self._position, self._orientation))
            self._override_blending(top, OPAQUE_GL_STATE)
        elif self._mode == "checkerboard":
            self._attach(top, lambda: CheckerboardFilter(self._tile_size, self._invert))
            self._override_blending(top, OPAQUE_GL_STATE)
        elif self._mode == "difference":
            self._attach(bottom, DifferenceEncodeFilter)
            self._attach(top, DifferenceEncodeFilter)
            # the top layer replaces whatever is drawn below it, so other layers do not add to the difference
            self._override_blending(top, OPAQUE_GL_STATE)
            self._override_blending(bottom, SUBTRACT_GL_STATE)
            for node in self._nodes(self._vispy_layer(bottom)):  # type: ignore[arg-type]
                if isinstance(node, TiledImageNode):
                    # vispy draws each tile twice, from this node and as its child, which would subtract it twice
                    node.draw = lambda: None
        self._redraw()

    def _sync_order(self) -> None:
        """In the difference view, draw the bottom layer right after the top layer.

        napari resets the draw order when layers are reordered or their display changes, and calls the blending
        callback right after, so this runs from there.
        """
        if self._mode != "difference":
            return
        bottom, top = self._vispy_layer(self._bottom), self._vispy_layer(self._top)
        if bottom is not None and top is not None:
            self._set_order(bottom.node, top.node.order + 0.5)

    def _set_order(self, node: ty.Any, order: float) -> None:
        if node.order == order:
            return
        node.order = order
        # vispy caches the draw order until the scene graph changes, which a new order alone does not do
        draw_order = getattr(getattr(self._view.widget.canvas, "_scene_canvas", None), "_draw_order", None)
        if draw_order is not None:
            draw_order.clear()

    def _remove(self) -> None:
        """Detach every filter and give napari back control of blending."""
        for _layer, node, filt in self._attached:
            with suppress(ValueError, KeyError, AttributeError):
                node.detach(filt)
        self._attached.clear()
        layers = self._view.viewer.layers
        for layer, vispy_layer in self._patched:
            vispy_layer.__dict__.pop("_on_blending_change", None)
            for node in self._nodes(vispy_layer):
                node.__dict__.pop("draw", None)
            if layer in layers:
                # napari draws layers in list order
                self._set_order(vispy_layer.node, layers.index(layer))
            vispy_layer._on_blending_change()
        self._patched.clear()
        self._redraw()

    def _update_filters(self, kind: type[Filter], **values: ty.Any) -> None:
        for _layer, _node, filt in self._attached:
            if isinstance(filt, kind):
                for name, value in values.items():
                    setattr(filt, name, value)
        self._redraw()

    def _redraw(self) -> None:
        for _layer, node, _filt in self._attached:
            node.update()
        for layer in (self._bottom, self._top):
            vispy_layer = self._vispy_layer(layer)
            if vispy_layer is not None:
                vispy_layer.node.update()

    def _on_layer_removed(self, event: ty.Any) -> None:
        removed = event.value
        if removed is not self._bottom and removed is not self._top:
            return
        # napari closes the visual of the removed layer, so only the other layer is restored
        self._attached = [item for item in self._attached if item[0] is not removed]
        self._patched = [item for item in self._patched if item[0] is not removed]
        self._remove()
        if removed is self._bottom:
            self._bottom = None
        else:
            self._top = None

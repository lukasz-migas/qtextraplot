"""Add napari based viewer."""

from __future__ import annotations

import typing as ty

import numpy as np
from koyo.image import clip_hotspots
from koyo.secret import get_short_hash
from napari.layers import Image, Labels, Points, Shapes
from napari.utils import DirectLabelColormap
from qtpy.QtCore import QMutex, QMutexLocker, Slot  # type: ignore[attr-defined]
from qtpy.QtWidgets import QWidget

from qtextraplot._napari._wrapper import ViewerBase
from qtextraplot._napari.components.overlays.color_bar import ColorBarItem
from qtextraplot._napari.components.overlays.legend import (
    ColorLike as LegendColorLike,
)
from qtextraplot._napari.components.overlays.legend import (
    LegendInput,
    LegendOverlay,
)
from qtextraplot._napari.components.overlays.object_outlines import (
    ColorLike,
    LabelLike,
    LabelPosition,
    ObjectOutlinesOverlay,
    OutlineInput,
    WidthLike,
)
from qtextraplot._napari.image.components.viewer_model import Viewer
from qtextraplot._napari.image.qt_viewer import QtViewer
from qtextraplot._napari.image.utilities import get_hotspot_limits

MUTEX = QMutex()
IMAGE_NAME, PAINT_NAME, MASK_NAME, LABELS_NAME, SHAPES_NAME = (
    "Image",
    "Paint",
    "Mask",
    "Extract mask",
    "Shape mask",
)


class NapariImageView(ViewerBase):
    """Napari-based image viewer."""

    PLOT_TYPE = "image"

    def __init__(self, parent: QWidget | None = None, **kwargs: ty.Any):
        self.parent = parent
        self.main_parent = kwargs.pop("main_parent", None)
        self.PLOT_ID = get_short_hash()

        # create an instance of viewer
        self.viewer: Viewer = Viewer(**kwargs)
        # create an instance of qt widget
        self.widget: QtViewer = QtViewer(
            viewer=self.viewer,
            parent=parent,
            disable_controls=kwargs.pop("disable_controls", False),
            add_dims=kwargs.pop("add_dims", True),
            add_toolbars=kwargs.pop("add_toolbars", True),
            allow_extraction=kwargs.pop("allow_extraction", True),
            disable_new_layers=kwargs.pop("disable_new_layers", False),
            **kwargs,
        )
        self.toolbar = self.widget.viewerToolbar

        # add few layers
        self.image_layer = None
        self.paint_layer = None
        self.extract_layer = None
        self.shape_layer = None
        self.mask_layer = None

        # connect events
        # self.viewer.events.clear_canvas.connect(self._clear)
        self.viewer.layers.events.removed.connect(self._on_remove_layer)

    def _on_remove_layer(self, _evt=None):
        """Indicate if layer has been deleted."""
        self._clear_tracked_layer_on_remove(
            _evt.value,
            "image_layer",
            "paint_layer",
            "extract_layer",
            "shape_layer",
            "mask_layer",
        )

    def has_plot(self):
        """Flag to indicate whether there is anything plotted."""
        return self.image_layer is not None

    def _clear(self, _evt=None):
        """Clear canvas."""
        self._clear_tracked_layers("image_layer", "paint_layer", "extract_layer", "shape_layer", "mask_layer")
        self.clear_object_outlines()

    @Slot(np.ndarray)  # type: ignore[misc]
    def plot(
        self,
        array: np.ndarray,
        name: str = IMAGE_NAME,
        colormap: str | None = None,
        interpolation: str = "nearest",
        clip: bool = True,
        **kwargs: ty.Any,
    ) -> Image:
        """Update data.

        If `clip` is set, hotspots are hidden by lowering the upper contrast limit and the layer keeps the original
        values. RGB images have no contrast limits, so their values are clipped instead.
        """
        is_rgb = kwargs.get("rgb", array.ndim == 3 and array.shape[2] in (3, 4))
        limits = data_range = None
        if clip and is_rgb:
            array = clip_hotspots(array)
        elif clip:
            limits, data_range = get_hotspot_limits(array)

        if self.image_layer is None:
            kwargs["rgb"] = is_rgb
            if kwargs.get("contrast_limits") is not None:
                data_range = None  # limits specified by the user take priority
            else:
                kwargs["contrast_limits"] = limits

            self.image_layer: Image = self.viewer.add_image(  # type: ignore[no-untyped-call]
                array,
                name=name,
                colormap=colormap,
                **kwargs,
            )
            self.image_layer.interpolation2d = interpolation  # type: ignore[attr-defined]
            self.image_layer._keep_auto_contrast = True  # type: ignore[attr-defined]
            if data_range is not None:
                # allow the hotspots to be brought back with the contrast slider
                self.image_layer.contrast_limits_range = data_range
        else:
            if self.image_layer.rgb and array.ndim == 2:
                self.remove_layer(self.image_layer)
                return self.plot(array, name=name, colormap=colormap, interpolation=interpolation, clip=clip, **kwargs)
            if not self.image_layer.rgb and array.ndim == 3 and array.shape[2] in (3, 4):
                self.remove_layer(self.image_layer)
                return self.plot(
                    array,
                    name=name,
                    colormap=colormap,
                    interpolation=interpolation,
                    clip=False,
                    rgb=True,
                    **kwargs,
                )

            # update image data
            self.image_layer.data = array
            if colormap is not None:
                self.image_layer.colormap = colormap
            # update contrast limits
            self.update_image_contrast_limits(self.image_layer, data_range)
            if limits is not None:
                self.image_layer.contrast_limits = limits
        return self.image_layer

    def plot_rgb(self, array: np.ndarray, name: str = IMAGE_NAME, **kwargs: ty.Any) -> Image:
        """Full replot of the data."""
        # array = np.nan_to_num(array)
        if self.image_layer is not None and array.ndim != self.image_layer.data.ndim:
            self.remove_layer(self.image_layer)
        return self.plot(array, name=name, **kwargs)

    def add_image(
        self,
        array: np.ndarray,
        name: str = IMAGE_NAME,
        colormap: str | None = None,
        blending: str = "additive",
        contrast_limits: tuple[float, float] | None = None,
        interpolation: str = "nearest",
        keep_auto_contrast: bool = False,
        reuse: bool = True,
        **kwargs: ty.Any,
    ) -> Image:
        """Add image layer."""
        layer: Image | None = self.try_reuse(name, Image, reuse=reuse)
        if layer:
            layer.data = array
            if contrast_limits is not None:
                layer.contrast_limits_range = contrast_limits
                layer.contrast_limits = contrast_limits
            else:
                layer.contrast_limits_range = layer._calc_data_range()
                layer._contrast_limits = tuple(layer.contrast_limits_range)
                layer.contrast_limits = layer._contrast_limits
            layer._keep_auto_contrast = keep_auto_contrast
            layer.blending = blending
            if colormap is not None:
                layer.colormap = colormap
            layer.visible = True
            layer.translate = kwargs.pop("translate", (0.0, 0.0))
            layer.metadata = kwargs.pop("metadata", layer.metadata)
            layer.affine = kwargs.pop("affine", layer.affine)
            layer.scale = kwargs.pop("scale", layer.scale)
        else:
            layer = self.viewer.add_image(  # type: ignore[no-untyped-call]
                data=array,
                name=name,
                blending=blending,
                colormap=colormap,
                interpolation2d=interpolation,
                contrast_limits=contrast_limits,
                **kwargs,
            )
            layer._keep_auto_contrast = keep_auto_contrast
        return layer

    def quick_update(self, array: np.ndarray) -> None:
        """Quickly update image data."""
        if self.image_layer is None:
            self.plot(array)
        else:
            array = np.nan_to_num(array)
            with QMutexLocker(MUTEX):
                # update image data
                self.image_layer.data = array
                # update contrast limits
                # self.image_layer._contrast_limits = tuple(self.image_layer.contrast_limits_range)
                # self.image_layer.contrast_limits = self.image_layer._contrast_limits
                self.image_layer.contrast_limits_range = self.image_layer._calc_data_range()

    def set_colorbar_data(self, data: ty.Tuple[ColorBarItem, ...]) -> None:
        """Set colorbar data."""
        self.viewer.color_bar.data = ()  # clear to avoid ValueError # FIXME: this is not desired
        self.viewer.color_bar.data = data

    def set_object_outlines(
        self,
        outlines: OutlineInput,
        *,
        name: str = "Object outlines",
        target_layer: Image | str | None = None,
        color: ColorLike = "red",
        width: WidthLike = 1.0,
        closed: bool = True,
        visible: bool = True,
        label: LabelLike = None,
        label_size: float = 10.0,
        label_position: LabelPosition | str = LabelPosition.TOP_LEFT,
    ) -> ObjectOutlinesOverlay:
        """Set object outlines, with optional per-outline labels, on top of an image layer."""
        if target_layer is None:
            target_layer = self.image_layer
        return self.viewer.set_object_outlines(
            outlines,
            name=name,
            target_layer=target_layer,
            color=color,
            width=width,
            closed=closed,
            visible=visible,
            label=label,
            label_size=label_size,
            label_position=label_position,
        )

    def clear_object_outlines(self, name: str | None = None) -> None:
        """Clear one or all object outline overlays."""
        self.viewer.clear_object_outlines(name=name)

    def set_legend(
        self,
        entries: LegendInput,
        *,
        name: str = "Legend",
        visible: bool = True,
        position: str = "top_right",
        text_color: LegendColorLike = "white",
        font_size: float = 10.0,
        marker_size: float = 10.0,
        row_spacing: float = 9.0,
        padding: float = 6.0,
        background_color: LegendColorLike = (0.0, 0.0, 0.0, 0.65),
        border_color: LegendColorLike = (1.0, 1.0, 1.0, 0.8),
        border_width: float = 1.0,
    ) -> LegendOverlay:
        """Set a canvas legend overlay."""
        return self.viewer.set_legend(
            entries,
            name=name,
            visible=visible,
            position=position,
            text_color=text_color,
            font_size=font_size,
            marker_size=marker_size,
            row_spacing=row_spacing,
            padding=padding,
            background_color=background_color,
            border_color=border_color,
            border_width=border_width,
        )

    def clear_legend(self, name: str = "Legend") -> None:
        """Clear a named canvas legend overlay."""
        self.viewer.clear_legend(name=name)

    def refresh_legend_from_source(self, name: str = "Legend") -> LegendOverlay | None:
        """Refresh a point-derived legend from its source layer."""
        return self.viewer.refresh_legend_from_source(name=name)

    def set_legend_auto_sync(self, name: str = "Legend", enabled: bool = True) -> LegendOverlay | None:
        """Enable or disable live refresh for a point-derived legend."""
        return self.viewer.set_legend_auto_sync(name=name, enabled=enabled)

    def set_legend_from_points(
        self,
        layer: Points | str,
        *,
        label_property: str = "label",
        name: str = "Legend",
        color_source: str = "face",
        marker_source: str = "symbol",
        group_by_style: bool = True,
        sync: bool = False,
        visible: bool = True,
        position: str = "top_right",
        text_color: LegendColorLike = "white",
        font_size: float = 10.0,
        marker_size: float = 10.0,
        row_spacing: float = 9.0,
        padding: float = 6.0,
        background_color: LegendColorLike = (0.0, 0.0, 0.0, 0.65),
        border_color: LegendColorLike = (1.0, 1.0, 1.0, 0.8),
        border_width: float = 1.0,
    ) -> LegendOverlay:
        """Set a canvas legend overlay from a Points layer."""
        return self.viewer.set_legend_from_points(
            layer,
            label_property=label_property,
            name=name,
            color_source=color_source,
            marker_source=marker_source,
            group_by_style=group_by_style,
            sync=sync,
            visible=visible,
            position=position,
            text_color=text_color,
            font_size=font_size,
            marker_size=marker_size,
            row_spacing=row_spacing,
            padding=padding,
            background_color=background_color,
            border_color=border_color,
            border_width=border_width,
        )

    def add_image_mask(
        self,
        array: np.ndarray,
        name: str = "Masks",
        colors: np.ndarray | DirectLabelColormap | None = None,
        opacity: float = 0.75,
        editable: bool = False,
    ) -> Labels:
        """Add image labels layer."""
        layer = self.try_reuse(name, Labels)
        if layer is None:
            layer = self.viewer.add_labels(
                array.astype(np.uint8),
                name=name,
                colormap=colors,
                opacity=opacity,
                multiscale=False,
            )
        else:
            layer.data = array
            layer.colormap = colors
        layer.visible = True
        layer.editable = editable
        return layer

    def add_shapes_layer(self, data: ty.List[np.ndarray], shape_type: ty.List[str], name: str) -> Shapes:
        """Add new shapes layer with specified shapes."""
        return self.viewer.add_shapes(
            data=data,
            shape_type=shape_type,
            ndim=max(self.viewer.dims.ndim, 2),
            scale=self.viewer.layers.extent.step,
            name=name,
        )

    def remove_image_mask(self, name: str = "Masks") -> None:
        """Remove image labels layer."""
        self.remove_layer(name)

    def activate_extract_layer(self) -> None:
        """Activate extraction layer in case it was deactivated during plotting."""
        if self.shape_layer is not None:
            self.add_extract_shapes_layer()
        elif self.extract_layer is not None:
            self.add_extract_labels_layer()

    def add_paint_mask(self) -> None:
        """Add new paint layer if one is not present yet."""
        if self.paint_layer is None:
            self.viewer.new_labels_for_image(self.image_layer, PAINT_NAME)
            self.paint_layer = self.viewer.layers[PAINT_NAME]
        self.viewer.layers.selection.add(self.paint_layer)

    def add_extract_labels_layer(self) -> Labels:
        """Add new (or reuse existing) layer to enable data extraction."""
        if self.extract_layer is None:
            self.viewer.new_labels_for_image(self.image_layer, LABELS_NAME)
            self.extract_layer = self.viewer.layers[LABELS_NAME]
        self.viewer.layers.selection.add(self.extract_layer)
        return self.extract_layer

    def add_extract_shapes_layer(self) -> Shapes:
        """Add new (or reuse existing) layer to enable data extraction."""
        if self.shape_layer is None:
            self.viewer.add_shapes(
                ndim=max(self.viewer.dims.ndim, 2),
                scale=self.viewer.layers.get_extent([self.image_layer]).step,
                name=SHAPES_NAME,
            )
            self.shape_layer = self.viewer.layers[SHAPES_NAME]
        self.viewer.layers.selection.add(self.shape_layer)
        return self.shape_layer

    def add_points_layer(
        self,
        text: ty.List[str],
        position: ty.List,
        text_schema: str = "{label}",
        text_size: int = 12,
        text_color: str = "#FFFFFF",
        translation: ty.Tuple = (0, 0),
        text_anchor: str = "upper_left",
        name: str = "Text",
        size: float = 1,
    ) -> Points:
        """Add text layer.

        In Napari, there is no specific text layer, but the points layer can be used display labels
        """
        data = np.asarray(position)
        # assert len(data) == len(text), "The number of text labels should match that of the number of points."

        text_schema_dict = {
            "text": text_schema,
            "size": text_size,
            "color": text_color,
            "translation": np.array(translation),
            "anchor": text_anchor,
        }
        properties = {"label": text}

        layer = self.try_reuse(name, Points)
        if layer is not None:
            layer.data = data
            layer.text = text_schema
            layer.properties = properties
        else:
            layer = self.viewer.add_points(
                data,
                size=size,  # size of the point(s)
                text=text_schema_dict,
                properties=properties,
                name=name,
            )
        return layer

    def add_text_label(
        self,
        text: ty.List[str],
        position: ty.List,
        text_schema: str = "{label}",
        text_size: int = 12,
        text_color: str = "#FFFFFF",
        translation: ty.Tuple = (0, 0),
        text_anchor: str = "upper_left",
        name: str = "Text",
    ) -> Points:
        """Add text layer.

        In Napari, there is no specific text layer, but the points layer can be used display labels
        """
        data = np.asarray(position)
        assert len(data) == len(text), "The number of text labels should match that of the number of points."

        text_schema_dict = {
            "text": text_schema,
            "size": text_size,
            "color": text_color,
            "translation": np.array(translation),
            "anchor": text_anchor,
        }
        properties = {"label": text}

        layer = self.try_reuse(name, Points)
        if layer is not None:
            layer.data = data
            layer.text = text_schema
            layer.properties = properties
        else:
            layer = self.viewer.add_points(
                data,
                size=0,  # size if the point(s)
                text=text_schema_dict,
                properties=properties,
                name=name,
            )
        return layer


if __name__ == "__main__":  # pragma: no cover
    from qtextra.config.theme import THEMES
    from qtextra.helpers import make_btn
    from qtextra.utils.dev import exec_, qframe
    from skimage import data

    def _main(frame, ha) -> tuple:
        def _on_btn():
            """Button action."""
            nonlocal wrapper

            raise ValueError("Test error")  # noqa

        wrapper = NapariImageView(frame)
        ha.addWidget(wrapper.widget, stretch=True)
        THEMES.set_theme_stylesheet(wrapper.widget)

        wrapper.plot(data.astronaut(), clip=False)
        wrapper.viewer.add_points(
            np.array([0, 0]),
            size=0,
            text={
                "text": "IM: {label}",
                "size": 12,
                "color": "white",
                "translation": np.array([0, 0]),
                "anchor": "upper_left",
            },
            properties={"label": ["TEST"]},
        )

        ha.addWidget(make_btn(frame, "Click me", func=_on_btn))

    def _main2(frame, ha) -> tuple:
        def _on_btn():
            """Button action."""
            nonlocal wrapper1, wrapper2

            raise ValueError("Test error")  # noqa

        wrapper1 = NapariImageView(frame, title="one")
        THEMES.set_theme_stylesheet(wrapper1.widget)
        ha.addWidget(wrapper1.widget, stretch=True)
        wrapper1.plot(data.astronaut(), clip=False)

        wrapper2 = NapariImageView(frame, title="two")
        THEMES.set_theme_stylesheet(wrapper2.widget)
        ha.addWidget(wrapper2.widget, stretch=True)
        wrapper2.plot(data.binary_blobs(), clip=False)

        ha.addWidget(make_btn(frame, "Click me", func=_on_btn))

    app, frame, ha = qframe(horz=False)
    frame.setMinimumSize(600, 600)
    _main(frame, ha)
    frame.show()
    exec_(app)

# QtCompareView

Judge the difference between two images, for example before and after a correction.

![An ion image with horizontal stripes left of a divider and without them on the right](../assets/compare_view.png)

Source: [`examples/compare_view.py`](../../examples/compare_view.py)

## Usage

```python
from qtextraplot.widgets import QtCompareView

view = QtCompareView(parent, colormap="magma")
view.set_images(raw, normalized, left_name="Raw", right_name="Normalized")

view.set_mode("difference")
view.set_contrast_limits((0, 1500))  # None returns to the joint range of both images
view.evt_hover.connect(print)  # (row, col, left value, right value), or None outside of the images
view.to_image().save("comparison.png")
```

## Modes

| Key | Mode | What it shows |
| --- | --- | --- |
| 1 | `"swipe"` | The left image on one side of a divider and the right image on the other |
| 2 | `"side_by_side"` | Two panes with linked zoom, pan and crosshair |
| 3 | `"blink"` | The two images in turn, with the name of the visible one |
| 4 | `"checkerboard"` | The two images on alternate squares; the top-left square shows the left image |
| 5 | `"difference"` | Black where the images match, green where the left one is brighter, magenta where the right one is |

## Mouse and keyboard

- The wheel zooms about the cursor, a drag pans and a double click fits the images. `+` and `-` zoom about the middle.
- Drag the divider, or move it with Left and Right (also Up and Down if it is horizontal).
- Space pauses the blink mode. In the other modes, except side by side, hold it to see the right image alone.

## Notes

- To compare two layers of a napari viewer, use `LayerComparison` from
  [`qtextraplot._napari.image.compare`](../../src/qtextraplot/_napari/image/compare.py). The swipe, checkerboard and
  difference modes have the same names and colors there. Its top layer corresponds to the left image here and its bottom
  layer to the right image.
- By default both 2D images use the joint range of their finite values, so equal values have equal colors.
  `set_contrast_limits(None, "individual")` uses the range of each image instead. This hides differences in overall
  intensity, also in the difference mode.
- The difference is taken between intensities within the contrast limits, before the colormap. For RGB images the
  intensity is the brightest channel.
- Zoomed out, several image pixels are averaged into one screen pixel. In the difference mode, a mix of green and magenta
  pixels then looks gray. Zoom in to 1:1 to see each pixel.
- Images of different shapes are aligned at the top-left corner in pixel coordinates, without resampling, and the view
  covers both. In the difference mode, a pixel that only one image has is compared with zero.
- NaN is transparent. Pixels that are NaN in both images are also transparent in the difference mode.
- The images are copied, so call `set_images` again after a change to the arrays. The zoom is kept if the images cover
  the same area as before. Limits and colormap stay as they are.
- Float RGB images are clipped to 0-1. RGB images of other types than uint8 and float are rejected.
- A 1:1 view and `zoom` refer to screen pixels, so on a high-DPI screen a 1:1 image is smaller than its size in points.
- The toolbar needs a width of about 810 pixels. In narrow places, use `show_toolbar=False`; the keys still work.
- The blink timer stops while the widget is hidden. The shortest interval is 200 ms, to stay below three flashes per
  second.

## API

| Constructor argument | Default | Meaning |
| --- | --- | --- |
| `parent` | `None` | Parent widget |
| `mode` | `"swipe"` | One of the modes above |
| `contrast_limits` | `None` | (low, high) for both 2D images, or None for the range of the data |
| `contrast` | `"shared"` | `"shared"` or `"individual"` range if there are no limits |
| `colormap` | `None` | None for grayscale, an (N, 3) or (N, 4) array, or the name of a matplotlib or napari colormap |
| `show_toolbar` | `True` | Show the row with the mode selector and the view controls |

| Signal | Payload |
| --- | --- |
| `evt_mode_changed(str)` | New mode |
| `evt_position_changed(float)` | Position of the divider, from 0 to 1 |
| `evt_view_changed(object)` | Visible region as (x, y, width, height) in image pixels |
| `evt_hover(object)` | (row, col, left value, right value), or None. A value is None outside of its image and a tuple for RGB |

| Property | Setter | Meaning |
| --- | --- | --- |
| `mode` | `set_mode` | Current mode |
| `position` | `set_position` | Position of the divider as a fraction of the view, from the left or the top |
| `orientation` | `set_orientation` | `"vertical"` or `"horizontal"` divider |
| `blink_interval` | `set_blink_interval` | Time per image in milliseconds, from 200 to 5000 |
| `blink_paused` | `set_blink_paused` | Whether the blink mode stays on one image |
| `squares` | `set_squares` | Checkerboard squares along the longer side of the images, from 2 to 40 |
| `zoom` | `set_zoom` | Screen pixels per image pixel |
| `contrast_limits` | `set_contrast_limits` | Limits applied to the left and right image |

| Method | Meaning |
| --- | --- |
| `set_images(left, right, left_name, right_name)` | Show two images, 2D of any numeric type or RGB(A) |
| `set_colormap(colormap)` | Set the colors of 2D images |
| `fit()` | Fit the images to the view, and keep them fitted when it is resized |
| `clear()` | Remove both images |
| `to_image()` | Return the current view as a `QImage`, without the cursor marks |

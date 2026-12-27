# QtLegend

An interactive legend that hides, isolates and highlights the classes or lines of a plot.

![A kidney section with seven tissue classes next to a legend with one hidden class](../assets/legend.png)

Source: [`examples/legend.py`](../../examples/legend.py)

## Usage

```python
from qtextraplot.widgets import LegendItem, QtLegend

legend = QtLegend(
    parent,
    [
        LegendItem(1, "Cortex", "#4E79A7", count=20730),
        LegendItem(2, "Medulla", "#F28E2B", count=10034),
        LegendItem(3, "Capsule", "#B07AA1", count=5257, visible=False),
    ],
    title="Tissue classes",
)
legend.evt_visibility_changed.connect(print)  # {1: True, 2: False, 3: False}
legend.evt_hovered.connect(print)  # 2, then None
```

### With a pyqtgraph canvas

Use the gid of each line as the key.

```python
from qtextraplot.pyqtgraph import ViewPyQtGraphCanvas

view = ViewPyQtGraphCanvas(parent)
view.plot(x, raw, gid="raw", color="#61738a")
view.plot(x, fit, gid="fit", color="#2879b8")
legend = QtLegend(
    parent,
    [LegendItem("raw", "Raw", "#61738a", marker="line"), LegendItem("fit", "Fit", "#2879b8", marker="line")],
    colors_editable=True,
)


def on_visibility_changed(visible: dict[str, bool]) -> None:
    for gid, shown in visible.items():
        view.set_item_visible(gid, shown)


legend.evt_visibility_changed.connect(on_visibility_changed)
legend.evt_color_changed.connect(lambda gid, color: view.update_item(gid, color=color))
```

Leave out `label=` in `view.plot`, otherwise the canvas draws its own legend as well.

### With napari layers

For a labels layer, use the class value as the key and give hidden classes a transparent colour.

```python
from napari.utils import DirectLabelColormap


def update_colors(*_) -> None:
    colors = {item.key: item.color if item.visible else "transparent" for item in legend.items()}
    layer.colormap = DirectLabelColormap(color_dict={None: "transparent", **colors})


legend.evt_visibility_changed.connect(update_colors)
legend.evt_color_changed.connect(update_colors)
update_colors()
```

For one image layer per entry, use the layer name as the key.

```python
def show_layers(visible: dict[str, bool]) -> None:
    for name, shown in visible.items():
        viewer.layers[name].visible = shown


legend.evt_visibility_changed.connect(show_layers)
```

## Notes

- Click an entry to show or hide it. Double click or Alt+click shows only that entry, and doing it again brings back
  what was visible before. The context menu has the same actions, and Show all, Hide all, Invert and Copy as image.
- A click takes effect after 250 ms, because it could be the start of a double click. Alt+click and the keyboard act at
  once.
- Keyboard: Tab reaches the legend, the arrow keys, Home and End move between entries, Space shows or hides, Enter shows
  only that entry.
- Hidden entries have a hollow marker and muted text, so they can be told apart without seeing the colour.
- `evt_visibility_changed` is emitted once per operation, with the visibility of all entries. This also holds for changes
  made in code. `set_items` does not emit it.
- `orientation="flow"` wraps the entries and asks the layout for the height it needs. `"vertical"` is a scrolling list.
- The search box appears for more than 12 entries. It only filters what is listed: Show all, Hide all and Invert apply to
  every entry.
- To place the legend over a plot, make it a child of the plot widget and move it. It paints the theme background.
- `to_image()` draws the whole legend, also the part that is scrolled out of view.

## API

### `LegendItem`

| Field | Default | Meaning |
| --- | --- | --- |
| `key` | | Unique identifier, any hashable value except None |
| `label` | | Displayed name |
| `color` | | Colour name or hex string |
| `count` | `None` | Number after the label |
| `visible` | `True` | Whether the entry is shown in the plot |
| `marker` | `"square"` | `"square"`, `"circle"` or `"line"` |

Items cannot be modified in place, use `update_item`.

### `QtLegend` constructor

| Argument | Default | Meaning |
| --- | --- | --- |
| `parent` | `None` | Parent widget |
| `items` | `None` | Entries to show |
| `orientation` | `"flow"` | `"flow"` or `"vertical"` |
| `title` | `""` | Text above the entries |
| `show_counts` | `True` | Show the count of each entry |
| `colors_editable` | `False` | Offer "Change colour..." in the context menu |
| `searchable` | `"auto"` | Show a search box: `True`, `False` or `"auto"` |

### Signals

| Signal | Emitted when |
| --- | --- |
| `evt_visibility_changed(dict)` | Entries were shown or hidden, with the visibility of every key |
| `evt_color_changed(key, str)` | The colour of an entry changed, with the new hex colour |
| `evt_hovered(key or None)` | The pointer moved to another entry, or left the entries |

### Methods

| Method | Description |
| --- | --- |
| `set_items(items)`, `items()`, `item(key)` | Replace or return the entries |
| `update_item(key, **changes)` | Change fields of one entry |
| `set_color(key, color)` | Change the colour of one entry |
| `set_visible(key, visible)` | Show or hide one entry |
| `visible_keys()`, `visibility()` | Return the visible keys, or the visibility of every key |
| `solo(key)` | Show only one entry, or bring back the earlier visibility |
| `show_all()`, `hide_all()`, `invert()` | Change all entries |
| `to_image(background=None, scale=2, include_hidden=False)` | Draw the legend as a `QImage` |
| `copy_to_clipboard()` | Copy the legend as an image |

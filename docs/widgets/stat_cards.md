# QtStatCards

A row of cards with the key numbers of a dataset or a quality report.

![Six cards with numbers about an imaging dataset above a table of checks](../assets/stat_cards.png)

Source: [`examples/stat_cards.py`](../../examples/stat_cards.py)

## Usage

```python
from qtextraplot.widgets import QtStatCards, Stat

cards = QtStatCards(
    parent,
    [
        Stat("pixels", "Pixels", 128_640),
        Stat("tic", "Median TIC", 2.32e6, trend=tic_per_row, format="compact"),
        Stat("mass_error", "Mass error", 1.8, unit="ppm", reference=2.6, better="lower", status="ok"),
        Stat("fdr", "Annotated at 10% FDR", hint="Not computed"),
    ],
    selectable=True,
)
cards.evt_selection_changed.connect(table.filter_by_key)  # your own function, gets the key or None
cards.update_stat("fdr", value=212, hint="")
```

## Notes

- The cards share the width. When it gets narrow they wrap, evenly over the rows, and the widget asks the layout for the
  height it needs. A window that is too short for all rows cuts them off, so put the cards in a scroll area in that case.
- A value of None or NaN is shown as "-" with the hint below it. For other values, the hint is in the tooltip.
- The change is in percent of the reference. For a reference of 0 it is the difference instead. With `better`, an
  improvement is green and the opposite is red. The sign, the small triangle and the tooltip say the same without colour.
- By default, integers are shown in full and other numbers with four significant digits. `format="compact"` gives
  "2.32 M". A number that is too long for its card is also shortened like this, and the tooltip has it in full.
- The sparkline leaves out NaN and infinite values. Longer trends are averaged down to 200 points.
- With `selectable=True`, click a card or press Enter or Space to select it, and again to clear the selection. Tab moves
  between the cards. Without it, the cards do not react to clicks and do not take focus.
- The context menu copies one value, or all of them as a table for a spreadsheet. Copied values are not rounded.
- `update_stat` and `set_stats` keep the existing cards, so frequent updates do not flicker.

## API

### `Stat`

| Field | Default | Meaning |
| --- | --- | --- |
| `key` | | Unique identifier, any hashable value except None |
| `title` | | Text above the value |
| `value` | `None` | Number, short text or None |
| `unit` | `""` | Text after the value |
| `reference` | `None` | Value to compare with |
| `better` | `None` | `"higher"`, `"lower"` or None |
| `trend` | `None` | Values of the sparkline |
| `status` | `None` | `"ok"`, `"warning"`, `"error"` or None |
| `hint` | `""` | Explanation, or the reason why a value is missing |
| `format` | `None` | `"compact"`, a format spec such as `",.2f"`, or a function that returns the text |

Stats cannot be modified in place, use `update_stat`.

### `QtStatCards` constructor

| Argument | Default | Meaning |
| --- | --- | --- |
| `parent` | `None` | Parent widget |
| `stats` | `None` | Numbers to show |
| `columns` | `None` | Largest number of cards per row, by default as many as fit |
| `selectable` | `False` | Select cards by click or key |

### Signals

| Signal | Emitted when |
| --- | --- |
| `evt_clicked(key)` | A selectable card was clicked, or activated by key |
| `evt_selection_changed(key or None)` | Another card was selected, or the selection was cleared |

### Methods

| Method | Description |
| --- | --- |
| `set_stats(stats)`, `stats()`, `clear()` | Replace, return or remove all stats |
| `update_stat(key, **changes)`, `stat(key)` | Change fields of one stat, or return it |
| `selected`, `set_selected(key)` | Key of the selected card, and how to change it |
| `copy_value(key)`, `copy_all()`, `to_tsv()` | Copy or return the values |

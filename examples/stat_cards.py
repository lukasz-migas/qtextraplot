"""QtStatCards on top of a quality report of an imaging dataset.

Click a card to list only the checks behind that number, click it again to list all of them.
"""

from __future__ import annotations

import numpy as np
import qtextra.helpers as hp
from qtextra.config import THEMES
from qtpy.QtWidgets import QAbstractItemView, QApplication, QHeaderView, QTableWidget, QTableWidgetItem, QWidget

from qtextraplot.widgets import QtStatCards, Stat

rng = np.random.default_rng(7)
# median TIC of each acquired row, the source was cleaned after two thirds of the run
median_tic = 2.1e6 + 2.5e5 * np.sin(np.linspace(0, 3, 60)) + rng.normal(0, 6e4, 60)
median_tic[40:] += 4e5
median_tic[25:28] = np.nan

STATS = [
    Stat("pixels", "Pixels", 128_640, hint="Pixels inside the tissue mask."),
    Stat("ions", "Detected ions", 2_417, reference=2_318, better="higher", hint="Peaks in at least 1% of the pixels."),
    Stat(
        "tic",
        "Median TIC",
        float(np.nanmedian(median_tic)),
        trend=median_tic,
        format="compact",
        hint="The line shows the median of each acquired row.",
    ),
    Stat("mass_error", "Mass error", 1.8, unit="ppm", reference=2.6, better="lower", status="ok"),
    Stat(
        "off_tissue",
        "Off-tissue signal",
        14.2,
        unit="%",
        reference=6.5,
        better="lower",
        status="warning",
        hint="Above 10% points to delocalisation or matrix signal.",
    ),
    Stat("fdr", "Annotated at 10% FDR", None, hint="Not computed"),
]
CHECKS = [
    ("pixels", "Pixels without a spectrum", "0", "Passed"),
    ("pixels", "Pixels with a TIC below 1% of the median", "312", "Passed"),
    ("ions", "Ions shared with the reference section", "2,190", "Passed"),
    ("ions", "Ions found in the matrix blank", "164", "Review"),
    ("tic", "Drift from first to last row", "+18%", "Review"),
    ("tic", "Rows without data", "3", "Review"),
    ("mass_error", "Median error of 6 lock masses", "1.8 ppm", "Passed"),
    ("mass_error", "Largest error of a lock mass", "4.1 ppm", "Passed"),
    ("off_tissue", "Ions brighter outside the tissue", "343", "Failed"),
    ("off_tissue", "Edge blur of m/z 798.54", "120 um", "Review"),
    ("fdr", "Annotation database", "not selected", "Not run"),
]

app = QApplication([])
window = QWidget()
window.setWindowTitle("Quality report: kidney section 12")

cards = QtStatCards(window, STATS, selectable=True)
status = hp.make_label(window, "")
table = QTableWidget(len(CHECKS), 3, window)
table.setHorizontalHeaderLabels(["Check", "Result", "Status"])
table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
table.verticalHeader().hide()
table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
for row, (_, *cells) in enumerate(CHECKS):
    for column, text in enumerate(cells):
        table.setItem(row, column, QTableWidgetItem(text))


def filter_checks(key: str | None) -> None:
    """List the checks of the selected card, or all of them."""
    for index, (check_key, *_) in enumerate(CHECKS):
        table.setRowHidden(index, key is not None and check_key != key)
    n_rows = sum(key in (None, check_key) for check_key, *_ in CHECKS)
    title = "all numbers" if key is None else cards.stat(key).title.lower()
    status.setText(f"{n_rows} checks for {title}")


cards.evt_selection_changed.connect(filter_checks)
filter_checks(cards.selected())

hp.make_v_layout(cards, status, table, stretch_id=2, spacing=10, margin=12, parent=window)
THEMES.apply(window)
window.resize(1080, 520)
window.setFocus()
window.show()
app.exec()

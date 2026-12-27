"""Tests for the public exports of qtextraplot.widgets."""

from __future__ import annotations

import subprocess
import sys

from qtextraplot import widgets
from qtextraplot._widgets import compare_view, legend, stat_cards


def test_widgets_are_exported() -> None:
    assert widgets.QtCompareView is compare_view.QtCompareView
    assert widgets.LegendItem is legend.LegendItem
    assert widgets.QtLegend is legend.QtLegend
    assert widgets.QtStatCards is stat_cards.QtStatCards
    assert widgets.Stat is stat_cards.Stat


def test_import_does_not_load_plotting_backends() -> None:
    # qtextra comes first, because some of its releases load napari
    code = (
        "import sys, qtextra.config; before = set(sys.modules); import qtextraplot.widgets; "
        "print([m for m in ('napari', 'vispy', 'matplotlib', 'pyqtgraph') if m in set(sys.modules) - before])"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert result.stdout.strip() == "[]"

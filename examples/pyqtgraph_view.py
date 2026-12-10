"""Browse interactive PyQtGraph examples built from synthetic data."""

from __future__ import annotations

import sys

import numpy as np
from qtextra import helpers as hp
from qtpy.QtCore import QRectF
from qtpy.QtGui import QPalette
from qtpy.QtWidgets import QApplication, QTabWidget, QWidget

from qtextraplot.config import CANVAS
from qtextraplot.pyqtgraph import ViewPyQtGraphCanvas

BLUE = "#2879b8"
ORANGE = "#a76b23"
PURPLE = "#a04a82"
SLATE = "#61738a"


def _page(view: ViewPyQtGraphCanvas, *controls: QWidget) -> QWidget:
    page = QWidget()
    row = hp.make_h_layout(*controls, stretch_after=True, spacing=8, margin=(8, 6, 8, 6))
    hp.make_v_layout(row, view.widget, stretch_id=1, margin=0, spacing=0, parent=page)
    return page


def _signal_page() -> QWidget:
    view = ViewPyQtGraphCanvas(title="Signal and measurement uncertainty", show_toolbar=True)
    view.set_labels(x_label="Time (s)", y_label="Amplitude")

    x = np.linspace(0, 10, 241)
    signal = np.sin(1.4 * x) * np.exp(-0.09 * x)
    uncertainty = 0.14 + 0.02 * x
    view.fill_between(
        x,
        signal - uncertainty,
        signal + uncertainty,
        gid="uncertainty",
        color=BLUE,
        edge_color=BLUE,
        opacity=0.2,
        zorder=-2,
    )
    view.plot(x, signal, gid="fit", label="Fitted signal", color=BLUE, width=2.5, zorder=1)
    view.plot(
        x,
        signal * 0.7,
        gid="reference",
        label="Reference (dashed)",
        color=ORANGE,
        width=1.5,
        style="dashed",
        opacity=0.9,
    )

    sample = slice(12, None, 24)
    sample_x = x[sample]
    sample_y = signal[sample] + 0.08 * np.cos(3 * sample_x)
    colors = [PURPLE if point >= model else ORANGE for point, model in zip(sample_y, signal[sample], strict=True)]
    view.scatter(
        sample_x,
        sample_y,
        gid="samples",
        label="Samples",
        color=colors,
        size=np.linspace(7, 12, sample_x.size),
        marker="^",
        edge_color=SLATE,
        width=1,
        opacity=0.95,
        zorder=3,
    )
    view.errorbar(
        sample_x,
        sample_y,
        gid="errors",
        xerr=0.09,
        yerr=np.stack((uncertainty[sample] * 0.55, uncertainty[sample] * 0.8)),
        cap_width=0.09,
        color=SLATE,
        width=1.25,
        opacity=0.9,
        zorder=2,
    )
    uncertainty_toggle = hp.make_checkbox(None, "Show uncertainty", value=True, expand=False)

    def show_uncertainty(visible: bool) -> None:
        view.set_item_visible("uncertainty", visible)
        view.set_item_visible("errors", visible)

    stroke = hp.make_combobox(
        None,
        items=["Dashed", "Solid", "Dotted"],
        expand=False,
        tooltip="Change the stroke and watch the reference entry update in the legend.",
    )
    stroke_label = hp.make_label(None, "Reference stroke")
    stroke_label.setBuddy(stroke)

    def update_reference(index: int) -> None:
        style = ("dashed", "solid", "dotted")[index]
        view.update_item("reference", style=style, label=f"Reference ({style})")

    uncertainty_toggle.toggled.connect(show_uncertainty)
    stroke.currentIndexChanged.connect(update_reference)
    return _page(view, uncertainty_toggle, stroke_label, stroke)


def _steps_page() -> QWidget:
    view = ViewPyQtGraphCanvas(
        title="Programmed and measured flow",
        x_label="Time (s)",
        y_label="Flow (mL/s)",
        show_toolbar=True,
    )
    time = np.arange(6, dtype=float)
    target = np.array([1.2, 1.8, 1.8, 3.2, 2.8, 2.0])
    measured = np.array([1.05, 1.64, 1.72, 2.9, 2.65, 1.97])
    base = 0.4
    view.bar(
        time,
        measured - base,
        gid="measured",
        label="Measured flow",
        width=[0.35, 0.5, 0.35, 0.65, 0.5, 0.6],
        bottom=base,
        color=ORANGE,
        edge_color=ORANGE,
        opacity=0.65,
        zorder=0,
    )
    view.add_hline(base, color=SLATE, width=1)
    view.step(
        time,
        target,
        gid="target",
        label="Programmed flow",
        where="post",
        color=BLUE,
        width=2.5,
        opacity=0.95,
        zorder=2,
    )
    view.set_legend_visible(True, offset=(10, 10))

    alignment = hp.make_combobox(
        None,
        items=["After x", "Before x", "Bin edges"],
        expand=False,
        tooltip="Try changing alignment after zooming or hiding the programmed flow in the legend.",
    )
    label = hp.make_label(None, "Step alignment")
    label.setBuddy(alignment)

    def update_steps(index: int) -> None:
        where = ("post", "pre", "edges")[index]
        x = np.arange(target.size + 1, dtype=float) if where == "edges" else time
        view.update_item("target", x=x, where=where)

    alignment.currentIndexChanged.connect(update_steps)
    return _page(view, label, alignment)


def _histogram_page() -> QWidget:
    view = ViewPyQtGraphCanvas(
        title="Weighted distribution of simulated response times",
        x_label="Response time (ms)",
        y_label="Weighted count",
        show_toolbar=True,
    )
    rng = np.random.default_rng(42)
    values = np.concatenate((rng.normal(100, 8, 400), rng.normal(135, 14, 180)))
    weights = np.where(values < 115, 1.0, 1.5)
    value_range = (60.0, 185.0)
    fd_edges = np.histogram_bin_edges(values, bins="fd", range=value_range)
    bins = (18, fd_edges, [60, 75, 85, 95, 105, 115, 130, 150, 185])
    view.hist(
        values,
        gid="distribution",
        bins=bins[0],
        weights=weights,
        value_range=value_range,
        density=False,
        color=BLUE,
        edge_color=SLATE,
        opacity=0.85,
    )

    binning = hp.make_combobox(None, items=["Equal width", "Freedman-Diaconis", "Custom edges"], expand=False)
    label = hp.make_label(None, "Binning")
    label.setBuddy(binning)
    density = hp.make_checkbox(None, "Density", tooltip="Normalize the total histogram area to 1.", expand=False)

    def update_histogram() -> None:
        normalized = density.isChecked()
        view.update_item(
            "distribution",
            bins=bins[binning.currentIndex()],
            density=normalized,
            y_label="Probability density (1/ms)" if normalized else "Weighted count",
        )

    def update_density() -> None:
        update_histogram()
        view.reset_limits(reset_x=False)

    binning.currentIndexChanged.connect(update_histogram)
    density.toggled.connect(update_density)
    return _page(view, label, binning, density)


def _image_page() -> QWidget:
    view = ViewPyQtGraphCanvas(
        title="Simulated intensity map",
        x_label="Horizontal position (mm)",
        y_label="Vertical position (mm)",
        show_toolbar=True,
    )
    x, y = np.meshgrid(np.linspace(-4, 4, 320), np.linspace(-2.5, 2.5, 200))
    image = np.exp(-((x + 1.4) ** 2 + (y - 0.6) ** 2) / 0.7)
    image += 0.7 * np.exp(-((x - 1.2) ** 2 / 1.6 + (y + 0.5) ** 2 / 0.4))
    view.imshow(
        image,
        gid="intensity",
        cmap="viridis",
        auto_levels=False,
        levels=(0.0, 1.0),
        rect=QRectF(-4, -2.5, 8, 5),
        aspect="equal",
        opacity=0.95,
        zorder=-10,
        colorbar=True,
        colorbar_label="Intensity",
    )
    colormap = hp.make_combobox(None, items=["viridis", "magma", "cividis"], expand=False)
    label = hp.make_label(None, "Colormap")
    label.setBuddy(colormap)
    colormap.currentTextChanged.connect(lambda name: view.update_item("intensity", cmap=name))

    upper_level = hp.make_double_spin_box(
        None,
        minimum=0.1,
        maximum=1.5,
        value=1.0,
        step_size=0.05,
        n_decimals=2,
        expand=False,
        tooltip="Intensity mapped to the brightest color.",
    )
    level_label = hp.make_label(None, "Upper level")
    level_label.setBuddy(upper_level)
    upper_level.valueChanged.connect(lambda value: view.update_item("intensity", levels=(0.0, value)))

    show_scale = hp.make_checkbox(None, "Colorbar", value=True, expand=False)
    show_scale.toggled.connect(lambda visible: view.update_item("intensity", colorbar=visible))
    return _page(view, label, colormap, level_label, upper_level, show_scale)


def main() -> int:
    """Open the gallery with one interactive plot per tab."""
    app = QApplication.instance() or QApplication(sys.argv)
    canvas_base = app.palette().color(QPalette.ColorRole.Base)
    CANVAS.theme = "dark" if canvas_base.lightness() < 128 else "light"

    gallery = QTabWidget()
    gallery.setWindowTitle("PyQtGraph plot gallery")
    toolbar_text = CANVAS.as_hex("axis")
    gallery.setStyleSheet(
        f"QToolBar QToolButton {{ color: {toolbar_text}; }} "
        "QToolBar QToolButton#qt_toolbar_ext_button { background: #e6e9ed; }",
    )
    gallery.addTab(_signal_page(), "Signal")
    gallery.addTab(_steps_page(), "Bars and steps")
    gallery.addTab(_histogram_page(), "Histogram")
    gallery.addTab(_image_page(), "Image")
    gallery.resize(920, 600)
    gallery.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

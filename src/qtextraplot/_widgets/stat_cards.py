"""Row of cards with the key numbers of a dataset or a report."""

# ruff: noqa: TRY003

from __future__ import annotations

import html
import math
import numbers
import typing as ty
from collections.abc import Callable, Hashable, Iterable, Sequence
from dataclasses import dataclass, field, replace

import numpy as np
import qtextra.helpers as hp
from qtextra.config import THEMES
from qtpy.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt, Signal
from qtpy.QtGui import (
    QColor,
    QContextMenuEvent,
    QFocusEvent,
    QFont,
    QFontMetricsF,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPolygonF,
    QResizeEvent,
)
from qtpy.QtWidgets import QMenu, QSizePolicy, QWidget

__all__ = ("QtStatCards", "Stat")

Better = ty.Literal["higher", "lower"]
Status = ty.Literal["ok", "warning", "error"]

STATUS_STYLE: dict[str, tuple[str, str]] = {
    # status: (theme colour, icon)
    "ok": ("success", "success"),
    "warning": ("warning", "warning"),
    "error": ("error", "error"),
}
MAX_TREND_POINTS = 200


@dataclass(frozen=True)
class Stat:
    """One number of :class:`QtStatCards`.

    Parameters
    ----------
    key : Hashable
        Unique identifier.
    title : str
        Text above the value.
    value : int, float, str or None
        The number or a short text. None and NaN show "-" with the hint below it.
    unit : str
        Text after the value.
    reference : float, optional
        Earlier or expected value. The card shows how far the value is from it.
    better : {"higher", "lower"}, optional
        Which direction is an improvement. Without it, the change has a neutral colour.
    trend : sequence of float, optional
        Values of the sparkline. NaN values are left out.
    status : {"ok", "warning", "error"}, optional
        Adds a coloured edge and an icon.
    hint : str
        Explanation in the tooltip, and the reason why a value is missing.
    format : str or callable, optional
        ``"compact"`` shows "1.23 M", other strings are format specs such as ``",.2f"``. A callable gets the value and
        returns the text.
    """

    key: Hashable
    title: str
    value: ty.Any = None
    unit: str = ""
    reference: float | None = None
    better: Better | None = None
    trend: Sequence[float] | np.ndarray | None = field(default=None, compare=False)
    status: Status | None = None
    hint: str = ""
    format: str | Callable[[ty.Any], str] | None = None

    def __post_init__(self) -> None:
        if self.key is None:
            raise ValueError("A stat needs a key other than None.")
        if self.better not in (None, *ty.get_args(Better)):
            raise ValueError(f"'{self.better}' is not valid for better, use one of {ty.get_args(Better)} or None.")
        if self.status not in (None, *STATUS_STYLE):
            raise ValueError(f"'{self.status}' is not a valid status, use one of {tuple(STATUS_STYLE)} or None.")

    @property
    def is_missing(self) -> bool:
        """Whether there is no value to show."""
        return self.value is None or (_is_number(self.value) and math.isnan(self.value))

    def value_text(self) -> str:
        """Return the value as shown, without the unit."""
        return "-" if self.is_missing else _format_value(self.value, self.format)

    def change(self) -> tuple[int, str] | None:
        """Return the direction (-1, 0, 1) and the text of the change against the reference."""
        if self.is_missing or not _is_number(self.value) or not _is_number(self.reference):
            return None
        value, reference = float(self.value), float(self.reference)
        if not (math.isfinite(value) and math.isfinite(reference)):
            return None
        difference = value - reference
        if difference == 0:
            return 0, "Same"
        direction = 1 if difference > 0 else -1
        if reference == 0:
            sign = "+" if direction > 0 else "-"
            unit = f" {self.unit}" if self.unit else ""
            spec = self.format or ("compact" if abs(difference) >= 1e6 else None)
            return direction, f"{sign}{_format_value(abs(difference), spec)}{unit}"
        percent = 100 * difference / abs(reference)
        if abs(percent) < 0.05:
            return direction, "<0.1%"
        return direction, f"{percent:+,.0f}%" if abs(percent) >= 100 else f"{percent:+.1f}%"


def _is_number(value: ty.Any) -> ty.TypeGuard[float]:
    return isinstance(value, numbers.Real) and not isinstance(value, bool)


def _format_value(value: ty.Any, spec: str | Callable[[ty.Any], str] | None) -> str:
    if callable(spec):
        return spec(value)
    if not _is_number(value):
        return str(value)
    if spec == "compact":
        return _format_compact(float(value))
    if spec:
        # the same format is used for the reference, which may be a float next to an integer value
        return format(round(value) if spec.endswith("d") else value, spec)
    if isinstance(value, numbers.Integral):
        return f"{int(value):,}"
    value = float(value)
    if not math.isfinite(value):
        return str(value)
    if abs(value) >= 1000:
        return f"{value:,.0f}"
    if value != 0 and abs(value) < 1e-3:
        return f"{value:.3g}"
    return f"{value:.4g}"


def _format_compact(value: float) -> str:
    """Shorten to three digits and a suffix, for example 1.23 M."""
    suffixes = ("", " k", " M", " B", " T")
    index = 0
    # 999.5 would be rounded to 1000, so it moves on to the next suffix
    while abs(value) >= 999.5 and index < len(suffixes) - 1:
        value /= 1000
        index += 1
    return f"{value:,.0f}{suffixes[index]}" if abs(value) >= 999.5 else f"{value:.3g}{suffixes[index]}"


def _mix(first: QColor, second: QColor, weight: float) -> QColor:
    """Blend two colours, ``weight`` is the share of the first one."""
    return QColor.fromRgbF(
        weight * first.redF() + (1 - weight) * second.redF(),
        weight * first.greenF() + (1 - weight) * second.greenF(),
        weight * first.blueF() + (1 - weight) * second.blueF(),
    )


def _luminance(color: QColor) -> float:
    channels = (color.redF(), color.greenF(), color.blueF())
    red, green, blue = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _readable(color: QColor, background: QColor, ratio: float) -> QColor:
    """Move a theme colour towards the text colour until it stands out from the background."""
    text = THEMES.get_qt_color("text")
    for step in range(10):
        mixed = _mix(text, color, step / 10)
        dark, light = sorted((_luminance(mixed), _luminance(background)))
        if (light + 0.05) / (dark + 0.05) >= ratio:
            return mixed
    return text


def _scaled_font(font: QFont, factor: float, bold: bool = False) -> QFont:
    out = QFont(font)
    if font.pointSizeF() > 0:
        out.setPointSizeF(font.pointSizeF() * factor)
    else:
        out.setPixelSize(max(1, round(font.pixelSize() * factor)))
    if bold:
        out.setWeight(QFont.Weight.DemiBold)
    return out


def _fitting_font(font: QFont, text: str, width: float) -> QFont:
    """Shrink a font, to 60% at most, until the text fits the width."""
    # letter spacing depends on the size, so the width cannot be computed from the factor
    for percent in range(100, 60, -5):
        fitted = _scaled_font(font, percent / 100)
        if QFontMetricsF(fitted).horizontalAdvance(text) <= width:
            return fitted
    return _scaled_font(font, 0.6)


def _trend_points(trend: Sequence[float] | np.ndarray | None) -> np.ndarray:
    """Return the finite points of a trend scaled to 0-1, as an array of x and y pairs."""
    if trend is None:
        return np.empty((0, 2))
    y = np.asarray(trend, dtype=float).ravel()
    x = np.arange(y.size, dtype=float)
    finite = np.isfinite(y)
    x, y = x[finite] / max(y.size - 1, 1), y[finite]
    if y.size > MAX_TREND_POINTS:
        x, y = (np.array([part.mean() for part in np.array_split(values, MAX_TREND_POINTS)]) for values in (x, y))
    if y.size:
        span = y.max() - y.min()
        y = (y - y.min()) / span if span > 0 else np.full(y.size, 0.5)
    return np.column_stack((x, y))


class _StatCard(QWidget):
    """Paints one stat."""

    evt_activated = Signal(object)

    MARGIN = 12
    EDGE = 4
    LINE_GAP = 2
    # the line below the value is a little taller than its text to give the sparkline some height
    FOOTER_EXTRA = 5

    def __init__(self, parent: QWidget, stat: Stat, selectable: bool) -> None:
        super().__init__(parent)
        self._selectable = selectable
        self._selected = False
        self._pressed = False
        self._hovered = False
        self._show_focus = False
        if selectable:
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.set_stat(stat)

    def set_stat(self, stat: Stat) -> None:
        """Show another stat."""
        self.stat = stat
        self._trend = _trend_points(stat.trend)
        self.setToolTip(self._make_tooltip())
        parts = [f"{stat.title}: {stat.value_text()} {stat.unit}".strip()]
        if stat.status:
            parts.append(f"Status: {stat.status}")
        if stat.hint:
            parts.append(stat.hint)
        self.setAccessibleName(". ".join(parts))
        self.update()

    def set_selected(self, selected: bool) -> None:
        """Show or remove the outline of the selected card."""
        self._selected = selected
        self.setAccessibleDescription("Selected" if selected else "")
        self.update()

    def has_footer(self) -> bool:
        """Whether there is something to show below the value."""
        return self.stat.change() is not None or len(self._trend) > 0 or (self.stat.is_missing and bool(self.stat.hint))

    def content_height(self, footer: bool) -> int:
        """Height needed for the title, the value and, if asked for, the line below them."""
        self.ensurePolished()
        small, value = self._fonts()[:2]
        height = 2 * self.MARGIN - 4 + QFontMetricsF(small).height() + self.LINE_GAP + QFontMetricsF(value).height()
        if footer:
            height += self.LINE_GAP + QFontMetricsF(small).height() + self.FOOTER_EXTRA
        return math.ceil(height)

    def _fonts(self) -> tuple[QFont, QFont, QFont]:
        """Fonts of the small text, the value and the unit."""
        return _scaled_font(self.font(), 0.9), _scaled_font(self.font(), 1.7, bold=True), self.font()

    def _make_tooltip(self) -> str:
        stat = self.stat
        unit = f" {stat.unit}" if stat.unit else ""
        value = stat.value_text() if stat.is_missing else stat.value_text() + unit
        lines = [f"<b>{html.escape(stat.title)}</b>: {html.escape(value)}"]
        if stat.status:
            lines.append(f"Status: {stat.status}")
        if stat.hint:
            lines.append(html.escape(stat.hint))
        change = stat.change()
        if change is not None:
            verdict = ""
            if stat.better and change[0]:
                verdict = " (better)" if (change[0] > 0) == (stat.better == "higher") else " (worse)"
            lines.append(html.escape(f"Reference: {_format_value(stat.reference, stat.format)}{unit}{verdict}"))
        return "<br>".join(lines)

    # Painting --------------------------------------------------------------------------------------------------------
    def paintEvent(self, event: QPaintEvent) -> None:
        """Paint the card."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        text, background = THEMES.get_qt_color("text"), THEMES.get_qt_color("background")
        foreground, accent = THEMES.get_qt_color("foreground"), THEMES.get_qt_color("info")
        surface = _mix(foreground, background, 0.55 if self._hovered or self._pressed else 0.3)
        if self._selected:
            surface = _mix(accent, surface, 0.12)
        muted = _mix(text, surface, 0.72)

        shape = QPainterPath()
        shape.addRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 6, 6)
        painter.fillPath(shape, surface)
        if self.stat.status:
            painter.save()
            painter.setClipPath(shape)
            color = _readable(THEMES.get_qt_color(STATUS_STYLE[self.stat.status][0]), surface, 3)
            painter.fillRect(QRectF(0, 0, 1 + self.EDGE, self.height()), color)
            painter.restore()
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(accent, 2) if self._selected else QPen(foreground, 1))
        painter.drawPath(shape)
        if self._show_focus and self.hasFocus():
            painter.setPen(QPen(accent, 1, Qt.PenStyle.DashLine))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(4.5, 4.5, -4.5, -4.5), 4, 4)

        small, value_font, unit_font = self._fonts()
        small_height = QFontMetricsF(small).height()
        area = QRectF(self.rect()).adjusted(self.MARGIN + 2, self.MARGIN - 2, -self.MARGIN, -(self.MARGIN - 2))

        title_rect = QRectF(area.left(), area.top(), area.width(), small_height)
        if self.stat.status:
            self._paint_status(painter, title_rect, surface)
            title_rect.setWidth(title_rect.width() - small_height - 4)
        painter.setPen(muted)
        self._paint_text(painter, title_rect, self.stat.title, small)

        value_rect = QRectF(area.left(), title_rect.bottom() + self.LINE_GAP, area.width(), 0)
        value_rect.setHeight(QFontMetricsF(value_font).height())
        self._paint_value(painter, value_rect, value_font, unit_font, muted)

        footer_height = small_height + self.FOOTER_EXTRA
        footer = QRectF(area.left(), value_rect.bottom() + self.LINE_GAP, area.width(), footer_height)
        if self.stat.is_missing:
            painter.setPen(muted)
            self._paint_text(painter, footer, self.stat.hint, small)
        else:
            used = self._paint_change(painter, footer, small, surface, muted)
            footer.setLeft(footer.left() + used)
            self._paint_trend(painter, footer, surface)

    @staticmethod
    def _paint_text(painter: QPainter, rect: QRectF, text: str, font: QFont) -> float:
        """Paint one line that is shortened to fit, and return its width."""
        metrics = QFontMetricsF(font)
        text = metrics.elidedText(text, Qt.TextElideMode.ElideRight, rect.width())
        painter.setFont(font)
        painter.drawText(rect, Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextSingleLine, text)
        return metrics.horizontalAdvance(text)

    def _paint_status(self, painter: QPainter, title_rect: QRectF, surface: QColor) -> None:
        color_name, icon_name = STATUS_STYLE[ty.cast(str, self.stat.status)]
        color = _readable(THEMES.get_qt_color(color_name), surface, 3)
        size = round(title_rect.height())
        rect = QRect(round(title_rect.right()) - size, round(title_rect.top()), size, size)
        hp.make_qta_icon(icon_name, color=color.name()).paint(painter, rect)

    def _paint_value(
        self,
        painter: QPainter,
        rect: QRectF,
        value_font: QFont,
        unit_font: QFont,
        muted: QColor,
    ) -> None:
        """Paint the value, smaller when it would not fit, and the unit on the same baseline."""
        stat = self.stat
        text = stat.value_text()
        unit = "" if stat.is_missing else stat.unit
        unit_width = QFontMetricsF(unit_font).horizontalAdvance(unit) + 5 if unit else 0
        baseline = rect.top() + QFontMetricsF(value_font).ascent()
        available = rect.width() - unit_width
        font = _fitting_font(value_font, text, available)
        if QFontMetricsF(font).horizontalAdvance(text) > available and _is_number(stat.value):
            # a number with its last digits cut off would be read as another number
            text = _format_compact(float(stat.value))
            font = _fitting_font(value_font, text, available)
        metrics = QFontMetricsF(font)
        text = metrics.elidedText(text, Qt.TextElideMode.ElideRight, available)
        painter.setFont(font)
        painter.setPen(muted if stat.is_missing else THEMES.get_qt_color("text"))
        painter.drawText(QPointF(rect.left(), baseline), text)
        if unit:
            painter.setFont(unit_font)
            painter.setPen(muted)
            painter.drawText(QPointF(rect.left() + metrics.horizontalAdvance(text) + 5, baseline), unit)

    def _paint_change(self, painter: QPainter, rect: QRectF, font: QFont, surface: QColor, muted: QColor) -> float:
        """Paint the change against the reference and return the width it used."""
        change = self.stat.change()
        if change is None:
            return 0
        direction, text = change
        color = muted
        if direction and self.stat.better:
            improved = (direction > 0) == (self.stat.better == "higher")
            color = _readable(THEMES.get_qt_color("success" if improved else "error"), surface, 4.5)
        left = rect.left()
        if direction:
            size = 8.0
            tip, base = (-size / 2, size / 2) if direction > 0 else (size / 2, -size / 2)
            center = QPointF(left + size / 2, rect.center().y())
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            points = [QPointF(0, tip), QPointF(-size / 2, base), QPointF(size / 2, base)]
            painter.drawPolygon(QPolygonF([center + point for point in points]))
            left += size + 4

        # the words go first when there is no room, the number always stays
        metrics = QFontMetricsF(font)
        suffix = " as reference" if direction == 0 else " vs reference"
        trend_width = 50 if len(self._trend) else 0
        text_rect = QRectF(left, rect.top(), rect.right() - left, rect.height())
        painter.setPen(color)
        left += self._paint_text(painter, text_rect, text, font)
        if left + metrics.horizontalAdvance(suffix) + trend_width <= rect.right():
            painter.setPen(muted)
            text_rect.setLeft(left)
            left += self._paint_text(painter, text_rect.adjusted(0, 0, 1, 0), suffix, font)
        return left - rect.left() + 10

    def _paint_trend(self, painter: QPainter, rect: QRectF, surface: QColor) -> None:
        """Paint the sparkline with a dot on the last value."""
        if len(self._trend) == 0 or rect.width() < 24:
            return
        area = rect.adjusted(1, 3, -3, -2)
        color = _readable(THEMES.get_qt_color("info"), surface, 3)
        points = [QPointF(area.left() + x * area.width(), area.bottom() - y * area.height()) for x, y in self._trend]
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(color, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawPolyline(QPolygonF(points))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawEllipse(points[-1], 2.5, 2.5)

    # Interaction -----------------------------------------------------------------------------------------------------
    def enterEvent(self, event: ty.Any) -> None:
        """Highlight a selectable card."""
        self._hovered = self._selectable
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:
        """Remove the highlight."""
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Remember the press."""
        if not self._selectable or event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        self._pressed = True
        self._show_focus = False
        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        """Activate the card when the button is released over it."""
        if not self._pressed or event.button() != Qt.MouseButton.LeftButton:
            super().mouseReleaseEvent(event)
            return
        self._pressed = False
        self.update()
        if self.rect().contains(event.position().toPoint()):
            self.evt_activated.emit(self.stat.key)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Activate the card with Enter or Space."""
        keys = (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space)
        if self._selectable and event.key() in keys and not event.isAutoRepeat():
            self._show_focus = True
            self.evt_activated.emit(self.stat.key)
            return
        super().keyPressEvent(event)

    def focusInEvent(self, event: QFocusEvent) -> None:
        """Show the focus frame when focus arrives from the keyboard."""
        if event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason):
            self._show_focus = True
        self.update()
        super().focusInEvent(event)

    def focusOutEvent(self, event: QFocusEvent) -> None:
        """Remove the focus frame."""
        self.update()
        super().focusOutEvent(event)


class QtStatCards(QWidget):
    """Cards with key numbers that share the width and wrap when it gets narrow.

    Parameters
    ----------
    parent : QWidget, optional
        Parent widget.
    stats : iterable of Stat, optional
        Numbers to show.
    columns : int, optional
        Largest number of cards per row. By default, as many as fit, spread evenly over the rows.
    selectable : bool
        Select a card by click, Enter or Space. A second click clears the selection.
    """

    # key of the clicked card
    evt_clicked = Signal(object)
    # key of the selected card, or None
    evt_selection_changed = Signal(object)

    MIN_CARD_WIDTH = 150
    SPACING = 8

    def __init__(
        self,
        parent: QWidget | None = None,
        stats: Iterable[Stat] | None = None,
        columns: int | None = None,
        selectable: bool = False,
    ) -> None:
        super().__init__(parent)
        if columns is not None and columns < 1:
            raise ValueError("Use at least one column.")
        self._columns = columns
        self._selectable = selectable
        self._selected: Hashable | None = None
        self._cards: dict[Hashable, _StatCard] = {}
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        THEMES.evt_theme_changed.connect(self._on_theme_changed)
        self.set_stats(stats or ())

    # Stats -----------------------------------------------------------------------------------------------------------
    def set_stats(self, stats: Iterable[Stat]) -> None:
        """Replace all stats. Cards with a known key are updated in place and keep the selection."""
        new: dict[Hashable, Stat] = {}
        for stat in stats:
            if stat.key in new:
                raise ValueError(f"Stat keys must be unique, but '{stat.key}' is used more than once.")
            new[stat.key] = stat
        cards: dict[Hashable, _StatCard] = {}
        previous: _StatCard | None = None
        for key, stat in new.items():
            card = self._cards.pop(key, None)
            if card is None:
                card = _StatCard(self, stat, self._selectable)
                card.evt_activated.connect(self._on_activated)
            else:
                card.set_stat(stat)
            if previous is not None:
                self.setTabOrder(previous, card)
            cards[key] = previous = card
        for card in self._cards.values():
            card.hide()
            card.deleteLater()
        self._cards = cards
        self._relayout()
        for card in cards.values():
            card.show()
        if self._selected not in cards:
            self.set_selected(None)

    def update_stat(self, key: Hashable, **changes: ty.Any) -> None:
        """Change fields of one stat, for example ``update_stat("pixels", value=10, status="ok")``."""
        card = self._cards[key]
        card.set_stat(replace(card.stat, **changes))
        self._relayout()

    def stat(self, key: Hashable) -> Stat:
        """Return one stat."""
        return self._cards[key].stat

    def stats(self) -> list[Stat]:
        """Return all stats in display order."""
        return [card.stat for card in self._cards.values()]

    def clear(self) -> None:
        """Remove all cards."""
        self.set_stats(())

    # Selection -------------------------------------------------------------------------------------------------------
    @property
    def selected(self) -> Hashable | None:
        """Key of the selected card, or None."""
        return self._selected

    def set_selected(self, key: Hashable | None) -> None:
        """Select a card, or clear the selection with None."""
        if key is not None and key not in self._cards:
            raise KeyError(key)
        if key == self._selected:
            return
        self._selected = key
        for card_key, card in self._cards.items():
            card.set_selected(card_key == key)
        self.evt_selection_changed.emit(key)

    def _on_activated(self, key: Hashable) -> None:
        self.evt_clicked.emit(key)
        # a listener may have replaced the stats
        if key in self._cards:
            self.set_selected(None if key == self._selected else key)

    # Copy ------------------------------------------------------------------------------------------------------------
    def to_tsv(self) -> str:
        """Return all stats as tab separated text with unrounded values."""
        rows = [("Title", "Value", "Unit", "Reference", "Status")]
        for stat in self.stats():
            value = "" if stat.is_missing else str(stat.value)
            reference = "" if stat.reference is None else str(stat.reference)
            rows.append((stat.title, value, stat.unit, reference, stat.status or ""))
        return "\n".join("\t".join(" ".join(cell.split()) for cell in row) for row in rows)

    def copy_all(self) -> None:
        """Copy all stats as a table that can be pasted into a spreadsheet."""
        hp.copy_text_to_clipboard(self.to_tsv())

    def copy_value(self, key: Hashable) -> None:
        """Copy the unrounded value of one stat."""
        stat = self.stat(key)
        hp.copy_text_to_clipboard("" if stat.is_missing else str(stat.value))

    def make_menu(self, key: Hashable | None = None) -> QMenu:
        """Return the context menu for one card, or for the space between cards when ``key`` is None."""
        menu = hp.make_menu(self)
        if key is not None:
            missing = self.stat(key).is_missing
            hp.make_menu_item(menu, "Copy value", menu=menu, func=lambda: self.copy_value(key), disabled=missing)
        hp.make_menu_item(menu, "Copy all as table", menu=menu, func=self.copy_all, disabled=not self._cards)
        return menu

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        """Show the menu for the card under the pointer."""
        key = next((key for key, card in self._cards.items() if card.geometry().contains(event.pos())), None)
        hp.delete_menu_on_hide(self.make_menu(key)).popup(event.globalPos())

    # Layout ----------------------------------------------------------------------------------------------------------
    def _n_columns(self, width: int) -> int:
        n_cards = len(self._cards)
        fits = max(1, (width + self.SPACING) // (self.MIN_CARD_WIDTH + self.SPACING))
        if self._columns is not None and self._columns <= fits:
            return min(self._columns, n_cards)
        # fill the rows evenly, so that six cards become 3 + 3 and not 5 + 1
        n_rows = math.ceil(n_cards / min(fits, n_cards))
        return math.ceil(n_cards / n_rows)

    def _geometries(self, width: int) -> tuple[list[QRect], int]:
        """Return the rectangle of each card and the total height."""
        if not self._cards:
            return [], 0
        n_columns = self._n_columns(width)
        cards = list(self._cards.values())
        # cards end on whole pixels but together fill the width
        step = (width + self.SPACING) / n_columns
        lefts = [round(index * step) for index in range(n_columns + 1)]
        rects: list[QRect] = []
        top = 0
        for start in range(0, len(cards), n_columns):
            row = cards[start : start + n_columns]
            height = row[0].content_height(footer=any(card.has_footer() for card in row))
            rects.extend(
                QRect(lefts[index], top, lefts[index + 1] - lefts[index] - self.SPACING, height)
                for index in range(len(row))
            )
            top += height + self.SPACING
        return rects, top - self.SPACING

    def _relayout(self) -> None:
        self.updateGeometry()
        self._place_cards()

    def _place_cards(self) -> None:
        for card, rect in zip(self._cards.values(), self._geometries(self.width())[0], strict=True):
            card.setGeometry(rect)

    def resizeEvent(self, event: QResizeEvent) -> None:
        """Place the cards again."""
        super().resizeEvent(event)
        self._place_cards()

    def changeEvent(self, event: QEvent) -> None:
        """Measure again when the font changes."""
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange) and hasattr(self, "_cards"):
            self._relayout()

    def hasHeightForWidth(self) -> bool:
        """Cards wrap, so the height depends on the width."""
        return True

    def heightForWidth(self, width: int) -> int:
        """Height of all rows for a width."""
        return self._geometries(width)[1]

    def sizeHint(self) -> QSize:
        """All cards in one row, or in the requested number of columns."""
        n_columns = min(self._columns or len(self._cards), len(self._cards), 6)
        width = max(1, n_columns) * (self.MIN_CARD_WIDTH + 20 + self.SPACING) - self.SPACING
        return QSize(width, self.heightForWidth(width))

    def minimumSizeHint(self) -> QSize:
        """Room for one card."""
        height = max((card.content_height(card.has_footer()) for card in self._cards.values()), default=0)
        return QSize(self.MIN_CARD_WIDTH, height)

    def _on_theme_changed(self) -> None:
        for card in self._cards.values():
            card.update()

"""Interactive legend for segmentations, classifications and line series."""

# ruff: noqa: TRY003

from __future__ import annotations

import html
import typing as ty
from collections.abc import Hashable, Iterable
from dataclasses import dataclass, replace

import qtextra.helpers as hp
from qtextra.config import THEMES
from qtextra.utils.color import get_text_color
from qtpy.QtCore import QEvent, QObject, QPoint, QPointF, QRectF, QSize, Qt, QTimer, Signal
from qtpy.QtGui import (
    QColor,
    QContextMenuEvent,
    QFocusEvent,
    QFont,
    QFontMetricsF,
    QHelpEvent,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
)
from qtpy.QtWidgets import QApplication, QFrame, QMenu, QScrollArea, QSizePolicy, QToolTip, QWidget

__all__ = ("LegendItem", "QtLegend")

Marker = ty.Literal["square", "circle", "line"]
Orientation = ty.Literal["flow", "vertical"]

SEARCH_THRESHOLD = 12
# Wait this long for a second click before a click hides an entry, so that a double click never toggles first.
CLICK_DELAY_MS = 250


@dataclass(frozen=True)
class LegendItem:
    """One entry of a :class:`QtLegend`.

    Parameters
    ----------
    key : Hashable
        Unique identifier, for example the class value or the gid of a line.
    label : str
        Displayed name.
    color : str
        Colour name or hex string.
    count : int, optional
        Number shown after the label, for example pixels per class.
    visible : bool
        Whether the entry is shown in the plot.
    marker : {"square", "circle", "line"}
        Shape drawn in the entry colour.
    """

    key: Hashable
    label: str
    color: str
    count: int | None = None
    visible: bool = True
    marker: Marker = "square"

    def __post_init__(self) -> None:
        if self.key is None:
            raise ValueError("A legend entry needs a key other than None.")
        color = QColor(self.color)
        if not color.isValid():
            raise ValueError(f"'{self.color}' is not a valid colour.")
        if self.marker not in ty.get_args(Marker):
            raise ValueError(f"'{self.marker}' is not a valid marker, use one of {ty.get_args(Marker)}.")
        object.__setattr__(self, "color", color.name())


class _Colors(ty.NamedTuple):
    """Colours used to paint the entries."""

    text: QColor
    muted: QColor
    hover: QColor
    focus: QColor


def _with_alpha(color: QColor, alpha: float) -> QColor:
    out = QColor(color)
    out.setAlphaF(alpha)
    return out


def _make_colors(text: QColor, background: QColor) -> _Colors:
    weight = 0.72
    muted = QColor.fromRgbF(
        weight * text.redF() + (1 - weight) * background.redF(),
        weight * text.greenF() + (1 - weight) * background.greenF(),
        weight * text.blueF() + (1 - weight) * background.blueF(),
    )
    return _Colors(text, muted, _with_alpha(THEMES.get_qt_color("highlight"), 0.25), THEMES.get_qt_color("info"))


class _LegendCanvas(QWidget):
    """Paints every entry of the legend and turns mouse and key events into legend operations."""

    PADDING = 6
    GAP = 6
    MARKER_SIZE = 14
    LINE_WIDTH = 18
    SPACING = 2
    MAX_HINT_WIDTH: ty.ClassVar[dict[str, int]] = {"flow": 480, "vertical": 320}

    def __init__(self, legend: QtLegend) -> None:
        super().__init__(legend)
        self._legend = legend
        self._cells: dict[int, tuple[dict[Hashable, QRectF], int]] = {}
        self._marker_width = self.MARKER_SIZE
        self._hovered: Hashable | None = None
        self._focused: Hashable | None = None
        self._pressed: Hashable | None = None
        self._pending: Hashable | None = None
        self._show_focus = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(min(CLICK_DELAY_MS, QApplication.doubleClickInterval()))
        self._timer.timeout.connect(self.commit_click)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.setAccessibleName("Legend")

    # Geometry --------------------------------------------------------------------------------------------------------
    def reset(self) -> None:
        """Forget the interaction state and measure again after the listed entries changed."""
        self._timer.stop()
        self._pending = self._pressed = None
        self.set_hovered(None)
        self.relayout()

    def relayout(self) -> None:
        """Measure again after an entry changed."""
        self._cells.clear()
        # the same width for all entries, so that labels line up
        has_line = any(item.marker == "line" for item in self._legend.items())
        self._marker_width = self.LINE_WIDTH if has_line else self.MARKER_SIZE
        keys = self._legend.listed_keys()
        if self._focused not in keys:
            self._focused = keys[0] if keys else None
        self._describe_focus()
        self.updateGeometry()
        self.update()

    def item_width(self, item: LegendItem) -> float:
        """Width needed to paint an entry without eliding its label."""
        metrics = QFontMetricsF(self.font())
        width = 2 * self.PADDING + self._marker_width + self.GAP + metrics.horizontalAdvance(item.label) + 1
        count = self._legend.count_text(item)
        return width + (self.GAP + metrics.horizontalAdvance(count) + 1 if count else 0)

    def row_height(self) -> int:
        """Height of an entry."""
        return round(max(self.MARKER_SIZE, QFontMetricsF(self.font()).height())) + 8

    def arrange(self, items: Iterable[LegendItem], width: int) -> tuple[dict[Hashable, QRectF], int]:
        """Return the rectangle of each entry and the height of all of them."""
        row = self.row_height()
        cells: dict[Hashable, QRectF] = {}
        x, y = 0.0, 0.0
        for item in items:
            if self._legend.orientation == "vertical":
                y = len(cells) * (row + self.SPACING)
                cells[item.key] = QRectF(0, y, width, row)
                continue
            item_width = min(self.item_width(item), width)
            if x > 0 and x + item_width > width:
                x, y = 0.0, y + row + self.SPACING
            cells[item.key] = QRectF(x, y, item_width, row)
            x += item_width + self.SPACING
        # an empty legend still needs one row for its message
        return cells, int(y) + row

    def cells(self, width: int | None = None) -> tuple[dict[Hashable, QRectF], int]:
        """Return the geometry of the listed entries for a width."""
        width = self.width() if width is None else width
        if width not in self._cells:
            self.ensurePolished()
            if len(self._cells) > 8:
                self._cells.clear()
            self._cells[width] = self.arrange(self._legend.listed_items(), width)
        return self._cells[width]

    def hint_width(self, items: list[LegendItem], limit: float) -> int:
        """Width to show the entries in one row or one column, up to a limit."""
        self.ensurePolished()
        widths = [self.item_width(item) for item in items] or [160]
        flow = self._legend.orientation == "flow"
        natural = sum(widths) + self.SPACING * (len(widths) - 1) if flow else max(widths)
        return int(min(natural, limit)) + 1

    def sizeHint(self) -> QSize:
        """Size of all entries at their natural width."""
        width = self.hint_width(self._legend.items(), self.MAX_HINT_WIDTH[self._legend.orientation])
        return QSize(width, self.heightForWidth(width))

    def minimumSizeHint(self) -> QSize:
        """Smallest useful size."""
        return QSize(80, self.row_height())

    def hasHeightForWidth(self) -> bool:
        """Entries wrap, so the height depends on the width."""
        return True

    def heightForWidth(self, width: int) -> int:
        """Height of all entries for a width."""
        return self.cells(width)[1]

    def key_at(self, pos: QPointF) -> Hashable | None:
        """Key of the entry under a position."""
        return next((key for key, rect in self.cells()[0].items() if rect.contains(pos)), None)

    def changeEvent(self, event: QEvent) -> None:
        """Measure again when the font changes."""
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._cells.clear()
            self.updateGeometry()

    # Painting --------------------------------------------------------------------------------------------------------
    def paintEvent(self, event: QPaintEvent) -> None:
        """Paint the entries inside the exposed area."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        colors = _make_colors(THEMES.get_qt_color("text"), THEMES.get_qt_color("background"))
        if not self.isEnabled():
            painter.setOpacity(0.5)
        cells, _ = self.cells()
        if not cells:
            painter.setPen(colors.muted)
            message = "No entry matches the search." if self._legend.items() else "No entries to show."
            rect = QRectF(self.PADDING, 0, self.width() - 2 * self.PADDING, self.row_height())
            painter.drawText(rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, message)
            return
        exposed = QRectF(event.rect())
        for key, rect in cells.items():
            if not rect.intersects(exposed):
                continue
            if self.isEnabled() and key in (self._hovered, self._pending):
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(colors.hover)
                painter.drawRoundedRect(rect, 4, 4)
            self.paint_item(painter, self._legend.item(key), rect, colors)
            if self._show_focus and self.hasFocus() and key == self._focused:
                painter.setPen(QPen(colors.focus, 1.5))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 4, 4)

    def paint_item(self, painter: QPainter, item: LegendItem, rect: QRectF, colors: _Colors) -> None:
        """Paint the marker, the label and the count of one entry."""
        marker_width = self._marker_width
        marker_rect = QRectF(rect.left() + self.PADDING, rect.top(), marker_width, rect.height())
        self._paint_marker(painter, item, marker_rect, colors)
        metrics = QFontMetricsF(self.font())
        count = self._legend.count_text(item)
        count_width = metrics.horizontalAdvance(count) + 1 if count else 0
        text_rect = rect.adjusted(self.PADDING + marker_width + self.GAP, 0, -self.PADDING, 0)
        label_width = text_rect.width() - (count_width + self.GAP if count else 0)
        painter.setFont(self.font())
        painter.setPen(colors.text if item.visible else colors.muted)
        painter.drawText(
            QRectF(text_rect.left(), rect.top(), label_width, rect.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextSingleLine,
            metrics.elidedText(item.label, Qt.TextElideMode.ElideRight, label_width),
        )
        if count:
            painter.setPen(colors.muted)
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, count)

    def _paint_marker(self, painter: QPainter, item: LegendItem, area: QRectF, colors: _Colors) -> None:
        """Paint a filled marker for a visible entry and a hollow one for a hidden entry."""
        size = QRectF(0, 0, self.MARKER_SIZE, self.MARKER_SIZE)
        if item.marker == "line":
            size = QRectF(0, 0, self.LINE_WIDTH, 4 if item.visible else 6)
        size.moveCenter(area.center())
        radius = {"square": 3.0, "circle": size.height() / 2, "line": size.height() / 2}[item.marker]
        # the hairline keeps white or pale markers visible on the background
        hairline = QPen(_with_alpha(colors.text, 0.35), 1)
        painter.setPen(hairline)
        painter.setBrush(QColor(item.color) if item.visible else Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(size.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
        if not item.visible:
            ring = 1.5 if item.marker == "line" else 2.0
            inset = ring / 2 + (0.5 if item.marker == "line" else 1)
            painter.setPen(QPen(QColor(item.color), ring))
            painter.drawRoundedRect(
                size.adjusted(inset, inset, -inset, -inset),
                max(radius - 1, 1),
                max(radius - 1, 1),
            )

    # Mouse -----------------------------------------------------------------------------------------------------------
    def set_hovered(self, key: Hashable | None) -> None:
        """Set the entry under the pointer and tell listeners about it."""
        if key == self._hovered:
            return
        self._hovered = key
        self.setCursor(Qt.CursorShape.ArrowCursor if key is None else Qt.CursorShape.PointingHandCursor)
        self.update()
        self._legend.evt_hovered.emit(key)

    def commit_click(self) -> None:
        """Toggle the entry of a click that is waiting for a possible second click."""
        self._timer.stop()
        key, self._pending = self._pending, None
        if key is not None:
            self._legend.set_visible(key, not self._legend.item(key).visible)
            self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Remember the pressed entry."""
        self.commit_click()
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        self._pressed = self.key_at(event.position())
        self._show_focus = False
        if self._pressed is not None:
            self._set_focused(self._pressed)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        """Show only the entry on Alt+click, otherwise toggle it once a second click can be ruled out."""
        if event.button() != Qt.MouseButton.LeftButton:
            super().mouseReleaseEvent(event)
            return
        key, self._pressed = self._pressed, None
        if key is None or key != self.key_at(event.position()):
            return
        if event.modifiers() & Qt.KeyboardModifier.AltModifier:
            self._legend.solo(key)
            return
        self._pending = key
        self._timer.start()
        self.update()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        """Show only the clicked entry."""
        key = self.key_at(event.position())
        if event.button() != Qt.MouseButton.LeftButton or key is None or key != self._pending:
            self.mousePressEvent(event)
            return
        self._timer.stop()
        self._pending = None
        self._legend.solo(key)
        self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        """Track the entry under the pointer."""
        self.set_hovered(self.key_at(event.position()))

    def leaveEvent(self, event: QEvent) -> None:
        """Forget the hovered entry."""
        self.set_hovered(None)
        super().leaveEvent(event)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        """Show the menu for the entry under the pointer, or for the focused entry when opened by key."""
        self.commit_click()
        pos = event.globalPos()
        if event.reason() == QContextMenuEvent.Reason.Keyboard:
            key = self._focused
            rect = self.cells()[0].get(key)
            pos = self.mapToGlobal(rect.bottomLeft().toPoint() if rect else QPoint(0, 0))
        else:
            key = self.key_at(QPointF(event.pos()))
        hp.delete_menu_on_hide(self._legend.make_menu(key)).popup(pos)

    def event(self, event: QEvent) -> bool:
        """Show the full label and what a click does as a tooltip."""
        if event.type() == QEvent.Type.ToolTip:
            help_event = ty.cast(QHelpEvent, event)
            key = self.key_at(QPointF(help_event.pos()))
            if key is None:
                QToolTip.hideText()
            else:
                QToolTip.showText(help_event.globalPos(), self.tooltip(key), self, self.cells()[0][key].toRect())
            return True
        return super().event(event)

    def tooltip(self, key: Hashable) -> str:
        """Tooltip of an entry."""
        item = self._legend.item(key)
        count = "" if item.count is None else f": {item.count:,}"
        action = "Click to hide it." if item.visible else "Hidden. Click to show it."
        return f"<b>{html.escape(item.label)}</b>{count}<br>{action}<br>Double click or Alt+click to show only this."

    # Keyboard --------------------------------------------------------------------------------------------------------
    def _set_focused(self, key: Hashable) -> None:
        self._focused = key
        self._describe_focus()
        self.update()

    def _describe_focus(self) -> None:
        if self._focused is None:
            self.setAccessibleDescription("")
            return
        item = self._legend.item(self._focused)
        count = "" if item.count is None else f", {item.count:,}"
        self.setAccessibleDescription(f"{item.label}{count}, {'visible' if item.visible else 'hidden'}")

    def _next_key(self, pressed: int) -> Hashable | None:
        """Return the entry an arrow key leads to from the focused one."""
        cells, _ = self.cells()
        keys = list(cells)
        index = keys.index(self._focused)
        rect = cells[self._focused]
        if pressed == Qt.Key.Key_Home:
            return keys[0]
        if pressed == Qt.Key.Key_End:
            return keys[-1]
        if pressed in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            index += 1 if pressed == Qt.Key.Key_Right else -1
            return keys[min(max(index, 0), len(keys) - 1)]
        step = (rect.height() + self.SPACING) * (1 if pressed == Qt.Key.Key_Down else -1)
        row = [key for key in keys if abs(cells[key].top() - rect.top() - step) < 1]
        return min(row, key=lambda key: abs(cells[key].center().x() - rect.center().x()), default=self._focused)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Move with the arrow keys, toggle with Space, and show only the focused entry with Enter."""
        moves = (
            Qt.Key.Key_Left,
            Qt.Key.Key_Right,
            Qt.Key.Key_Up,
            Qt.Key.Key_Down,
            Qt.Key.Key_Home,
            Qt.Key.Key_End,
        )
        actions = (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter)
        pressed = event.key()
        if self._focused is None or pressed not in (*moves, *actions):
            super().keyPressEvent(event)
            return
        self.commit_click()
        self._show_focus = True
        if pressed in moves:
            self._set_focused(self._next_key(pressed))
            self._legend.ensure_visible(self.cells()[0][self._focused])
        elif pressed == Qt.Key.Key_Space:
            self._legend.set_visible(self._focused, not self._legend.item(self._focused).visible)
        else:
            self._legend.solo(self._focused)
        self.update()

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

    def refresh(self) -> None:
        """Repaint after a change that keeps the geometry."""
        self._describe_focus()
        self.update()


class _LegendScrollArea(QScrollArea):
    """Scroll area that asks for the full height of a wrapping legend and scrolls only when it gets less."""

    VISIBLE_ROWS = 12

    def __init__(self, legend: QtLegend, canvas: _LegendCanvas) -> None:
        super().__init__(legend)
        self._canvas = canvas
        self._flow = legend.orientation == "flow"
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWidgetResizable(True)
        self.setWidget(canvas)
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(self._flow)
        self.setSizePolicy(policy)

    def _frame(self) -> QSize:
        return self.size() - self.maximumViewportSize()

    def hasHeightForWidth(self) -> bool:
        """Only a wrapping legend has a height that depends on the width."""
        return self._flow

    def heightForWidth(self, width: int) -> int:
        """Height that shows all entries without a scroll bar."""
        if not self._flow:
            return -1
        return self._canvas.heightForWidth(width - self._frame().width()) + self._frame().height()

    def sizeHint(self) -> QSize:
        """Size of all entries, up to a dozen rows for the vertical list."""
        hint = self._canvas.sizeHint() + self._frame()
        if self._flow:
            return hint
        hint.setWidth(hint.width() + self.verticalScrollBar().sizeHint().width())
        limit = self.VISIBLE_ROWS * (self._canvas.row_height() + self._canvas.SPACING)
        return hint.boundedTo(QSize(hint.width(), limit))

    def minimumSizeHint(self) -> QSize:
        """Room for one entry."""
        return self._canvas.minimumSizeHint() + self._frame()


class QtLegend(QWidget):
    """Legend whose entries show, hide and highlight parts of a plot.

    Click an entry to show or hide it. Double click it, or Alt+click it, to show only that entry, and do it again to
    bring back what was visible before.

    Parameters
    ----------
    parent : QWidget, optional
        Parent widget.
    items : iterable of LegendItem, optional
        Entries to show.
    orientation : {"flow", "vertical"}
        Wrap entries over the available width, or list them in one scrolling column.
    title : str
        Text above the entries.
    show_counts : bool
        Show the count of each entry.
    colors_editable : bool
        Offer "Change colour..." in the context menu.
    searchable : bool or "auto"
        Show a search box. ``"auto"`` shows it for more than 12 entries.
    """

    # visibility of every entry, emitted once per operation
    evt_visibility_changed = Signal(object)
    # key and new hex colour
    evt_color_changed = Signal(object, str)
    # key of the entry under the pointer, or None
    evt_hovered = Signal(object)

    def __init__(
        self,
        parent: QWidget | None = None,
        items: Iterable[LegendItem] | None = None,
        orientation: Orientation = "flow",
        title: str = "",
        show_counts: bool = True,
        colors_editable: bool = False,
        searchable: bool | ty.Literal["auto"] = "auto",
    ) -> None:
        super().__init__(parent)
        if orientation not in ty.get_args(Orientation):
            raise ValueError(f"'{orientation}' is not a valid orientation, use one of {ty.get_args(Orientation)}.")
        self.orientation = orientation
        self.title = title
        self.show_counts = show_counts
        self.colors_editable = colors_editable
        self.searchable = searchable
        self._items: dict[Hashable, LegendItem] = {}
        self._before_solo: dict[Hashable, bool] | None = None
        # paint the theme background so that the legend stays readable on top of a plot
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        self._title_label = hp.make_label(self, title, bold=True, hide=not title)
        self._search = hp.make_line_edit(self, placeholder="Search entries...", func_changed=self._on_search, hide=True)
        self._search.setAccessibleName("Search legend entries")
        self._search.installEventFilter(self)
        self._canvas = _LegendCanvas(self)
        self._scroll = _LegendScrollArea(self, self._canvas)
        self.setFocusProxy(self._canvas)
        hp.make_v_layout(
            self._title_label,
            self._search,
            self._scroll,
            spacing=4,
            margin=4,
            stretch_id=2,
            parent=self,
        )
        THEMES.evt_theme_changed.connect(self._on_theme_changed)
        self.set_items(items or ())

    # Items -----------------------------------------------------------------------------------------------------------
    def set_items(self, items: Iterable[LegendItem]) -> None:
        """Replace all entries without emitting ``evt_visibility_changed``."""
        new: dict[Hashable, LegendItem] = {}
        for item in items:
            if item.key in new:
                raise ValueError(f"Legend keys must be unique, but '{item.key}' is used more than once.")
            new[item.key] = item
        self._items = new
        self._before_solo = None
        searchable = len(new) > SEARCH_THRESHOLD if self.searchable == "auto" else self.searchable
        self._search.setVisible(searchable)
        if not searchable:
            with hp.qt_signals_blocked(self._search):
                self._search.clear()
        self._canvas.reset()
        self._scroll.updateGeometry()

    def items(self) -> list[LegendItem]:
        """Return all entries in display order."""
        return list(self._items.values())

    def item(self, key: Hashable) -> LegendItem:
        """Return one entry."""
        return self._items[key]

    def listed_items(self) -> list[LegendItem]:
        """Return the entries that match the search."""
        text = self._search.text().strip().casefold()
        return [item for item in self._items.values() if text in item.label.casefold()]

    def listed_keys(self) -> list[Hashable]:
        """Return the keys of the entries that match the search."""
        return [item.key for item in self.listed_items()]

    def update_item(self, key: Hashable, **changes: ty.Any) -> None:
        """Change the label, colour, count, marker or visibility of one entry."""
        old = self._items[key]
        new = replace(old, **changes)
        if new == old:
            return
        # visibility goes through the common path, which emits it
        self._items[key] = replace(new, visible=old.visible)
        if (new.label, new.count, new.marker) != (old.label, old.count, old.marker):
            self._canvas.relayout()
            self._scroll.updateGeometry()
        self._canvas.refresh()
        if new.color != old.color:
            self.evt_color_changed.emit(key, new.color)
        self.set_visible(key, new.visible)

    def set_color(self, key: Hashable, color: str) -> None:
        """Change the colour of one entry."""
        self.update_item(key, color=color)

    def count_text(self, item: LegendItem) -> str:
        """Return the displayed count of an entry."""
        return f"{item.count:,}" if self.show_counts and item.count is not None else ""

    # Visibility ------------------------------------------------------------------------------------------------------
    def visibility(self) -> dict[Hashable, bool]:
        """Return the visibility of every entry."""
        return {key: item.visible for key, item in self._items.items()}

    def visible_keys(self) -> list[Hashable]:
        """Return the keys of the visible entries."""
        return [key for key, item in self._items.items() if item.visible]

    def set_visible(self, key: Hashable, visible: bool) -> None:
        """Show or hide one entry."""
        if key not in self._items:
            raise KeyError(key)
        self._set_visibility({**self.visibility(), key: bool(visible)})

    def solo(self, key: Hashable) -> None:
        """Show only one entry, or bring back the earlier visibility when it is already the only one."""
        if key not in self._items:
            raise KeyError(key)
        if self.visible_keys() == [key]:
            before = self._before_solo or {}
            self._set_visibility({other: before.get(other, True) for other in self._items})
            return
        before = self._before_solo or self.visibility()
        self._set_visibility({other: other == key for other in self._items}, before_solo=before)

    def show_all(self) -> None:
        """Show all entries."""
        self._set_visibility(dict.fromkeys(self._items, True))

    def hide_all(self) -> None:
        """Hide all entries."""
        self._set_visibility(dict.fromkeys(self._items, False))

    def invert(self) -> None:
        """Show the hidden entries and hide the visible ones."""
        self._set_visibility({key: not item.visible for key, item in self._items.items()})

    def _set_visibility(
        self,
        visibility: dict[Hashable, bool],
        before_solo: dict[Hashable, bool] | None = None,
    ) -> None:
        if visibility == self.visibility():
            return
        self._before_solo = before_solo
        self._items = {key: replace(item, visible=visibility[key]) for key, item in self._items.items()}
        self._canvas.refresh()
        self.evt_visibility_changed.emit(visibility)

    # Image -----------------------------------------------------------------------------------------------------------
    def to_image(self, background: str | None = None, scale: float = 2, include_hidden: bool = False) -> QImage:
        """Draw the whole legend, including the part that is scrolled out of view.

        Parameters
        ----------
        background : str, optional
            Background colour, by default the one of the theme. The text switches between dark and light to stay
            readable. Use ``"transparent"`` for no background.
        scale : float
            Pixels per screen unit.
        include_hidden : bool
            Draw the hidden entries too.
        """
        theme_background, text = THEMES.get_qt_color("background"), THEMES.get_qt_color("text")
        fill = theme_background if background is None else QColor(background)
        if not fill.isValid():
            raise ValueError(f"'{background}' is not a valid colour.")
        if background is not None and fill.alpha() == 255:
            text = get_text_color(fill)
        colors = _make_colors(text, fill if fill.alpha() == 255 else theme_background)

        canvas = self._canvas
        items = [item for item in self._items.values() if item.visible or include_hidden]
        limit = float("inf")
        if self.orientation == "flow":
            limit = canvas.width() if self.isVisible() else canvas.MAX_HINT_WIDTH["flow"]
        cells, height = canvas.arrange(items, canvas.hint_width(items, limit)) if items else ({}, 0)
        width = max((rect.right() for rect in cells.values()), default=0)

        margin = 8
        title_font = QFont(canvas.font())
        title_font.setBold(True)
        title_height = 0
        if self.title:
            metrics = QFontMetricsF(title_font)
            title_height = round(metrics.height()) + 4
            width = max(width, metrics.horizontalAdvance(self.title) + canvas.PADDING + 1)
        size = QSize(int(width) + 1 + 2 * margin, height + title_height + 2 * margin)

        image = QImage(size * scale, QImage.Format.Format_ARGB32_Premultiplied)
        image.setDevicePixelRatio(scale)
        image.fill(fill)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(margin, margin)
        if self.title:
            painter.setFont(title_font)
            painter.setPen(colors.text)
            painter.drawText(
                QRectF(canvas.PADDING, 0, width, title_height),
                Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft,
                self.title,
            )
        painter.translate(0, title_height)
        for item in items:
            canvas.paint_item(painter, item, cells[item.key], colors)
        painter.end()
        return image

    def copy_to_clipboard(self) -> None:
        """Copy the legend as an image."""
        hp.copy_image_to_clipboard(self.to_image())

    # Internals -------------------------------------------------------------------------------------------------------
    def make_menu(self, key: Hashable | None = None) -> QMenu:
        """Return the context menu for one entry, or for the empty area when ``key`` is None."""
        menu = hp.make_menu(self)
        visible = self.visible_keys()
        if key is not None:
            alone = visible == [key]
            title = "Show earlier entries again" if alone else "Show only this"
            hp.make_menu_item(menu, title, menu=menu, func=lambda: self.solo(key))
        hp.make_menu_item(menu, "Show all", menu=menu, func=self.show_all, disabled=len(visible) == len(self._items))
        hp.make_menu_item(menu, "Hide all", menu=menu, func=self.hide_all, disabled=not visible)
        hp.make_menu_item(menu, "Invert", menu=menu, func=self.invert, disabled=not self._items)
        menu.addSeparator()
        if key is not None and self.colors_editable:
            hp.make_menu_item(menu, "Change colour...", menu=menu, func=lambda: self._pick_color(key))
        hp.make_menu_item(menu, "Copy as image", menu=menu, func=self.copy_to_clipboard, disabled=not visible)
        return menu

    def ensure_visible(self, rect: QRectF) -> None:
        """Scroll to an entry."""
        center = rect.center().toPoint()
        self._scroll.ensureVisible(center.x(), center.y(), 0, round(rect.height() / 2))

    def _pick_color(self, key: Hashable) -> None:
        color = hp.get_color(self, self._items[key].color)
        if color is not None and key in self._items:
            self.set_color(key, color)

    def _on_search(self, _text: str) -> None:
        self._canvas.reset()
        self._scroll.updateGeometry()

    def _on_theme_changed(self) -> None:
        self._canvas.update()

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        """Leave the search box with Enter or Down and clear it with Escape."""
        if event.type() == QEvent.Type.KeyPress and obj is self._search:
            pressed = ty.cast(QKeyEvent, event).key()
            if pressed in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Down):
                self._canvas.setFocus(Qt.FocusReason.TabFocusReason)
                return True
            if pressed == Qt.Key.Key_Escape and self._search.text():
                self._search.clear()
                return True
        return super().eventFilter(obj, event)

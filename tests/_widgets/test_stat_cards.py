"""Tests for the stat cards."""

from __future__ import annotations

import typing as ty

import numpy as np
import pytest
from qtextra.config import THEMES
from qtpy.QtCore import Qt
from qtpy.QtGui import QColor
from qtpy.QtWidgets import QApplication, QVBoxLayout, QWidget

from qtextraplot._widgets.stat_cards import QtStatCards, Stat, _luminance, _readable, _trend_points


def make_stats(n: int = 6) -> list[Stat]:
    return [Stat(f"k{i}", f"Title {i}", 1000 * i) for i in range(n)]


@pytest.fixture
def make_cards(qtbot):
    def _make(stats=None, width: int = 1000, **kwargs: ty.Any) -> QtStatCards:
        cards = QtStatCards(None, make_stats() if stats is None else stats, **kwargs)
        qtbot.addWidget(cards)
        cards.resize(width, 200)
        cards.show()
        qtbot.waitExposed(cards)
        return cards

    return _make


def record(signal) -> list[ty.Any]:
    received: list[ty.Any] = []
    signal.connect(received.append)
    return received


def rows(cards: QtStatCards) -> list[list[QWidget]]:
    grouped: dict[int, list[QWidget]] = {}
    for card in cards._cards.values():
        grouped.setdefault(card.y(), []).append(card)
    return list(grouped.values())


@pytest.mark.parametrize(
    ("value", "spec", "expected"),
    [
        (128640, None, "128,640"),
        (np.int64(1234), None, "1,234"),
        (-1234567.8, None, "-1,234,568"),
        (14.2, None, "14.2"),
        (3.14159, None, "3.142"),
        (np.float32(0.5), None, "0.5"),
        (0.0, None, "0"),
        (0.0000123456, None, "1.23e-05"),
        (999.96, None, "1000"),
        (float("inf"), None, "inf"),
        (True, None, "True"),
        ("positive", None, "positive"),
        ("positive", ",.2f", "positive"),
        (1234.5, ",.2f", "1,234.50"),
        (12.0, "d", "12"),
        (0.25, lambda value: f"{value:.0%}", "25%"),
        (1234567, "compact", "1.23 M"),
        (999, "compact", "999"),
        (999950, "compact", "1 M"),
        (-45600, "compact", "-45.6 k"),
        (3e18, "compact", "3,000,000 T"),
        (None, None, "-"),
        (float("nan"), "compact", "-"),
    ],
)
def test_value_text(value, spec, expected):
    assert Stat("a", "A", value, format=spec).value_text() == expected


@pytest.mark.parametrize(
    ("value", "reference", "expected"),
    [
        (104.2, 100, (1, "+4.2%")),
        (1.8, 2.6, (-1, "-30.8%")),
        (300, 100, (1, "+200%")),
        (-5, -10, (1, "+50.0%")),
        (100.0001, 100, (1, "<0.1%")),
        (5, 5, (0, "Same")),
        (3, 0, (1, "+3 ppm")),
        (-3.5, 0, (-1, "-3.5 ppm")),
        (0, 0, (0, "Same")),
        (5, None, None),
        (5, float("nan"), None),
        (float("inf"), 5, None),
        (None, 5, None),
        ("text", 5, None),
    ],
)
def test_change(value, reference, expected):
    assert Stat("a", "A", value, "ppm", reference=reference).change() == expected


def test_change_with_integer_format():
    assert Stat("a", "A", 7, reference=0.0, format=",d").change() == (1, "+7")


def test_stat_is_validated():
    with pytest.raises(ValueError, match="better"):
        Stat("a", "A", better="up")
    with pytest.raises(ValueError, match="status"):
        Stat("a", "A", status="fine")
    with pytest.raises(ValueError, match="None"):
        Stat(None, "A")


def test_trend_points():
    points = _trend_points([1, np.nan, 3, np.inf, 5])
    np.testing.assert_allclose(points, [[0, 0], [0.5, 0.5], [1, 1]])
    np.testing.assert_allclose(_trend_points([2, 2]), [[0, 0.5], [1, 0.5]])
    assert len(_trend_points(None)) == len(_trend_points([])) == len(_trend_points([np.nan])) == 0
    assert len(_trend_points([1])) == 1
    long = _trend_points(np.arange(10_000))
    assert len(long) == 200
    assert (long[0, 1], long[-1, 1]) == (0, 1)


def test_colours_are_readable():
    for background in (QColor("white"), QColor("#eae5e2"), THEMES.get_qt_color("background")):
        for name in ("success", "error", "warning"):
            color = _readable(THEMES.get_qt_color(name), background, 3)
            dark, light = sorted((_luminance(color), _luminance(background)))
            assert (light + 0.05) / (dark + 0.05) >= 3


def test_cards_share_the_width_and_wrap_evenly(make_cards):
    cards = make_cards()
    assert [len(row) for row in rows(cards)] == [6]
    widths = [card.width() for card in rows(cards)[0]]
    assert max(widths) - min(widths) <= 1
    assert list(cards._cards.values())[-1].geometry().right() == cards.rect().right()
    cards.resize(850, 300)
    assert [len(row) for row in rows(cards)] == [3, 3]
    cards.resize(420, 400)
    assert [len(row) for row in rows(cards)] == [2, 2, 2]
    cards.resize(100, 800)
    assert [len(row) for row in rows(cards)] == [1] * 6


def test_columns_limit(make_cards):
    cards = make_cards(columns=4)
    assert [len(row) for row in rows(cards)] == [4, 2]
    with pytest.raises(ValueError, match="column"):
        QtStatCards(None, columns=0)


def test_cards_in_a_row_are_equally_high(make_cards):
    stats = [Stat("a", "A", 1), Stat("b", "B", 2, reference=1), Stat("c", "C", 3), Stat("d", "D", 4)]
    cards = make_cards(stats, columns=2)
    first, second = rows(cards)
    assert first[0].height() == first[1].height() > second[0].height() == second[1].height()


def test_height_follows_the_width_in_a_layout(qtbot):
    window = QWidget()
    qtbot.addWidget(window)
    cards = QtStatCards(window, make_stats())
    layout = QVBoxLayout(window)
    layout.addWidget(cards)
    layout.addStretch(1)
    heights = []
    for width in (1200, 420):
        window.resize(width, 700)
        window.show()
        QApplication.processEvents()
        heights.append(cards.height())
        assert cards.height() == cards.heightForWidth(cards.width())
        assert max(card.geometry().bottom() for card in cards._cards.values()) == cards.rect().bottom()
    assert heights[1] > 2 * heights[0]


def test_click_selects_and_deselects(qtbot, make_cards):
    cards = make_cards(selectable=True)
    clicked, selected = record(cards.evt_clicked), record(cards.evt_selection_changed)
    qtbot.mouseClick(cards._cards["k1"], Qt.MouseButton.LeftButton)
    qtbot.mouseClick(cards._cards["k2"], Qt.MouseButton.LeftButton)
    assert cards.selected == "k2"
    qtbot.mouseClick(cards._cards["k2"], Qt.MouseButton.LeftButton)
    assert cards.selected is None
    assert clicked == ["k1", "k2", "k2"]
    assert selected == ["k1", "k2", None]


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Space])
def test_keyboard_selects(qtbot, make_cards, key):
    cards = make_cards(selectable=True)
    selected = record(cards.evt_selection_changed)
    qtbot.keyClick(cards._cards["k3"], key)
    assert selected == ["k3"]


def test_cards_are_inert_by_default(qtbot, make_cards):
    cards = make_cards()
    clicked = record(cards.evt_clicked)
    qtbot.mouseClick(cards._cards["k1"], Qt.MouseButton.LeftButton)
    qtbot.keyClick(cards._cards["k1"], Qt.Key.Key_Return)
    assert clicked == []
    assert cards._cards["k1"].focusPolicy() == Qt.FocusPolicy.NoFocus


def test_set_selected_emits_on_change_only(make_cards):
    cards = make_cards(selectable=True)
    selected = record(cards.evt_selection_changed)
    cards.set_selected("k1")
    cards.set_selected("k1")
    assert selected == ["k1"]
    with pytest.raises(KeyError):
        cards.set_selected("missing")


def test_update_stat_keeps_the_card(make_cards):
    cards = make_cards()
    card = cards._cards["k1"]
    height = cards.heightForWidth(1000)
    cards.update_stat("k1", value=5, reference=4, status="ok")
    assert cards._cards["k1"] is card
    assert cards.stat("k1") == Stat("k1", "Title 1", 5, reference=4, status="ok")
    assert card.accessibleName() == "Title 1: 5. Status: ok"
    assert cards.heightForWidth(1000) > height
    assert card.height() == cards.heightForWidth(1000)
    with pytest.raises(KeyError):
        cards.update_stat("missing", value=1)
    with pytest.raises(TypeError):
        cards.update_stat("k1", unknown=1)


def test_set_stats_reuses_cards_and_drops_a_removed_selection(make_cards):
    cards = make_cards(selectable=True)
    cards.set_selected("k1")
    selected = record(cards.evt_selection_changed)
    card = cards._cards["k1"]
    cards.set_stats(reversed(make_stats(3)))
    assert cards._cards["k1"] is card
    assert [stat.key for stat in cards.stats()] == ["k2", "k1", "k0"]
    assert cards.selected == "k1"
    assert selected == []
    cards.clear()
    assert selected == [None]
    assert cards.stats() == []
    assert cards.heightForWidth(500) == 0
    with pytest.raises(ValueError, match="unique"):
        cards.set_stats([Stat("a", "A"), Stat("a", "B")])


def test_listener_can_replace_the_stats(qtbot, make_cards):
    cards = make_cards(selectable=True)
    cards.evt_clicked.connect(lambda _: cards.clear())
    qtbot.mouseClick(cards._cards["k1"], Qt.MouseButton.LeftButton)
    assert cards.selected is None


def test_copy(make_cards, monkeypatch):
    copied: list[str] = []
    monkeypatch.setattr("qtextraplot._widgets.stat_cards.hp.copy_text_to_clipboard", copied.append)
    cards = make_cards(
        [
            Stat("a", "Median\tTIC", 1234567.5, "counts", reference=2, format="compact"),
            Stat("b", "FDR", status="error"),
        ],
    )
    actions = {action.text(): action for action in cards.make_menu("a").actions()}
    actions["Copy value"].trigger()
    actions["Copy all as table"].trigger()
    assert copied == [
        "1234567.5",
        "Title\tValue\tUnit\tReference\tStatus\nMedian TIC\t1234567.5\tcounts\t2\t\nFDR\t\t\t\terror",
    ]
    assert not cards.make_menu("b").actions()[0].isEnabled()
    assert [action.text() for action in cards.make_menu().actions()] == ["Copy all as table"]


def test_tooltip(make_cards):
    cards = make_cards([Stat("a", "A <b>", 1.8, "ppm", reference=2.6, better="lower", status="ok", hint="Why")])
    tooltip = cards._cards["a"].toolTip()
    assert "A &lt;b&gt;" in tooltip
    assert "Status: ok" in tooltip
    assert "Why" in tooltip
    assert "Reference: 2.6 ppm (better)" in tooltip


def test_long_numbers_are_shortened_and_not_cut_off(make_cards, monkeypatch):
    painted: list[str] = []
    monkeypatch.setattr(
        "qtextraplot._widgets.stat_cards._fitting_font",
        lambda font, text, width: painted.append(text) or font,
    )
    make_cards([Stat("a", "A", 123456789012)], width=150).grab()
    assert painted[:2] == ["123,456,789,012", "123 B"]
    painted.clear()
    make_cards([Stat("a", "A", 1234)], width=150).grab()
    assert set(painted) == {"1,234"}


@pytest.mark.parametrize("width", [40, 160, 600])
def test_painting(make_cards, width):
    stats = [
        Stat("a", "Everything " * 10, 123456789012, "counts", 0, "higher", [1, np.nan, 3], "warning", "Hint"),
        Stat("b", "Missing", None, hint="Not computed", status="error"),
        Stat("c", "Text", "positive ion mode", trend=[1, 1]),
        Stat("d", "Same", 4, reference=4, trend=[1]),
        Stat("e", "", 4, reference=5, better="higher"),
    ]
    cards = make_cards(stats, width=width, selectable=True)
    cards.set_selected("b")
    cards._cards["a"].setFocus(Qt.FocusReason.TabFocusReason)
    THEMES.evt_theme_changed.emit()
    assert not cards.grab().isNull()

"""Tests for QtCompareView; the canvas is 200 x 120 and the images 100 x 60 unless stated otherwise."""

import sys

import numpy as np
import pytest
from qtextra.config import THEMES
from qtpy.QtCore import QEvent, QPoint, QPointF, Qt
from qtpy.QtGui import QImage, QMouseEvent, QWheelEvent
from qtpy.QtTest import QTest
from qtpy.QtWidgets import QApplication

from qtextraplot._widgets.compare_view import COMPARE_VIEW_MODES, QtCompareView

RED, BLUE = (255, 0, 0), (0, 0, 255)
BLACK, GREEN, MAGENTA = (0, 0, 0), (0, 255, 0), (255, 0, 255)


def solid(color, height=60, width=100):
    return np.full((height, width, 3), color, dtype=np.uint8)


def pixel(image: QImage, x: int, y: int) -> tuple:
    return image.pixelColor(x, y).getRgb()[:3]


def background() -> tuple:
    return THEMES.get_qt_color("background").getRgb()[:3]


@pytest.fixture
def make_view(qtbot):
    """Make a shown view with a canvas of the given size, at 1:1 so that the image corner is at (50, 30)."""

    def _make(left=None, right=None, size=(200, 120), zoom=1.0, **kwargs):
        view = QtCompareView(show_toolbar=False, **kwargs)
        qtbot.addWidget(view)
        view.resize(*size)
        if left is not None:
            view.setImages(left, right)
        view.show()
        if zoom is not None:
            view.setZoom(zoom)
        assert (view._canvas.width(), view._canvas.height()) == size
        return view

    return _make


def mouse(view, kind, x, y, button=Qt.MouseButton.LeftButton, buttons=Qt.MouseButton.LeftButton):
    canvas = view._canvas
    pos = QPointF(x, y)
    glob = QPointF(canvas.mapToGlobal(pos.toPoint()))
    QApplication.sendEvent(canvas, QMouseEvent(kind, pos, glob, button, buttons, Qt.KeyboardModifier.NoModifier))


def hover(view, x, y):
    mouse(view, QEvent.Type.MouseMove, x, y, Qt.MouseButton.NoButton, Qt.MouseButton.NoButton)


def drag(view, start, stop):
    mouse(view, QEvent.Type.MouseButtonPress, *start)
    mouse(view, QEvent.Type.MouseMove, *stop, Qt.MouseButton.NoButton)
    mouse(view, QEvent.Type.MouseButtonRelease, *stop, buttons=Qt.MouseButton.NoButton)


def wheel(view, x, y, delta=120):
    canvas = view._canvas
    pos = QPointF(x, y)
    event = QWheelEvent(
        pos,
        QPointF(canvas.mapToGlobal(pos.toPoint())),
        QPoint(0, 0),
        QPoint(0, delta),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(canvas, event)


def collect(signal):
    received = []
    signal.connect(received.append)
    return received


# Pixels --------------------------------------------------------------------------------------------------------------
def test_swipe_shows_left_image_left_of_divider(make_view):
    view = make_view(solid(RED), solid(BLUE))
    view.setPosition(0.4)  # x = 80
    image = view.toImage()
    assert pixel(image, 51, 100 - 60) == RED
    assert pixel(image, 76, 40) == RED
    assert pixel(image, 84, 40) == BLUE
    assert pixel(image, 149, 40) == BLUE
    # outside of the images
    assert pixel(image, 49, 60) == pixel(image, 150, 60) == pixel(image, 90, 29) == background()

    view.setPosition(1)
    assert pixel(view.toImage(), 145, 40) == RED
    view.setPosition(0)
    assert pixel(view.toImage(), 55, 40) == BLUE


def test_swipe_horizontal_shows_left_image_above_divider(make_view):
    view = make_view(solid(RED), solid(BLUE))
    view.setOrientation("horizontal")
    image = view.toImage()  # divider at y = 60
    assert pixel(image, 60, 56) == RED
    assert pixel(image, 60, 64) == BLUE


def test_divider_and_labels_are_drawn(make_view):
    view = make_view(solid(RED), solid(BLUE), size=(400, 200))
    image = view.toImage()
    assert pixel(image, 200, 20) not in (RED, BLUE)
    view.setImages(solid(RED), solid(BLUE), "One", "Two")
    assert view.toImage() != image


def test_side_by_side_panes_are_linked(make_view):
    left, right = solid(BLACK), solid(BLACK)
    left[20, 30], right[20, 30] = RED, BLUE
    view = make_view(left, right, size=(204, 120), mode="side_by_side", zoom=4)
    # both panes are 100 wide and start at 0 and 104; put pixel (20, 30) in the middle of each
    view._canvas.set_view((30.5, 20.5), 4)
    image = view.toImage()
    assert pixel(image, 50, 60) == RED
    assert pixel(image, 154, 60) == BLUE
    assert pixel(image, 50 - 4, 60) == pixel(image, 154 + 4, 60) == BLACK

    # panning in the right pane by two image pixels moves both
    drag(view, (150, 60), (158, 60))
    image = view.toImage()
    assert pixel(image, 58, 60) == RED
    assert pixel(image, 162, 60) == BLUE

    # zooming about the pixel in the right pane keeps it in place there and at the same offset on the left
    wheel(view, 162, 60, 240)
    image = view.toImage()
    assert pixel(image, 162, 60) == BLUE
    assert pixel(image, 58, 60) == RED

    # a cursor in either pane is over the same pixel
    seen = collect(view.evt_hover)
    hover(view, 101, 60)  # between the panes
    hover(view, 58, 60)
    hover(view, 101, 60)
    hover(view, 162, 60)
    assert seen == [None, (20, 30, RED, BLUE), None, (20, 30, RED, BLUE)]


def test_crosshair_is_drawn_in_both_panes(make_view):
    view = make_view(solid(RED), solid(BLUE), size=(204, 120), mode="side_by_side")
    hover(view, 30, 70)
    image = view._canvas.grab().toImage()
    ink = THEMES.get_qt_color("text").getRgb()[:3]
    row = [x for x in range(204) if pixel(image, x, 45) == ink]
    assert any(abs(x - 30) <= 1 for x in row)
    assert any(abs(x - 134) <= 1 for x in row)


def test_blink_alternates(make_view, qtbot):
    view = make_view(solid(RED), solid(BLUE), mode="blink")
    assert view._blink_timer.isActive()
    assert pixel(view.toImage(), 100, 60) == RED
    view.setBlinkInterval(200)
    qtbot.waitUntil(lambda: view._canvas.show_right, timeout=3000)
    assert pixel(view.toImage(), 100, 60) == BLUE

    QTest.keyClick(view, Qt.Key.Key_Space)
    assert view.isBlinkPaused()
    assert not view._blink_timer.isActive()
    QTest.keyClick(view, Qt.Key.Key_Space)
    assert view._blink_timer.isActive()


def test_blink_timer_only_runs_when_needed(make_view):
    view = make_view(solid(RED), solid(BLUE), mode="blink")
    view.hide()
    assert not view._blink_timer.isActive()
    view.setBlinkInterval(300)
    assert not view._blink_timer.isActive()
    view.show()
    assert view._blink_timer.isActive()
    view.setMode("swipe")
    assert not view._blink_timer.isActive()
    view.setMode("blink")
    view.clear()
    assert not view._blink_timer.isActive()


def test_checkerboard_alternates_from_the_left_image(make_view):
    view = make_view(solid(RED), solid(BLUE), mode="checkerboard")
    view.setSquares(5)  # squares of 20 pixels
    image = view.toImage()
    for row in range(3):
        for col in range(5):
            expected = RED if (row + col) % 2 == 0 else BLUE
            # the last pixel of each square is checked too
            if row > 0:  # the first row is partly under the label
                assert pixel(image, 50 + 20 * col, 30 + 20 * row) == expected
            assert pixel(image, 50 + 20 * col + 19, 30 + 20 * row + 19) == expected
    view.setSquares(2)
    image = view.toImage()
    assert pixel(image, 99, 79) == RED
    assert pixel(image, 100, 79) == BLUE
    assert pixel(image, 99, 80) == BLUE


def test_difference_colors(make_view):
    left = np.zeros((60, 100))
    right = np.zeros((60, 100))
    left[:, 20:40] = 1.0
    right[:, 60:80] = 1.0
    left[:, 80:] = right[:, 80:] = 0.7
    right[40:, :20] = 0.5
    view = make_view(left, right, mode="difference")
    image = view.toImage()
    assert pixel(image, 80, 80) == GREEN  # left is brighter
    assert pixel(image, 120, 80) == MAGENTA  # right is brighter
    assert pixel(image, 100, 80) == BLACK
    assert pixel(image, 140, 80) == BLACK
    red, green, blue = pixel(image, 60, 80)
    assert red == blue == pytest.approx(128, abs=1)
    assert green == 0


def test_difference_uses_shared_contrast(make_view):
    ramp = np.tile(np.arange(100.0), (60, 1))
    view = make_view(ramp, 2 * ramp, mode="difference")
    assert view.contrastLimits() == ((0.0, 198.0), (0.0, 198.0))
    assert pixel(view.toImage(), 149, 70) == pytest.approx((127, 0, 127), abs=1)
    view.setContrastLimits(None, "individual")
    assert view.contrastLimits() == ((0.0, 99.0), (0.0, 198.0))
    assert pixel(view.toImage(), 149, 70) == BLACK


def test_difference_of_rgb_and_of_missing_pixels(make_view):
    left = np.ones((60, 100))
    left[:, :50] = np.nan
    right = solid(BLACK)
    view = make_view(left, right, mode="difference", contrast_limits=(0, 1))
    image = view.toImage()
    assert pixel(image, 70, 80) == BLACK  # no data counts as zero
    assert pixel(image, 130, 80) == GREEN


# Data ----------------------------------------------------------------------------------------------------------------
def test_shared_contrast_gives_equal_values_equal_colors(make_view):
    left, right = np.full((60, 100), 5.0), np.full((60, 100), 5.0)
    left[0, 0], right[0, 0] = 0, 10
    view = make_view(left, right)
    image = view.toImage()
    assert pixel(image, 60, 80) == pixel(image, 140, 80) == (128, 128, 128)
    view.setContrastLimits(None, "individual")
    image = view.toImage()
    assert pixel(image, 60, 80) == (255, 255, 255)
    assert pixel(image, 140, 80) == BLACK
    view.setContrastLimits((0, 5))
    image = view.toImage()
    assert pixel(image, 60, 80) == pixel(image, 140, 80) == (255, 255, 255)


@pytest.mark.parametrize(
    "dtype",
    [bool, np.uint8, np.int16, np.uint16, np.int64, np.uint64, np.float16, np.float32, np.float64],
)
def test_dtypes(make_view, dtype):
    data = np.zeros((60, 100), dtype=dtype)
    data[:, 50:] = 1 if dtype is bool else 100
    image = make_view(data, data).toImage()
    assert pixel(image, 70, 80) == BLACK
    assert pixel(image, 130, 80) == (255, 255, 255)


def test_uint8_is_shown_exactly(make_view):
    data = np.zeros((60, 256), dtype=np.uint8)
    data[:] = np.arange(256)
    view = make_view(data, data, size=(256, 120))
    view.setPosition(0)
    image = view.toImage()
    assert [pixel(image, x, 85) for x in range(5, 256)] == [(x, x, x) for x in range(5, 256)]


@pytest.mark.parametrize("value", [0.0, 7.0, -3.0, 1e12, np.nan, np.inf])
@pytest.mark.parametrize("mode", list(COMPARE_VIEW_MODES))
def test_constant_images(make_view, value, mode):
    data = np.full((60, 100), value)
    view = make_view(data, data, mode=mode)
    image = view.toImage()
    if np.isnan(value):
        assert pixel(image, 70, 80) == background()
    elif mode == "difference":
        assert pixel(image, 70, 80) == BLACK


def test_nan_is_transparent(make_view):
    data = np.ones((60, 100), dtype=np.float32)
    data[:, :50] = np.nan
    data[0, 60] = 0
    rgb = solid(RED).astype(float) / 255
    rgb[:, :50, 1] = np.nan
    for right in (data, rgb):
        view = make_view(data, right)
        view.setPosition(0)
        image = view.toImage()
        assert pixel(image, 70, 80) == background()
        assert pixel(image, 130, 80) == ((255, 255, 255) if right is data else RED)


def test_rgba_is_blended_with_the_background(make_view):
    rgba = np.zeros((60, 100, 4), dtype=np.uint8)
    rgba[..., 0] = 255
    rgba[..., 3] = 128
    view = make_view(rgba, np.zeros((60, 100)))
    expected = tuple((a + b) / 2 for a, b in zip(RED, background()))
    assert pixel(view.toImage(), 60, 80) == pytest.approx(expected, abs=2)


def test_images_are_copied(make_view):
    left, right = np.zeros((60, 100)), np.ones((60, 100))
    view = make_view(left, right, mode="difference")
    left[:] = 1
    right[:] = 50
    seen = collect(view.evt_hover)
    hover(view, 60, 80)
    assert seen == [(50, 10, 0.0, 1.0)]
    assert pixel(view.toImage(), 60, 80) == MAGENTA
    view.setColormap(None)
    assert pixel(view.toImage(), 60, 80) == MAGENTA


def test_different_shapes_are_aligned_at_the_top_left(make_view):
    view = make_view(solid(RED, 60, 50), solid(BLUE, 30, 100))
    seen = collect(view.evt_hover)
    view.setPosition(1)
    image = view.toImage()
    assert pixel(image, 60, 85) == RED
    assert pixel(image, 110, 50) == background()
    view.setPosition(0)
    image = view.toImage()
    assert pixel(image, 130, 55) == BLUE
    assert pixel(image, 60, 65) == background()
    hover(view, 60, 85)
    assert seen[-1] == (55, 10, RED, None)
    assert view._canvas.readout() == "x 10, y 55: (255, 0, 0) | -"
    hover(view, 140, 85)  # inside of the union, but in neither image
    assert seen[-1] == (55, 90, None, None)


@pytest.mark.parametrize(
    ("data", "error"),
    [
        (np.zeros(5), ValueError),
        (np.zeros((5, 5, 2)), ValueError),
        (np.zeros((0, 5)), ValueError),
        (np.zeros((5, 5, 3), dtype=np.uint16), ValueError),
        (np.zeros((5, 5), dtype=complex), TypeError),
        (np.array([["a"]]), TypeError),
    ],
)
def test_invalid_images_leave_the_view_unchanged(make_view, data, error):
    view = make_view(solid(RED), solid(BLUE))
    before = view.toImage()
    with pytest.raises(error, match="right"):
        view.setImages(solid(BLUE), data)
    assert view.toImage() == before


def test_colormap_array(make_view):
    data = np.zeros((60, 100))
    data[:, 50:] = 1
    view = make_view(data, data, colormap=np.array([[1.0, 0, 0], [0, 0, 1.0]]))
    image = view.toImage()
    assert pixel(image, 60, 80) == RED
    assert pixel(image, 130, 80) == BLUE
    view.setColormap(np.array([[0, 255, 0, 255], [0, 0, 0, 0]], dtype=np.uint8))
    image = view.toImage()
    assert pixel(image, 60, 80) == GREEN
    assert pixel(image, 130, 80) == background()


@pytest.mark.parametrize("colormap", [np.zeros(3), np.zeros((4, 2)), np.array([[0, 0, 2.0]]), np.array([[0, 0, 300]])])
def test_invalid_colormap_array(make_view, colormap):
    with pytest.raises(ValueError, match="olormap"):
        make_view().setColormap(colormap)


def test_colormap_name(make_view):
    matplotlib = pytest.importorskip("matplotlib")
    data = np.zeros((60, 100))
    data[:, 50:] = 1
    view = make_view(data, data, colormap="viridis")
    expected = [round(255 * channel) for channel in matplotlib.colormaps["viridis"](0.0)[:3]]
    assert pixel(view.toImage(), 60, 80) == pytest.approx(expected, abs=1)


def test_colormap_name_without_libraries(make_view, monkeypatch):
    monkeypatch.setitem(sys.modules, "matplotlib", None)
    monkeypatch.setitem(sys.modules, "napari.utils.colormaps", None)
    with pytest.raises(ValueError, match="neither matplotlib nor napari"):
        make_view().setColormap("viridis")


def test_invalid_contrast_limits(make_view):
    view = make_view(np.zeros((5, 5)), np.ones((5, 5)))
    for limits in ((1, 1), (2, 1), (0, np.nan)):
        with pytest.raises(ValueError, match="increasing"):
            view.setContrastLimits(limits)
    with pytest.raises(ValueError, match="contrast"):
        view.setContrastLimits(None, "both")
    assert view.contrastLimits() == ((0.0, 1.0), (0.0, 1.0))


# View ----------------------------------------------------------------------------------------------------------------
def test_cursor_matches_the_drawn_pixel_after_zoom_and_pan(make_view):
    rng = np.random.default_rng(3)
    data = rng.integers(0, 256, size=(60, 100, 3), dtype=np.uint8)
    view = make_view(data, data)
    view.setPosition(0)
    seen = collect(view.evt_hover)
    wheel(view, 70, 50, 600)
    wheel(view, 120, 80, 240)
    drag(view, (120, 80), (97, 91))
    wheel(view, 40, 60, 120)
    assert view.zoom() == pytest.approx(1.2**8)
    image = view.toImage()
    matches = total = 0
    for x in range(15, 200, 7):
        for y in range(35, 115, 7):
            hover(view, x, y)
            if seen[-1] is None:
                continue
            row, col, left, right = seen[-1]
            assert left == right == tuple(data[row, col].tolist())
            total += 1
            matches += pixel(image, x, y) == left
            # Qt places the edges of magnified pixels with an error of up to half a screen pixel
            near = [view._canvas.pixel_at(QPointF(x + dx, y + dy)) for dx in (-0.5, 0, 0.5) for dy in (-0.5, 0, 0.5)]
            assert pixel(image, x, y) in [tuple(data[index].tolist()) for index in near if index is not None]
    assert total > 200
    assert matches / total > 0.9


def test_wheel_keeps_the_point_under_the_cursor(make_view):
    view = make_view(solid(RED), solid(BLUE))
    before = view._canvas.image_point(QPointF(73, 44))
    for delta in (360, -120, 480, -600):
        wheel(view, 73, 44, delta)
        after = view._canvas.image_point(QPointF(73, 44))
        assert after == pytest.approx(before, abs=1 / view.zoom() + 1e-6)


def test_magnified_pixels_stay_true(make_view):
    data = np.indices((60, 100)).sum(axis=0) % 2
    view = make_view(data, data, zoom=7)
    image = view.toImage()
    colors = {pixel(image, x, y) for x in range(5, 85) for y in range(40, 115)}
    assert colors == {BLACK, (255, 255, 255)}


def test_zoomed_out_view_averages(make_view):
    data = np.indices((600, 1000)).sum(axis=0) % 2
    view = make_view(data, data, zoom=0.1)
    image = view.toImage()
    assert pixel(image, 80, 80) == pytest.approx((128,) * 3, abs=3)


def test_fit_and_resize(make_view):
    view = make_view(solid(RED), solid(BLUE), size=(200, 120), zoom=None)
    seen = collect(view.evt_view_changed)
    assert view.zoom() == pytest.approx((120 - 16) / 60)
    view.resize(400, 240)
    assert view.zoom() == pytest.approx((240 - 16) / 60)
    view.setZoom(1)
    view.resize(200, 120)
    assert view.zoom() == 1
    assert seen[-1] == (-50, -30, 200, 120)
    mouse(view, QEvent.Type.MouseButtonDblClick, 180, 100)
    assert view.zoom() == pytest.approx((120 - 16) / 60)
    count = len(seen)
    view.fit()
    assert len(seen) == count


def test_view_is_kept_for_images_of_the_same_size(make_view):
    view = make_view(solid(RED), solid(BLUE), zoom=5)
    view.setImages(solid(BLUE), solid(RED))
    assert view.zoom() == 5
    view.setImages(solid(BLUE, 20, 20), solid(RED, 20, 20))
    assert view.zoom() == pytest.approx((120 - 16) / 20)


def test_images_cannot_be_lost(make_view):
    view = make_view(solid(RED), solid(BLUE))
    for _ in range(5):
        drag(view, (20, 60), (190, 60))
    assert view._canvas.origin(view._canvas.panes()[0], 1).x() < 200
    wheel(view, 100, 60, -120 * 60)
    assert view.zoom() >= 0.1
    wheel(view, 100, 60, 120 * 100)
    assert view.zoom() <= 64


@pytest.mark.parametrize("mode", list(COMPARE_VIEW_MODES))
def test_moving_the_view_does_not_compute_pictures(make_view, monkeypatch, mode):
    view = make_view(np.zeros((60, 100)), np.ones((60, 100)), mode=mode)
    view.toImage()

    def _fail(*_args):
        pytest.fail("a picture was computed again")

    monkeypatch.setattr("qtextraplot._widgets.compare_view._to_qimage", _fail)
    monkeypatch.setattr("qtextraplot._widgets.compare_view._ImagePair._checkerboard", _fail)
    before = view.toImage()
    view.setPosition(0.2)
    wheel(view, 80, 60, 240)
    drag(view, (60, 60), (90, 70))
    assert view.toImage() != before


def test_high_dpi(make_view):
    left, right = solid(RED), solid(BLUE)
    left[30, 25] = GREEN
    view = make_view(left, right)
    image = view._canvas.render_image(2.0)
    assert (image.width(), image.height(), image.devicePixelRatio()) == (400, 240, 2.0)
    # image pixel (30, 25) covers two by two screen pixels, starting at 2 * (50 + 25), 2 * (30 + 30)
    assert {pixel(image, x, y) for x in (150, 151) for y in (120, 121)} == {GREEN}
    assert pixel(image, 149, 120) == pixel(image, 152, 121) == RED
    assert pixel(image, 192, 170) == RED
    assert pixel(image, 208, 170) == BLUE


# Interaction ---------------------------------------------------------------------------------------------------------
def test_drag_divider(make_view):
    view = make_view(solid(RED), solid(BLUE))
    seen, moved = collect(view.evt_position_changed), collect(view.evt_view_changed)
    drag(view, (102, 20), (150, 20))
    assert seen == [0.75]
    assert view.position() == 0.75
    drag(view, (150, 20), (900, 20))
    assert view.position() == 1
    assert moved == []
    drag(view, (60, 20), (65, 22))
    assert view.position() == 1
    assert len(moved) == 1


def test_divider_cursor(make_view):
    view = make_view(solid(RED), solid(BLUE))
    hover(view, 101, 20)
    assert view._canvas.cursor().shape() == Qt.CursorShape.PointingHandCursor
    hover(view, 60, 20)
    assert view._canvas.cursor().shape() == Qt.CursorShape.ArrowCursor
    view.setMode("difference")
    hover(view, 101, 20)
    assert view._canvas.cursor().shape() == Qt.CursorShape.ArrowCursor


def test_hover_is_reported_once_per_pixel(make_view):
    left, right = np.zeros((60, 100)), np.ones((60, 100), dtype=np.uint8)
    left[10, 20] = 0.42
    view = make_view(left, right, zoom=4)
    view._canvas.set_view((20.5, 10.5), 4)
    seen = collect(view.evt_hover)
    hover(view, 99, 59)
    hover(view, 100, 60)
    assert seen == [(10, 20, 0.42, 1)]
    assert view._canvas.readout() == "x 20, y 10: 0.42 | 1"
    view.setImages(right, left)
    assert seen[-1] == (10, 20, 1, 0.42)
    assert len(seen) == 2
    QApplication.sendEvent(view._canvas, QEvent(QEvent.Type.Leave))
    assert seen[-1] is None
    assert view._canvas.readout() == ""
    assert len(seen) == 3


def test_mode_keys_emit_once(make_view):
    view = make_view(solid(RED), solid(BLUE))
    seen = collect(view.evt_mode_changed)
    for key in (Qt.Key.Key_2, Qt.Key.Key_3, Qt.Key.Key_4, Qt.Key.Key_5, Qt.Key.Key_5, Qt.Key.Key_1):
        QTest.keyClick(view._canvas, key)
    assert seen == ["side_by_side", "blink", "checkerboard", "difference", "swipe"]
    view.setMode("swipe")
    assert len(seen) == 5
    with pytest.raises(ValueError, match="Invalid comparison mode"):
        view.setMode("none")
    with pytest.raises(ValueError, match="Invalid orientation"):
        view.setOrientation("diagonal")


def test_arrow_keys_move_the_divider(make_view):
    view = make_view(solid(RED), solid(BLUE))
    seen = collect(view.evt_position_changed)
    QTest.keyClick(view, Qt.Key.Key_Right)
    assert view.position() == pytest.approx(0.52)
    QTest.keyClick(view, Qt.Key.Key_Left)
    assert len(seen) == 2
    view.setPosition(0)
    QTest.keyClick(view, Qt.Key.Key_Left)
    assert len(seen) == 3
    view.setMode("difference")
    QTest.keyClick(view, Qt.Key.Key_Right)
    assert view.position() == 0


def test_space_shows_the_right_image_while_held(make_view):
    view = make_view(solid(RED), solid(BLUE))
    assert pixel(view.toImage(), 60, 80) == RED
    QTest.keyPress(view, Qt.Key.Key_Space)
    assert pixel(view.toImage(), 60, 80) == BLUE
    QTest.keyRelease(view, Qt.Key.Key_Space)
    assert pixel(view.toImage(), 60, 80) == RED


# Widget --------------------------------------------------------------------------------------------------------------
def test_without_images(make_view):
    view = make_view()
    seen = collect(view.evt_hover)
    before = view.toImage()
    wheel(view, 50, 50)
    drag(view, (50, 50), (80, 80))
    mouse(view, QEvent.Type.MouseButtonDblClick, 50, 50)
    for mode in COMPARE_VIEW_MODES:
        view.setMode(mode)
    view.setZoom(3)
    view.fit()
    assert seen == []
    assert view.contrastLimits() is None
    # the text is the only content
    assert view.toImage() == before
    colors = {pixel(before, x, y) for x in range(200) for y in range(120)}
    assert len(colors) > 1
    view.setImages(solid(RED), solid(BLUE))
    view.clear()
    assert view.toImage() == before


def test_toolbar_follows_the_state(qtbot):
    view = QtCompareView()
    qtbot.addWidget(view)
    view.show()
    assert not view._fit_btn.isEnabled()
    view.setImages(solid(RED), solid(BLUE))
    assert view._fit_btn.isEnabled()
    seen = collect(view.evt_mode_changed)
    qtbot.mouseClick(view._mode_toggle.button_group.buttons()[2], Qt.MouseButton.LeftButton)
    assert view.mode() == "blink"
    assert view._interval_spin.isVisible()
    assert not view._squares_spin.isVisible()
    view.setMode("checkerboard")
    assert view._mode_toggle.button_group.checkedButton().text() == "Checkerboard"
    assert view._squares_spin.isVisible()
    # clicking the mode that was clicked before works, although the mode was changed by code in between
    qtbot.mouseClick(view._mode_toggle.button_group.buttons()[2], Qt.MouseButton.LeftButton)
    assert seen == ["blink", "checkerboard", "blink"]
    qtbot.mouseClick(view._pause_btn, Qt.MouseButton.LeftButton)
    assert view.isBlinkPaused()
    view._interval_spin.setValue(900)
    assert view.blinkInterval() == 900
    view.setBlinkInterval(1)
    assert view.blinkInterval() == view._interval_spin.value() == 200
    view._squares_spin.setValue(12)
    assert view.squares() == 12
    view.setMode("swipe")
    qtbot.mouseClick(view._orientation_btn, Qt.MouseButton.LeftButton)
    assert view.orientation() == "horizontal"
    qtbot.mouseClick(view._actual_btn, Qt.MouseButton.LeftButton)
    assert view.zoom() == 1
    qtbot.mouseClick(view._fit_btn, Qt.MouseButton.LeftButton)
    assert view.zoom() != 1


def test_to_image_before_show(qtbot):
    view = QtCompareView(show_toolbar=False)
    qtbot.addWidget(view)
    view.resize(300, 200)
    view.setImages(solid(RED), solid(BLUE))
    image = view.toImage()
    assert (image.width(), image.height()) == (300, 200)
    assert pixel(image, 60, 100) == RED
    assert pixel(image, 240, 100) == BLUE


def test_theme_change(make_view, monkeypatch):
    view = make_view(solid(RED), solid(BLUE))
    assert pixel(view.toImage(), 5, 100) == background()
    updates = []
    monkeypatch.setattr(view._canvas, "update", lambda: updates.append(1))
    theme = THEMES.theme
    try:
        THEMES.theme = "light" if theme == "dark" else "dark"
        assert updates
        assert pixel(view.toImage(), 5, 100) == background()
    finally:
        THEMES.theme = theme

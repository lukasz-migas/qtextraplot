"""Napari icon colour follows the qtextra theme."""

from __future__ import annotations

import subprocess
import sys

import pytest


def _assert_napari_icons_match(color: str) -> None:
    from napari.utils.theme import _themes

    for theme in _themes.values():
        assert theme.icon.as_rgb_tuple() == type(theme.icon)(color).as_rgb_tuple()


def test_napari_icons_synced_on_import() -> None:
    code = (
        "from qtextra.config import THEMES\n"
        "import qtextraplot._napari\n"
        "from napari.utils.theme import _themes\n"
        "expected = type(_themes['dark'].icon)(THEMES.get_hex_color('icon')).as_rgb_tuple()\n"
        "print(all(theme.icon.as_rgb_tuple() == expected for theme in _themes.values()))\n"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert result.stdout.strip().splitlines()[-1] == "True"


@pytest.fixture
def restore_theme():
    from qtextra.config import THEMES

    theme = THEMES.theme
    icons = {name: THEMES.themes[name].icon for name in THEMES.themes}
    yield THEMES
    for name, icon in icons.items():
        THEMES.themes[name].icon = icon
    THEMES.theme = theme


def test_napari_icons_follow_theme_switch(restore_theme) -> None:
    import qtextraplot._napari  # noqa: F401

    themes = restore_theme
    themes.theme = "dark" if themes.theme == "light" else "light"
    _assert_napari_icons_match(themes.get_hex_color("icon"))


def test_napari_icons_follow_icon_edit(restore_theme) -> None:
    import qtextraplot._napari  # noqa: F401

    themes = restore_theme
    themes.active.icon = "#ff0000"
    _assert_napari_icons_match("#ff0000")

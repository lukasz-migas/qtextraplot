"""Napari icon colour follows the qtextra theme when napari is loaded after qtextra."""

from __future__ import annotations

import subprocess
import sys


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

# ruff: noqa: F401
"""Init."""

import contextlib
import sys

try:
    import napari
except ImportError:
    raise ImportError(  # noqa: TRY003
        "Failed to import optional dependency 'napari'. "
        f"Current interpreter: {sys.executable}. "
        "Install it in this environment with 'pip install napari' or use the same interpreter where napari is already"
        " installed.",
    ) from None

with contextlib.suppress(ImportError, TypeError):
    import napari_plot
    # raise ImportError("please install napari using 'pip install napari-plot'") from None


# Monkey patch icons
import napari.resources._icons

from qtextraplot._napari._compat import install_mode_enum_compatibility
from qtextraplot.assets import ICONS

install_mode_enum_compatibility()

# overwrite napari list of icons
# This is required because we've added several new layer types that have custom icons associated with them.
napari.resources._icons.ICONS.update(ICONS)

# qtextra only syncs napari's icon colour when napari is already loaded, so sync it now that it is
from qtextra.config import THEMES  # noqa: E402

THEMES.sync_napari_icons()


from qtextraplot._napari.image.wrapper import NapariImageView  # noqa: E402

with contextlib.suppress(ImportError):
    from qtextraplot._napari.line.wrapper import NapariLineView

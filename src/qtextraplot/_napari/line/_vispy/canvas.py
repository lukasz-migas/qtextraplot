"""Modified canvas."""

from __future__ import annotations

import typing as ty
from types import SimpleNamespace

from napari.utils.events import disconnect_events
from napari_plot._vispy.canvas import VispyCanvas as _VispyCanvas


class VispyCanvas(_VispyCanvas):
    """Line canvas that also replaces overlay visuals when an overlay entry is replaced.

    The napari-plot canvas creates and closes overlay visuals when overlays are added or removed, keeps one visual per
    plot cell for gridded overlays and tiles them; this adds support for replacing an overlay under an existing key.
    """

    def __init__(self, *args: ty.Any, **kwargs: ty.Any) -> None:
        super().__init__(*args, **kwargs)
        self.viewer.canvas.overlays.events.changed.connect(self._on_overlay_changed)

    def _on_mouse_double_click(self, event) -> None:
        """Process mouse double-click events, including modified clicks."""
        if event.modifiers:
            return
        super()._on_mouse_double_click(event)

    def _on_overlay_added(self, event) -> None:
        """Create the visuals for a newly added overlay, unless it already has them."""
        if event.value not in self._overlay_to_visual:
            super()._on_overlay_added(event)

    def _on_overlay_changed(self, event) -> None:
        """Replace the visuals when an overlay mapping is replaced."""
        old_overlay = getattr(event, "old_value", None)
        if old_overlay is not None:
            self._on_overlay_removed(SimpleNamespace(value=old_overlay))
        self._on_overlay_added(event)

    def delete(self) -> None:
        """Disconnect overlay collection listeners and delete the canvas."""
        disconnect_events(self.viewer.canvas.overlays.events, self)
        super().delete()

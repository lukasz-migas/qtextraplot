"""Manage Napari model subscriptions for the lifetime of a Qt object."""

from collections.abc import Callable
from contextlib import ExitStack
from functools import partial
from typing import Any

from qtpy.QtCore import QObject


class ModelConnections:
    """Keep disconnect callbacks independent of Qt's widget lifetime."""

    def __init__(self) -> None:
        self._cleanups = ExitStack()

    def connect(self, emitter: Any, callback: Callable[..., None]) -> None:
        """Connect a model event and record the matching disconnect."""
        emitter.connect(callback)
        self._cleanups.callback(emitter.disconnect, callback)

    def add_cleanup(self, cleanup: Callable[[], None]) -> None:
        """Register cleanup for a set of model listeners."""
        self._cleanups.callback(cleanup)

    def disconnect(self, *_args: object) -> None:
        """Disconnect every recorded listener once."""
        self._cleanups.close()

    def disconnect_on_destroyed(self, owner: QObject) -> None:
        """Release listeners if Qt deletes the owner directly."""
        owner.destroyed.connect(partial(self.disconnect))

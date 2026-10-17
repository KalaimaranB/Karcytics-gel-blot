"""Western Blot Densitometry Plugin for Karcytics."""

from typing import Any

from karcytics_sdk.plugin.version import read_plugin_version

__plugin_id__ = "western_blot"
# pyproject.toml's [project].version is the single source of truth (and the
# release trigger); a hard-coded copy here had drifted to 1.2.2.
__version__ = read_plugin_version(__file__, __plugin_id__)


def get_panel_class() -> type:
    """Returns the main QWidget class that should be injected into the UI.

    Standard Karcytics entry point.
    """
    from .ui.western_blot_panel import WesternBlotPanel

    return WesternBlotPanel


def cleanup() -> None:
    """Module-level cleanup (no instance state)."""


def shutdown() -> None:
    """Module-level shutdown."""


# Late import: PluginContext lives in karcytics_sdk which depends on this package
# at runtime — importing it at module load would create a circular import.
from karcytics_sdk.plugin.context import PluginContext  # noqa: E402


def initialize(context: PluginContext) -> Any:
    """V3 Plugin Entry Point."""
    logger = context.get("logger")
    logger.info("Initializing Western Blot Densitometry with PluginContext")

    # Return the module itself so the core can call .get_panel_class(), .cleanup(), etc.
    import sys

    return sys.modules[__name__]

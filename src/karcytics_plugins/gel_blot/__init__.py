"""Gel & Blot Analysis plugin for Karcytics."""

from typing import Any

from karcytics_sdk.plugin.version import read_plugin_version

__plugin_id__ = "gel_blot"
# pyproject.toml's [project].version is the single source of truth (and the
# release trigger); a hard-coded copy here had drifted to 1.2.2.
__version__ = read_plugin_version(__file__, __plugin_id__)


def get_panel_class() -> type:
    """Returns the main QWidget class that should be injected into the UI.

    Standard Karcytics entry point. The new workbench is a preview, chosen
    in Preferences → Workbench, until it can do everything the wizard does.
    """
    # karcytics: allow KS360 - the panel modules import Qt; load them only when the Hub asks
    from .ui.workbench.preferences import workbench_enabled

    if workbench_enabled():
        from .ui.workbench.panel import WorkbenchPanel  # karcytics: allow KS360 - as above

        return WorkbenchPanel
    from .ui.workbench.legacy import WizardPanel  # karcytics: allow KS360 - as above

    return WizardPanel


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
    logger.info("Initializing Gel & Blot Analysis with PluginContext")

    # Return the module itself so the core can call .get_panel_class(), .cleanup(), etc.
    import sys

    return sys.modules[__name__]

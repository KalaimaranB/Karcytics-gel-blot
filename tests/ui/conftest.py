"""Qt test setup shared by the UI tests."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="session", autouse=True)
def sdk_styled_app(qapp: QApplication) -> QApplication:
    """The test app, styled as the UI daemon styles it, on every OS.

    The daemon calls the SDK's apply_global_sdk_styles() as soon as it makes
    its QApplication: it forces the Fusion style and the theme's palette.
    Without it a test measures the platform's own style instead, which on
    Windows is not what users see.
    """
    from karcytics_sdk.plugin.components import apply_global_sdk_styles

    apply_global_sdk_styles()
    return qapp

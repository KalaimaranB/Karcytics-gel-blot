"""The Check image step's photo controls: square up the membrane, even out the light (4.2)."""

import pytest

from karcytics_plugins.gel_blot.analysis.session import BlotSession
from karcytics_plugins.gel_blot.ui.workbench.guide.prepare import ImageStepControls
from tests.functional.test_photo_prep import _photo_file

pytestmark = pytest.mark.ui


def test_find_the_corners_and_even_out_the_light(qtbot, tmp_path):
    session = BlotSession()
    session.open_image(_photo_file(tmp_path))
    controls = ImageStepControls(session, lambda: None)
    qtbot.addWidget(controls)
    controls.sync()
    assert not controls.unsquare.isEnabled()
    controls.square.click()
    controls.sync()
    assert session.membrane.image.corners is not None
    assert controls.unsquare.isEnabled() and "Squared up" in controls.photo_status.text()
    controls.flatten.setChecked(True)
    assert session.membrane.image.flatten
    controls.unsquare.click()
    controls.sync()
    assert session.membrane.image.corners is None and not controls.unsquare.isEnabled()

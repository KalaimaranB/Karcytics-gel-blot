"""Today's engine on the user's own images (tests/data/private/, skipped when absent).

Lane centres were measured from the chemi image's column darkness profile in
the rows that hold bands: the two experimental lanes, one LPS-stimulated and one not (≈111–193 px
and ≈225–311 px; which is which is still to be confirmed), and the control, which has
the strongest bands (≈351–383 px at the darkest). The image has no ladder.
"""

import pytest

from karcytics_plugins.gel_blot.analysis.image_utils import load_and_convert
from karcytics_plugins.gel_blot.analysis.western_blot import WesternBlotAnalyzer

pytestmark = [pytest.mark.functional, pytest.mark.real_data]

CHEMI = "western_chemi_01.png"
PONCEAU = "ponceau_photo_01.jpg"
CHEMI_LANE_CENTRES = (152, 268, 367)


def test_chemi_export_loads_as_one_channel(real_image):
    image = load_and_convert(real_image(CHEMI))
    assert image.shape == (726, 521)


def test_ponceau_photo_loads_as_one_channel(real_image):
    image = load_and_convert(real_image(PONCEAU))
    assert image.shape == (1600, 739)


def test_every_lane_found_in_the_chemi_image_has_bands(real_image):
    analyzer = WesternBlotAnalyzer()
    results = analyzer.run_auto(real_image(CHEMI), num_lanes=3)
    assert sorted(results["lane"].unique()) == [0, 1, 2]


@pytest.mark.xfail(
    strict=True,
    reason="real image: the lane finder puts a lane in the empty margin and merges the second "
    "experimental lane with the control lane (plan 3.5 plan-constrained finder, 5.4 periodicity finder)",
)
def test_lanes_found_in_the_chemi_image_sit_on_the_real_lanes(real_image):
    analyzer = WesternBlotAnalyzer()
    analyzer.run_auto(real_image(CHEMI), num_lanes=3)
    centres = [lane.center_x for lane in analyzer.state.lanes]
    assert centres == pytest.approx(CHEMI_LANE_CENTRES, abs=25)

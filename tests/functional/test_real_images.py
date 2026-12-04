"""Today's engine on the user's own images (tests/data/private/, skipped when absent).

Lane centres were measured from the chemi image's column darkness profile in
the rows that hold bands: the two experimental lanes, J774A.1 cells with and
without LPS (≈111–193 px and ≈225–311 px), probed for phospho-ERK1/2, and the
ladder (≈351–383 px at the darkest).
"""

import numpy as np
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
    "experimental lane with the ladder (plan 3.5 plan-constrained finder, 5.4 periodicity finder)",
)
def test_lanes_found_in_the_chemi_image_sit_on_the_real_lanes(real_image):
    analyzer = WesternBlotAnalyzer()
    analyzer.run_auto(real_image(CHEMI), num_lanes=3)
    centres = [lane.center_x for lane in analyzer.state.lanes]
    assert centres == pytest.approx(CHEMI_LANE_CENTRES, abs=25)


@pytest.mark.parametrize("name", [CHEMI, PONCEAU])
def test_the_session_opens_each_image_and_flags_its_8_bits(real_image, name):
    from karcytics_plugins.gel_blot.analysis.session import BlotSession

    session = BlotSession()
    session.open_image(real_image(name))
    assert session.membrane.image.orientation.dark_bands is True
    assert session.membrane.lanes.lanes and session.membrane.bands
    assert any("8-bit" in issue.message for issue in session.issues())


def test_the_session_straightens_the_chemi_image_and_finds_its_three_lanes(real_image):
    """In the straightened frame (6.5° turn, checked by eye: the bands are level), the two
    experimental lanes and the ladder, which is the narrowest.
    """
    from karcytics_plugins.gel_blot.analysis.model.plan import LoadingPlan
    from karcytics_plugins.gel_blot.analysis.session import BlotSession

    session = BlotSession()
    session.open_image(
        real_image(CHEMI), plan=LoadingPlan.from_rows([["Name"], ["−"], ["+"], ["Ladder"]])
    )
    assert session.membrane.image.orientation.angle == 0.0  # found when Straighten opens
    assert session.images.auto_orient()
    assert session.membrane.image.orientation.angle == pytest.approx(6.5, abs=0.5)
    lanes = session.membrane.lanes.lanes
    assert [lane.centre for lane in lanes] == pytest.approx((166, 297, 402), abs=20)
    assert lanes[2].width == min(lane.width for lane in lanes)


def test_a_frame_cut_close_to_the_lanes_still_finds_three_lanes(real_image):
    """A tight crop once halved the pitch (a dip inside each lane's top) and split every lane in
    two; the user's own frame, read off their screenshot.
    """
    from karcytics_plugins.gel_blot.analysis.model.geometry import Rect
    from karcytics_plugins.gel_blot.analysis.session import BlotSession

    session = BlotSession()
    session.open_image(real_image(CHEMI))
    session.images.auto_orient()
    session.images.crop(Rect(103, 121, 358, 526))
    lanes = session.membrane.lanes.lanes
    assert [lane.centre for lane in lanes] == pytest.approx((185, 298, 403), abs=20)


def test_the_sample_lanes_share_rows_that_do_not_touch(real_image):
    """On the user's frame, lanes 1 and 2 are measured over the same rows, a shoulder below a
    band (under the 250 and 382 bands) joins it rather than stacking a second box against it, and
    a bump on the smear below 382 that rises less than the noise threshold (~467) is not a band.
    """
    from karcytics_plugins.gel_blot.analysis.model.geometry import Rect
    from karcytics_plugins.gel_blot.analysis.model.plan import LoadingPlan
    from karcytics_plugins.gel_blot.analysis.session import BlotSession

    session = BlotSession()
    session.open_image(
        real_image(CHEMI),
        plan=LoadingPlan.from_rows([["Name", "Kind"], ["1", "Sample"], ["2", "Sample"],
                                    ["L", "Ladder"]]),
    )  # fmt: skip
    session.images.auto_orient()
    session.images.crop(Rect(103, 121, 358, 526))
    m = session.membrane
    rows = [[(b.top, b.bottom) for b in m.lane_bands(lane)] for lane in (0, 1)]
    assert rows[0] == rows[1]
    assert all(above[1] < below[0] for above, below in zip(rows[0], rows[0][1:], strict=False))
    assert [b.position for b in m.lane_bands(0)] == pytest.approx(
        (154, 249, 324, 382, 519, 597), abs=6
    )
    big = next(b for b in m.lane_bands(0) if abs(b.position - 382) <= 6)
    assert big.bottom - big.top < 60  # the band, not the smear under it


def test_the_ponceau_photo_membrane_is_found_and_squared_up(real_image):  # 4.2
    from karcytics_plugins.gel_blot.analysis import membrane_photo as mp
    from karcytics_plugins.gel_blot.analysis.model.image import BlotImage

    image = BlotImage.from_file(real_image("ponceau_photo_01.jpg"))
    corners = mp.find_corners(image.raw.mean(axis=2))
    assert corners is not None
    h, w = image.shape
    quad = np.array(corners)
    area = mp._quad_area(quad) / (h * w)
    assert 0.25 < area < 0.6  # a sheet on the bench, not the whole photo
    sides = np.hypot(*(quad - np.roll(quad, -1, axis=0)).T)
    assert sides[0] == pytest.approx(sides[2], rel=0.1) and sides[1] == pytest.approx(
        sides[3], rel=0.1
    )


def test_dust_on_the_chemi_image_is_found_only_as_a_few_specks(real_image):  # 4.8
    from karcytics_plugins.gel_blot.analysis.session import BlotSession, specks

    session = BlotSession()
    session.open_image(real_image("western_chemi_01.png"))
    found = specks(session)
    assert 1 <= len(found) <= 8  # a few black dots, not the bands
    assert all(r.width <= 20 and r.height <= 20 for r in found)

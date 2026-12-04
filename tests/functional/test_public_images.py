"""Real imager exports, openly licensed (tests/data/public/manifest.json credits each).

Fetched by ``scripts/fetch_public_images.py``; each test skips when its image
is absent. They check what synthetic blots can't: real file formats, real
membranes in real trays, real lane spacing. They assert what the software
should get right, never the biology.
"""

import numpy as np
import pytest

from karcytics_plugins.gel_blot.analysis import membrane_photo as mp
from karcytics_plugins.gel_blot.analysis.model.geometry import Rect
from karcytics_plugins.gel_blot.analysis.model.image import BlotImage, ImageRole
from karcytics_plugins.gel_blot.analysis.model.placement import PlaceMethod
from karcytics_plugins.gel_blot.analysis.session import BlotSession

pytestmark = pytest.mark.functional


def _open(path):
    session = BlotSession()
    session.open_image(path)
    return session


# ── Typhoon .gel ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("name", ["typhoon_phosphor_dots.gel", "typhoon_cy5_emsa.gel"])
def test_typhoon_gel_files_open_as_linear_signal(public_image, name):
    image = BlotImage.from_file(public_image(name))
    assert image.raw.dtype == np.float64 and 0.0 <= image.raw.min() and image.raw.max() <= 1.0
    assert image.full_scale == 1.0
    # square-root storage undone: the background is a far smaller share of full scale than stored
    assert np.median(image.raw) < 0.05


def test_the_emsa_gel_lanes_follow_its_narrow_comb(public_image):
    """~18 narrow lanes, the left half far brighter, a dark smear beside them (cropped to the gel)."""
    session = _open(public_image("typhoon_cy5_emsa.gel"))
    session.images.crop(Rect(300, 830, 1310, 1500))
    lanes = session.membrane.lanes.lanes
    assert len(lanes) >= 12
    centres = np.array([(lane.left + lane.right) / 2 for lane in lanes])
    gaps = np.diff(centres)
    assert np.median(gaps) == pytest.approx(
        66, abs=8
    )  # the gel's lane pitch (measured by eye: ~66 px)


# ── Syngene G:box, LZW TIFF, membrane in a tray ──────────────────────────


@pytest.mark.parametrize("name", ["gbox_chemi_lzw.tif", "gbox_chemi_loading_lzw.tif"])
def test_lzw_chemi_exports_open_as_one_colour_picture(public_image, name):
    image = BlotImage.from_file(public_image(name))
    assert image.raw.dtype == np.uint8 and image.raw.shape[2] == 3  # alpha dropped
    assert image.channel_names == ["Red", "Green", "Blue"] and not image.separate_channels


def test_the_membrane_is_found_in_its_tray_and_read_the_right_way_round(public_image):
    session = _open(public_image("gbox_chemi_lzw.tif"))
    assert session.images.find_corners()
    entry = session.membrane.image
    h, w = session.derive.raw_image_at(session.membrane, 0).shape
    share = mp._quad_area(np.array(entry.corners)) / (h * w)
    assert 0.1 < share < 0.3  # the membrane, not the tray around it
    assert session.measured().dark_bands  # dark bands, once the grey tray is out of the picture
    assert len(session.membrane.lanes) == 7  # the ladder and six sample lanes


def test_two_blots_of_one_gel_give_the_same_lanes(public_image):
    """The target and its loading control were blotted from the same gel and lanes."""
    lanes = []
    for name in ("gbox_chemi_lzw.tif", "gbox_chemi_loading_lzw.tif"):
        session = _open(public_image(name))
        session.images.find_corners()
        lanes.append([(lane.left + lane.right) / 2 for lane in session.membrane.lanes.lanes])
    assert len(lanes[0]) == len(lanes[1])
    assert lanes[0] == pytest.approx(lanes[1], abs=30)


# ── LI-COR Odyssey: float16 channels, an RGB overlay ─────────────────────


@pytest.mark.parametrize("name", ["odyssey_700.tif", "odyssey_800.tif"])
def test_odyssey_float_channels_are_not_read_as_saturated(public_image, name):
    session = _open(public_image(name))
    image = session.blot_image()
    assert image.raw.dtype == np.float16 and image.full_scale > 100  # intensities, not shares
    assert int(session.measured().saturated.sum()) == 0
    assert not session.measured().dark_bands  # fluorescence: light bands on a dark membrane


def test_the_700_channel_lines_up_on_the_800_as_the_same_framing(public_image):
    session = _open(public_image("odyssey_800.tif"))
    assert session.other_images.add(str(public_image("odyssey_700.tif")), role=ImageRole.SIGNAL)
    placement = session.membrane.images[1].placement
    assert placement is not None and placement.method == PlaceMethod.FRAMING
    assert abs(placement.matrix[2]) < 2 and abs(placement.matrix[5]) < 2  # one scan: no shift


def test_an_rgb_overlay_opens_as_one_picture(public_image):
    session = _open(public_image("odyssey_overlay_rgb.tif"))
    assert len(session.membrane.images) == 1


# ── A raw 16-bit strip with touching lanes, and its white-light marker image ──


def test_a_strip_of_touching_lanes_is_found_with_the_plan_count(public_image):
    from karcytics_plugins.gel_blot.analysis.model.plan import LoadingPlan

    session = BlotSession()
    plan = LoadingPlan.from_rows([["Name"]] + [[str(i)] for i in range(12)])
    session.open_image(public_image("chemi_strip_16bit.tif"), plan=plan)
    assert session.blot_image().bit_depth == 16 and not session.measured().dark_bands
    session.images.crop(Rect(180, 380, 880, 140))
    centres = [(lane.left + lane.right) / 2 for lane in session.membrane.lanes.lanes]
    assert len(centres) == 12
    assert np.median(np.diff(centres)) == pytest.approx(75, abs=6)  # the strip's lane pitch, by eye


def test_the_marker_image_lines_up_as_the_same_framing(public_image):
    session = _open(public_image("chemi_strip_16bit.tif"))
    assert session.other_images.add(
        str(public_image("chemi_strip_marker.tif")), role=ImageRole.MARKER
    )
    placement = session.membrane.images[1].placement
    assert placement is not None and placement.method == PlaceMethod.FRAMING

"""Several images of one membrane: adding a stain, lining it up, normalising to its whole lanes."""

import math

import numpy as np
import pytest
import tifffile
from skimage.transform import AffineTransform, warp

from karcytics_plugins.gel_blot.analysis import export
from karcytics_plugins.gel_blot.analysis.model.exposure import exposure_in
from karcytics_plugins.gel_blot.analysis.model.image import ImageRole
from karcytics_plugins.gel_blot.analysis.model.membrane import Membrane
from karcytics_plugins.gel_blot.analysis.model.placement import Placement, PlaceMethod
from karcytics_plugins.gel_blot.analysis.model.plan import LoadingPlan
from karcytics_plugins.gel_blot.analysis.session import BlotSession
from karcytics_plugins.gel_blot.analysis.synthetic import (
    BlotSpec,
    make_blot,
    sample_loading,
    sample_plan_rows,
    sample_spec,
    total_protein_spec,
    write_sample,
)

pytestmark = pytest.mark.functional

LOADING = (0.0, 0.8, 1.2, 1.0, 0.7, 1.3, 1.0)  # lane 0 is the ladder


def _stain(tmp_path, loading=LOADING, name="ponceau.tif"):
    blot = make_blot(total_protein_spec(sample_spec(), loading))
    return blot, blot.write_tiff(tmp_path / name)


@pytest.fixture
def session(tmp_path):
    s = BlotSession()
    s.open_image(write_sample(tmp_path), plan=LoadingPlan.from_rows(sample_plan_rows()))
    return s


def _relative(totals: dict[int, float], lanes=range(1, 7)) -> list[float]:
    mean = np.mean([totals[i] for i in lanes])
    return [totals[i] / mean for i in lanes]


def test_a_same_framed_stain_lines_up_by_itself(session, tmp_path):
    _, path = _stain(tmp_path)
    assert session.other_images.add(str(path))
    entry = session.membrane.images[1]
    assert entry.role == ImageRole.TOTAL_PROTEIN
    assert entry.placement is not None and entry.placement.method == PlaceMethod.FRAMING
    assert max(map(abs, entry.placement.shift)) < 0.5


def test_a_sideways_shift_is_found_from_the_lanes_and_the_rest_nudged(session, tmp_path):
    blot = make_blot(total_protein_spec(sample_spec(), LOADING))
    path = tmp_path / "moved.tif"
    tifffile.imwrite(path, np.roll(np.roll(blot.image, 6, axis=0), -4, axis=1))
    session.other_images.add(str(path))
    assert session.membrane.images[1].placement.shift == pytest.approx((4, 0), abs=0.5)
    session.other_images.nudge(1, 0, -6)
    assert session.membrane.images[1].placement.shift == pytest.approx((4, -6), abs=0.5)


def test_total_protein_counts_the_whole_lane(session, tmp_path):
    blot, path = _stain(tmp_path)
    session.other_images.add(str(path))
    totals = session.lane_totals()
    assert totals is not None and not totals.clipped
    assert _relative(totals.values) == pytest.approx(_relative(blot.lane_total), rel=0.03)


def test_normalising_to_total_protein_divides_by_each_lanes_load(session, tmp_path):
    session.other_images.add(str(_stain(tmp_path, sample_loading())[1]))
    assert session.apply_fix("total_protein")
    assert session.loading_label() == "total protein (ponceau.tif)"
    loading = session.results().frame.drop_duplicates("lane").set_index("lane")["loading"]
    expected = dict(zip(range(1, 7), _relative(dict(enumerate(sample_loading()))), strict=True))
    assert loading.to_dict() == pytest.approx(expected, rel=0.05)
    # Going back to a loading-control row switches the method back.
    session.apply_fix("loading:GAPDH")
    assert session.method("normalize")[0].id == "loading_target"


def test_landmarks_line_up_a_turned_mirrored_photo(session, tmp_path):
    blot = make_blot(total_protein_spec(sample_spec(), LOADING))
    h, w = blot.image.shape
    # The photo: mirrored, turned 4°, 1.3× larger, moved. `truth` maps photo → membrane.
    truth = AffineTransform(
        scale=(1 / 1.3, 1 / 1.3), rotation=math.radians(4), translation=(30, -12)
    )
    truth = AffineTransform(
        matrix=truth.params
        @ np.diag([-1.0, 1.0, 1.0])
        @ AffineTransform(translation=(-w * 1.3, 0)).params
    )
    photo = warp(
        blot.image.astype(float),
        truth,
        output_shape=(int(h * 1.5), int(w * 1.5)),
        cval=float(blot.image.max()),
        preserve_range=True,
    )
    path = tmp_path / "photo.tif"
    tifffile.imwrite(path, photo.astype(np.uint16))
    session.other_images.add(str(path))
    entry = session.membrane.images[1]
    assert entry.placement is None  # framed differently: it waits for landmarks
    assert any("isn't lined up" in i.message for i in session.issues())
    photo_points = np.array([[60.0, 40.0], [300.0, 80.0], [120.0, 400.0], [420.0, 380.0]])
    pairs = tuple((*p, *truth(p)[0]) for p in photo_points)
    assert session.other_images.place(1, pairs)
    placement = session.membrane.images[1].placement
    assert placement.mirrored and placement.residual < 0.01
    totals = session.lane_totals()
    assert _relative(totals.values) == pytest.approx(_relative(blot.lane_total), rel=0.05)


def test_an_unplaced_stain_is_never_used(session, tmp_path):
    session.other_images.add(str(_stain(tmp_path)[1]))
    session.other_images.clear_placement(1)
    session.normalise_by("total_protein")
    assert session.lane_totals() is None and session.loading_label() == ""
    assert any("needs a total-protein image" in i.message for i in session.issues())


def test_adding_and_removing_images_are_undo_steps(session, tmp_path):
    before = session.membrane
    session.other_images.add(str(_stain(tmp_path)[1]))
    session.other_images.set_role(1, ImageRole.MARKER)
    session.other_images.set_exposure(1, 2.5)
    assert session.membrane.images[1].exposure_s == 2.5
    assert not session.other_images.remove(0)  # the measured image stays
    assert session.other_images.remove(1) and len(session.membrane.images) == 1
    for _ in range(4):
        session.undo()
    assert session.membrane == before


def test_placements_survive_a_round_trip(session, tmp_path):
    session.other_images.add(str(_stain(tmp_path)[1]))
    m = session.membrane
    assert Membrane.from_dict(m.to_dict()) == m
    assert Placement.from_dict(Placement().to_dict()) == Placement()


def test_the_methods_sheet_records_every_image(session, tmp_path):
    session.other_images.add(str(_stain(tmp_path)[1]))
    rows = dict(export.methods_frame(session).itertuples(index=False))
    assert rows["Total protein placement"].startswith("same framing")
    assert len(rows["Total protein SHA-256"]) == 64


def test_a_saturated_stain_is_flagged(session, tmp_path):
    spec = total_protein_spec(sample_spec(), LOADING)
    path = make_blot(BlotSpec(**{**spec.__dict__, "exposure_gain": 6.0})).write_tiff(
        tmp_path / "hot.tif"
    )
    session.other_images.add(str(path))
    session.normalise_by("total_protein")
    assert session.lane_totals().clipped
    assert any("stain is saturated" in i.message for i in session.issues())


@pytest.mark.parametrize(
    ("text", "seconds"),
    [
        ("Exposure: 30 s", 30.0),
        ("ExposureTime=250 ms", 0.25),
        ("exposure 2 min", 120.0),
        ("Gain 4", None),
    ],
)
def test_exposure_is_read_from_the_files_text(text, seconds):
    assert exposure_in(text) == seconds

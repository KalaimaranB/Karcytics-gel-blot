"""Naming a row of bands: what it keeps, and when it becomes the loading control."""

import pytest

from karcytics_plugins.gel_blot.analysis.model.bands import Target, TargetRole
from karcytics_plugins.gel_blot.analysis.model.image import ImageRole
from karcytics_plugins.gel_blot.analysis.model.plan import LoadingPlan
from karcytics_plugins.gel_blot.analysis.session import BlotSession
from karcytics_plugins.gel_blot.analysis.synthetic import Band, BlotSpec, make_blot

pytestmark = pytest.mark.functional


def _spec(gain):
    bands = tuple(Band(i, "S", 60, a, 3.0) for i, a in enumerate((0.3, 0.6, 0.9)))
    bands += tuple(Band(i, "F", 30, a, 3.0) for i, a in enumerate((0.1, 0.1, 0.1)))
    return BlotSpec(n_lanes=3, bands=bands, exposure_gain=gain, noise=0.002, seed=4)


@pytest.fixture
def two_exposures(tmp_path):
    long, short = make_blot(_spec(1.6)), make_blot(_spec(0.4))
    session = BlotSession()
    rows = [["Name"], ["A"], ["B"], ["C"]]
    session.open_image(long.write_tiff(tmp_path / "long.tif"), plan=LoadingPlan.from_rows(rows))
    assert session.other_images.add(
        str(short.write_tiff(tmp_path / "short.tif")), role=ImageRole.SIGNAL
    )
    return session, long


def _row(session, name):
    return next(t for t in session.band_table().rows if t.name == name)


def _unnamed_row(session, y):
    return next(t for t in session.band_table().rows if not t.named and t.top <= y < t.bottom)


def test_renaming_a_row_keeps_the_image_it_is_measured_on(two_exposures):
    session, blot = two_exposures
    y = round(blot.band_y[(0, "S")])
    session.bands.name_target(Target("S", y - 10, y + 10))
    assert session.bands.measure_on("S", 1)
    on = _row(session, "S").on
    assert on
    assert session.bands.name_row(_row(session, "S"), "p-ERK", 44.0)
    renamed = _row(session, "p-ERK")
    assert renamed.on == on and renamed.expected_kda == 44.0
    assert [t.name for t in session.membrane.targets] == ["p-ERK"]


def test_a_row_first_named_for_a_housekeeping_protein_is_the_loading_control(two_exposures):
    session, blot = two_exposures
    y = round(blot.band_y[(0, "F")])
    assert session.bands.name_row(_unnamed_row(session, y), "GAPDH")
    assert _row(session, "GAPDH").role is TargetRole.LOADING


def test_renaming_keeps_the_role_the_user_chose(two_exposures):
    session, blot = two_exposures
    y = round(blot.band_y[(0, "F")])
    session.bands.name_target(Target("F", y - 10, y + 10, role=TargetRole.TARGET))
    assert session.bands.name_row(_row(session, "F"), "GAPDH")
    assert _row(session, "GAPDH").role is TargetRole.TARGET


def test_a_blank_name_names_nothing(two_exposures):
    session, blot = two_exposures
    row = _unnamed_row(session, round(blot.band_y[(0, "F")]))
    assert not session.bands.name_row(row, "   ")
    assert not session.membrane.targets

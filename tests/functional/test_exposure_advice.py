"""An exposure series: each target measured on the longest exposure that doesn't saturate it (4.7)."""

import pytest

from karcytics_plugins.gel_blot.analysis.exposure_advice import advise
from karcytics_plugins.gel_blot.analysis.model.bands import Target, TargetRole
from karcytics_plugins.gel_blot.analysis.model.image import ImageRole
from karcytics_plugins.gel_blot.analysis.model.membrane import Normalization
from karcytics_plugins.gel_blot.analysis.model.plan import LoadingPlan
from karcytics_plugins.gel_blot.analysis.session import BlotSession
from karcytics_plugins.gel_blot.analysis.synthetic import Band, BlotSpec, make_blot

pytestmark = pytest.mark.functional

STRONG = (0.3, 0.6, 0.9)  # saturates on the long exposure
FAINT = (0.04, 0.08, 0.12)


def _spec(gain):
    bands = tuple(Band(i, "S", 60, a, 3.0) for i, a in enumerate(STRONG))
    bands += tuple(Band(i, "F", 30, a, 3.0) for i, a in enumerate(FAINT))
    return BlotSpec(n_lanes=3, bands=bands, exposure_gain=gain, noise=0.002, seed=4)


@pytest.fixture
def series(tmp_path):
    long, short = make_blot(_spec(1.6)), make_blot(_spec(0.4))
    session = BlotSession()
    rows = [["Name"], ["A"], ["B"], ["C"]]
    session.open_image(long.write_tiff(tmp_path / "long.tif"), plan=LoadingPlan.from_rows(rows))
    session.images  # the long exposure is measured
    assert session.other_images.add(
        str(short.write_tiff(tmp_path / "short.tif")), role=ImageRole.SIGNAL
    )
    session.other_images.set_exposure(0, 60.0)
    session.other_images.set_exposure(1, 15.0)
    for name, key in (("S", (0, "S")), ("F", (0, "F"))):
        y = round(long.band_y[key])
        role = TargetRole.LOADING if name == "F" else TargetRole.TARGET
        session.bands.name_target(Target(name, y - 10, y + 10, role=role))
    return long, short, session


def test_the_strong_target_goes_to_the_short_exposure_and_the_faint_one_stays(series):
    _, _, session = series
    advice = {a.target: a for a in advise(session.membrane, session.derive)}
    assert advice["S"].needed and advice["S"].saturated_now and advice["S"].best == 1
    assert not advice["F"].needed  # clear on the long exposure, where it is brightest


def test_measuring_on_the_short_exposure_gives_true_unsaturated_folds(series):
    long, short, session = series
    (issue,) = [i for i in session.issues() if i.fix.startswith("measure_on:S:")]
    assert session.apply_fix(issue.fix)
    frame = session.band_table().frame
    strong = frame[frame["target"] == "S"].sort_values("lane")
    assert not strong["saturated"].any() and (strong["image"] != "").all()
    folds = (strong["area"] / strong["area"].iloc[0]).tolist()
    assert folds == pytest.approx([1.0, 2.0, 3.0], rel=0.05)
    assert not [i for i in session.issues() if i.fix.startswith("measure_on:S:")]


def test_a_target_and_its_loading_control_can_sit_on_different_exposures(series):
    _, _, session = series
    session.apply_fix(next(i.fix for i in session.issues() if i.fix.startswith("measure_on:S:")))
    session.set_normalization(Normalization("F", 0))
    results = session.results().frame.set_index(["lane", "target"])
    # S rises 1:2:3 and F (the loading control, long exposure) 1:2:3 as well: normalised, flat
    assert results.loc[(2, "S"), "fold_change"] == pytest.approx(1.0, rel=0.08)

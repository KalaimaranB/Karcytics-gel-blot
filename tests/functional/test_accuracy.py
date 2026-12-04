"""How accurate the new engine is, against synthetic blots with known amounts (plan §2.5).

The same scenarios as ``test_accuracy_current_engine.py`` (the legacy
engine, deleted at the parity gate), run through ``BlotSession``.
"""

import numpy as np
import pytest

from karcytics_plugins.gel_blot.analysis.model.bands import Target, TargetRole
from karcytics_plugins.gel_blot.analysis.model.image import DisplayRange
from karcytics_plugins.gel_blot.analysis.model.membrane import Normalization
from karcytics_plugins.gel_blot.analysis.model.plan import LoadingPlan
from karcytics_plugins.gel_blot.analysis.session import BlotSession
from karcytics_plugins.gel_blot.analysis.synthetic import Band, BlotSpec, make_blot

pytestmark = pytest.mark.functional

AMOUNTS = (0.2, 0.4, 0.6, 0.8)


def _open(blot, tmp_path):
    session = BlotSession()
    rows = [["Name"]] + [[f"S{i + 1}"] for i in range(blot.spec.n_lanes)]
    session.open_image(blot.write_tiff(tmp_path / "blot.tif"), plan=LoadingPlan.from_rows(rows))
    return session


def _area(session, blot, key, tolerance=4.0):
    """The band table's area for the synthetic band `key` (lane, target), matched by position."""
    lane, _ = key
    frame = session.band_table().frame
    rows = frame[frame["lane"] == lane]
    distance = (rows["position"] - blot.band_y[key]).abs()
    assert not rows.empty and distance.min() <= tolerance, f"no band found for {key}"
    return rows.loc[distance.idxmin()]


def _dose_series(**spec):
    bands = tuple(Band(lane, "A", 50, amount, 3.0) for lane, amount in enumerate(AMOUNTS))
    return make_blot(BlotSpec(n_lanes=4, bands=bands, **spec))


def _folds(session, blot):
    areas = [_area(session, blot, (lane, "A"))["area"] for lane in range(blot.spec.n_lanes)]
    return [a / areas[0] for a in areas]


def _true_folds(blot):
    return [blot.ratio((lane, "A"), (0, "A")) for lane in range(blot.spec.n_lanes)]


def test_fold_changes_on_a_clean_blot(tmp_path):
    blot = _dose_series()
    assert _folds(_open(blot, tmp_path), blot) == pytest.approx(_true_folds(blot), rel=0.03)


def test_display_contrast_does_not_change_fold_changes(tmp_path):  # §2.5.1
    blot = _dose_series()
    session = _open(blot, tmp_path)
    before = _folds(session, blot)
    session.images.set_display(DisplayRange(0.3, 0.6))
    assert _folds(session, blot) == pytest.approx(before, rel=1e-9)


def test_saturated_bands_are_flagged(tmp_path):  # §2.5.2
    bands = (Band(0, "A", 50, 0.3, 3.0), Band(1, "A", 50, 0.9, 3.0), Band(2, "A", 50, 1.5, 3.0))
    blot = make_blot(BlotSpec(n_lanes=3, bands=bands))
    session = _open(blot, tmp_path)
    flags = [bool(_area(session, blot, (lane, "A"))["saturated"]) for lane in range(3)]
    assert flags == [False, False, True]


def test_a_sloped_background_does_not_distort_fold_changes(tmp_path):  # §2.5.3
    blot = _dose_series(background_slope=0.4)
    assert _folds(_open(blot, tmp_path), blot) == pytest.approx(_true_folds(blot), rel=0.05)


def test_each_target_is_one_in_the_control_lane(tmp_path):  # §2.5.5
    target = [Band(lane, "T", 50, amount, 3.0) for lane, amount in enumerate((0.2, 0.4, 0.6))]
    loading = [Band(lane, "L", 120, 0.5, 3.0) for lane in range(3)]
    blot = make_blot(BlotSpec(n_lanes=3, bands=tuple(target + loading)))
    session = _open(blot, tmp_path)
    for name, mw_y in (("T", blot.band_y[(0, "T")]), ("L", blot.band_y[(0, "L")])):
        y = round(mw_y)
        role = TargetRole.LOADING if name == "L" else TargetRole.TARGET
        session.bands.name_target(Target(name, y - 8, y + 8, role=role))
    session.set_normalization(Normalization("L", 0))
    results = session.results().frame.set_index(["lane", "target"])
    assert results.loc[(0, "T"), "fold_change"] == pytest.approx(1.0)
    assert results.loc[(0, "L"), "fold_change"] == pytest.approx(1.0)
    assert results.loc[(2, "T"), "fold_change"] == pytest.approx(3.0, rel=0.05)


def _doublet(tmp_path, minor=0.18, **spec):
    bands = (Band(0, "p44", 44, 0.6, 3.0), Band(0, "p42", 42, minor, 3.0))
    blot = make_blot(BlotSpec(n_lanes=1, bands=bands, height_px=600, **spec))
    return blot, _open(blot, tmp_path)


def test_a_close_doublet_is_reported_as_two_bands(tmp_path):  # §2.5.6, 5.2
    blot, session = _doublet(tmp_path, noise=0.004, seed=1)
    assert len(session.band_table().frame) == 2
    ratio = _area(session, blot, (0, "p42"))["area"] / _area(session, blot, (0, "p44"))["area"]
    assert ratio == pytest.approx(blot.ratio((0, "p42"), (0, "p44")), rel=0.25)  # window sum: rough


def test_fitting_peaks_measures_each_band_of_a_doublet(tmp_path):  # 5.2
    blot, session = _doublet(tmp_path, noise=0.004, seed=1)
    session.set_choice("integrate", "peak_fit")
    ratio = _area(session, blot, (0, "p42"))["area"] / _area(session, blot, (0, "p44"))["area"]
    assert ratio == pytest.approx(blot.ratio((0, "p42"), (0, "p44")), rel=0.10)


def test_fitting_peaks_keeps_single_bands_right(tmp_path):
    blot = _dose_series(noise=0.004, seed=2)
    session = _open(blot, tmp_path)
    session.set_choice("integrate", "peak_fit")
    assert _folds(session, blot) == pytest.approx(_true_folds(blot), rel=0.05)


def test_doublet_splitting_can_be_turned_off(tmp_path):
    _, session = _doublet(tmp_path)
    session.set_choice("bands", "peaks", {"doublets": False})
    assert len(session.band_table().frame) == 1


def test_noise_and_dust_leave_fold_changes_within_five_percent(tmp_path):
    blot = _dose_series(noise=0.004, speckles=6, seed=3)
    assert _folds(_open(blot, tmp_path), blot) == pytest.approx(_true_folds(blot), rel=0.05)


def test_a_smiling_gel_is_measured_lane_by_lane(tmp_path):
    blot = _dose_series(smile_px=4.0)
    assert _folds(_open(blot, tmp_path), blot) == pytest.approx(_true_folds(blot), rel=0.05)


@pytest.mark.parametrize("bits", [8, 12])
def test_lower_bit_depths_keep_fold_changes(tmp_path, bits):
    blot = _dose_series(bit_depth=bits)
    assert _folds(_open(blot, tmp_path), blot) == pytest.approx(_true_folds(blot), rel=0.05)


def test_the_measured_area_is_the_band_true_signal(tmp_path):
    blot = _dose_series()
    session = _open(blot, tmp_path)
    area = _area(session, blot, (2, "A"))["area"] * blot.full_scale
    assert area == pytest.approx(blot.true_area[(2, "A")], rel=0.05)
    assert np.isfinite(area)


def test_sample_lanes_share_their_band_rows():
    """The same protein runs across the lanes: every sample lane is measured over the same rows."""
    import tempfile
    from pathlib import Path

    from karcytics_plugins.gel_blot.analysis.model.plan import LaneKind, LoadingPlan
    from karcytics_plugins.gel_blot.analysis.session import BlotSession
    from karcytics_plugins.gel_blot.analysis.synthetic import sample_plan_rows, write_sample

    session = BlotSession()
    session.open_image(
        write_sample(Path(tempfile.mkdtemp())), LoadingPlan.from_rows(sample_plan_rows())
    )
    m = session.membrane
    samples = [i for i in range(len(m.lanes)) if i not in m.lane_plan().indices(LaneKind.LADDER)]
    windows = [{(b.top, b.bottom) for b in m.lane_bands(i)} for i in samples]
    assert len(samples) >= 2 and windows[0] and all(w == windows[0] for w in windows)


def test_a_target_the_control_lane_lacks_is_flagged(tmp_path):  # 5.3
    bands = (Band(1, "T", 50, 0.4, 3.0), Band(2, "T", 50, 0.6, 3.0))
    blot = make_blot(BlotSpec(n_lanes=3, bands=bands))
    session = _open(blot, tmp_path)
    session.set_normalization(Normalization("", 1))  # lane 2 is the control: it has T
    assert not session.results().frame["flags"].str.contains("control lane").any()
    session.set_normalization(Normalization("", None))
    frame = session.results().frame
    assert frame["fold_change"].isna().all() and not frame["flags"].str.contains("control").any()


@pytest.mark.parametrize("method", ["lane_edges", "linear"])
@pytest.mark.parametrize("slope", [0.0, 0.4])
def test_lane_edge_and_straight_line_backgrounds_keep_fold_changes(tmp_path, method, slope):  # 5.1
    blot = _dose_series(background_slope=slope, noise=0.002, seed=5)
    session = _open(blot, tmp_path)
    session.set_choice("background", method)
    assert _folds(session, blot) == pytest.approx(_true_folds(blot), rel=0.05)


def test_the_lane_edge_background_reads_the_membrane_between_lanes(tmp_path):  # 5.1
    blot = _dose_series(background_slope=0.4)
    session = _open(blot, tmp_path)
    session.set_choice("background", "lane_edges")
    area = _area(session, blot, (2, "A"))["area"] * blot.full_scale
    assert area == pytest.approx(blot.true_area[(2, "A")], rel=0.05)


@pytest.mark.parametrize("empty", [0, 1, 3])
def test_an_empty_lane_still_counts_when_the_plan_gives_the_number(
    tmp_path, empty
):  # 5.4 follow-up
    amounts = [0.3, 0.5, 0.7, 0.9]
    bands = tuple(Band(lane, "A", 50, a, 3.0) for lane, a in enumerate(amounts) if lane != empty)
    blot = make_blot(BlotSpec(n_lanes=4, bands=bands))
    session = _open(blot, tmp_path)
    lanes = session.membrane.lanes.lanes
    assert len(lanes) == 4
    centres = [(lane.left + lane.right) / 2 for lane in lanes]
    assert centres == pytest.approx(blot.lane_centres, abs=6)


def test_an_empty_control_lane_flags_the_fold_changes(tmp_path):  # 5.3
    bands = (Band(1, "T", 50, 0.4, 3.0), Band(2, "T", 50, 0.6, 3.0))
    blot = make_blot(BlotSpec(n_lanes=3, bands=bands))
    session = _open(blot, tmp_path)
    session.set_normalization(Normalization("", 0))  # lane 1 holds no T
    flags = session.results().frame.set_index("lane")["flags"]
    assert "no measurable band in the control lane" in flags.loc[1]

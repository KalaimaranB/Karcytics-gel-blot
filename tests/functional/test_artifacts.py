"""Specks of dust inside lanes: found, flagged, and excluded in one click (4.8)."""

import numpy as np
import pytest
from scipy import ndimage

from karcytics_plugins.gel_blot.analysis.artifacts import find_specks
from karcytics_plugins.gel_blot.analysis.model.plan import LoadingPlan
from karcytics_plugins.gel_blot.analysis.session import BlotSession, specks
from karcytics_plugins.gel_blot.analysis.synthetic import Band, BlotSpec, make_blot

pytestmark = pytest.mark.functional

AMOUNTS = (0.2, 0.4, 0.6, 0.8)


def _open(tmp_path, **spec):
    bands = tuple(Band(lane, "A", 50, amount, 3.0) for lane, amount in enumerate(AMOUNTS))
    bands += tuple(Band(lane, "B", 30, 0.5, 3.0) for lane in range(4))
    blot = make_blot(BlotSpec(n_lanes=4, bands=bands, noise=0.004, seed=3, **spec))
    session = BlotSession()
    rows = [["Name"]] + [[f"S{i + 1}"] for i in range(4)]
    session.open_image(blot.write_tiff(tmp_path / "blot.tif"), plan=LoadingPlan.from_rows(rows))
    return blot, session


def _specks_in_lanes(blot, session):
    lanes = session.membrane.lanes
    inside = np.zeros_like(blot.speckle_mask)
    for lane in lanes.lanes:
        inside[lanes.top : lanes.bottom, lane.left : lane.right] = True
    labels, count = ndimage.label(blot.speckle_mask & inside)
    return labels, count


def test_a_clean_blot_has_no_specks_even_on_its_bands(tmp_path):
    _, session = _open(tmp_path)
    assert specks(session) == []
    assert not [i for i in session.issues() if i.fix == "exclude_specks"]


def test_dust_inside_the_lanes_is_found(tmp_path):
    blot, session = _open(tmp_path, speckles=10)
    labels, count = _specks_in_lanes(blot, session)
    found = specks(session)
    hit = {
        labels[r.y : r.bottom, r.x : r.right].max()
        for r in found
        if labels[r.y : r.bottom, r.x : r.right].max()
    }
    # most specks; one on a strong band rises less than half its band and is left alone (by design)
    assert count >= 5 and len(hit) >= 0.75 * count
    assert len(found) <= count + 1  # and nearly nothing else


def test_excluding_the_specks_clears_the_issue_in_one_step(tmp_path):
    _, session = _open(tmp_path, speckles=10)
    (issue,) = [i for i in session.issues() if i.fix == "exclude_specks"]
    count = len(specks(session))
    assert session.apply_fix(issue.fix)
    assert len(session.membrane.image.exclusions) == count
    assert specks(session) == []
    session.undo()
    assert session.membrane.image.exclusions == ()


def test_the_finder_ignores_everything_outside_the_lanes():
    from karcytics_plugins.gel_blot.analysis.model.geometry import Lane, LaneGeometry

    signal = np.zeros((100, 100))
    signal[50:53, 80:83] = 1.0  # outside the only lane
    signal[20:23, 10:13] = 1.0  # inside it
    found = find_specks(signal, LaneGeometry((Lane(0, 40),), 0, 100))
    assert [(r.x, r.y) for r in found] == [(8, 18)]

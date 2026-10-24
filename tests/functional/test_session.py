"""BlotSession end to end on synthetic blots: open, edit, undo, results, save and load."""

import math

import numpy as np
import pytest

from karcytics_plugins.gel_blot.analysis.model.bands import Target, TargetRole
from karcytics_plugins.gel_blot.analysis.model.membrane import Normalization
from karcytics_plugins.gel_blot.analysis.model.plan import LaneKind, LaneSpec, LoadingPlan
from karcytics_plugins.gel_blot.analysis.pipeline import Stage
from karcytics_plugins.gel_blot.analysis.qc import Severity
from karcytics_plugins.gel_blot.analysis.session import BlotSession
from karcytics_plugins.gel_blot.analysis.state import GelBlotState
from karcytics_plugins.gel_blot.analysis.synthetic import Band, BlotSpec, make_blot, mw_to_y

pytestmark = pytest.mark.functional

AMOUNTS = (0.1, 0.2, 0.3, 0.4)  # target, lane by lane
SPEC = BlotSpec(
    n_lanes=4,
    bands=tuple(Band(i, "target", 75, a) for i, a in enumerate(AMOUNTS))
    + tuple(Band(i, "actin", 42, 0.2) for i in range(4)),
    noise=0.002,
)


@pytest.fixture
def blot():
    return make_blot(SPEC)


@pytest.fixture
def session(blot, tmp_path):
    s = BlotSession()
    s.open_image(blot.write_tiff(tmp_path / "blot.tif"))
    return s


def _window(kda: float, half: int = 8) -> tuple[int, int]:
    y = round(mw_to_y(SPEC, kda))
    return y - half, y + half


def test_opening_finds_every_lane_and_band(session, blot):
    m = session.membrane
    assert len(m.lanes) == 4
    for lane in range(4):
        rows = sorted(b.position for b in m.lane_bands(lane))
        expected = sorted(blot.band_y[(lane, t)] for t in ("target", "actin"))
        assert rows == pytest.approx(expected, abs=3)
    assert not session.history.can_undo()


def test_fold_change_against_the_control_lane_recovers_the_truth(session):
    top, bottom = _window(75)
    session.bands.name_target(Target("p-ERK", top, bottom, 75))
    top, bottom = _window(42)
    session.bands.name_target(Target("actin", top, bottom, 42, TargetRole.LOADING))
    session.set_normalization(Normalization(loading_target="actin", control_lane=0))
    results = session.results().frame
    perk = results[results["target"] == "p-ERK"].sort_values("lane")
    assert perk["fold_change"].tolist() == pytest.approx(
        [a / AMOUNTS[0] for a in AMOUNTS], rel=0.05
    )
    assert not results["saturated"].any()


def test_unnamed_bands_still_get_results(session):
    results = session.results().frame
    assert len(results) == 8 and not results["named"].any()
    assert results["normalized"].notna().all()


def test_ladder_lanes_get_no_result(session):
    session.set_plan(
        LoadingPlan((LaneSpec("Ladder", LaneKind.LADDER), LaneSpec(), LaneSpec(), LaneSpec()))
    )
    assert 0 not in session.results().frame["lane"].tolist()


def test_contrast_never_changes_a_number(session):
    from karcytics_plugins.gel_blot.analysis.model.image import DisplayRange

    before = session.results().frame["area"].tolist()
    session.images.set_display(DisplayRange(0.2, 0.4))
    assert session.results().frame["area"].tolist() == before


def test_editing_lanes_refinds_bands_but_keeps_the_users_own(session, blot):
    y = round(blot.band_y[(3, "target")]) + 30
    assert session.bands.add(3, y, snap=False)
    session.lanes.merge(0)
    m = session.membrane
    assert len(m.lanes) == 3
    assert [b for b in m.bands if b.manual] and all(b.lane < 3 for b in m.bands)


def test_every_edit_is_one_undo_step(session):
    original = session.membrane
    session.lanes.split(int(original.lanes.lanes[0].centre))
    session.bands.remove(1, session.membrane.lane_bands(1)[0].position)
    assert session.undo() and session.undo()
    assert session.membrane == original
    assert session.redo()
    assert len(session.membrane.lanes) == 5


def test_listeners_hear_which_stages_changed(session):
    heard = []
    session.add_listener(heard.append)
    session.set_normalization(Normalization(control_lane=1))
    assert heard[-1] == {Stage.NORMALIZE, Stage.COMPARE}
    session.images.turn(0)  # nothing changes, nothing heard
    assert len(heard) == 1


def test_changing_the_band_method_refinds_bands(session):
    before = len(session.membrane.bands)
    session.set_choice("bands", "peaks", {"min_snr": 1000.0})
    assert len(session.membrane.bands) < before
    issues = session.issues()
    assert (
        any(i.stage == Stage.BANDS and i.fix == "find_bands" for i in issues)
        or session.membrane.bands
    )


def test_a_plan_with_another_lane_count_is_flagged_and_fixed(session):
    session.set_plan(LoadingPlan(tuple(LaneSpec(f"L{i}") for i in range(3))))
    mismatch = [i for i in session.issues() if i.fix == "find_lanes"]
    assert mismatch and mismatch[0].severity is Severity.WARNING
    session.apply_fix("find_lanes")
    assert len(session.membrane.lanes) == 3


def test_saturated_bands_are_flagged(tmp_path):
    hot = make_blot(BlotSpec(n_lanes=2, bands=(Band(0, "t", 50, 0.3), Band(1, "t", 50, 2.0))))
    s = BlotSession()
    s.open_image(hot.write_tiff(tmp_path / "hot.tif"))
    s.set_plan(
        LoadingPlan((LaneSpec("low"), LaneSpec("high")))
    )  # the legacy finder merges these (§2.5.7)
    s.lanes.find()
    table = s.band_table().frame
    assert table[table["lane"] == 1]["saturated"].any()
    assert not table[table["lane"] == 0]["saturated"].any()
    assert any("saturated" in i.message for i in s.issues())
    worst, messages, done = s.stage_state(Stage.BANDS)
    assert worst is Severity.WARNING and done and messages


def test_save_and_load_give_the_same_numbers(session, tmp_path):
    session.bands.name_target(Target("p-ERK", *_window(75)))
    state = GelBlotState.from_dict(GelBlotState.of(session.membrane).to_dict())
    again = BlotSession()
    again.load(state.to_membrane())
    assert again.membrane == session.membrane
    a, b = session.results().frame, again.results().frame
    assert np.allclose(a["area"], b["area"])
    assert again.history.is_clean


def test_a_newer_format_is_refused():
    with pytest.raises(ValueError, match="newer"):
        GelBlotState(version=2).to_membrane()


def test_methods_paragraph_names_every_step(session):
    steps = session.methods_steps()
    assert len(steps) == 5
    assert any("otsu1979" in s.citations for s in steps)
    assert not math.isnan(len(steps))

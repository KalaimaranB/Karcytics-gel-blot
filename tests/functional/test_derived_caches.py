"""What the session works out is kept within bounds and not worked out twice.

These are what keep the panel quick on a full-size scan: the checklist
asks for every step's checks after each edit, so a slow input (the specks,
the exposure advice) must be found once per image and lanes, and only by
a check that reads it.
"""

import pytest

from karcytics_plugins.gel_blot.analysis import derive as derive_module
from karcytics_plugins.gel_blot.analysis.derive import CACHE_SIZES, Recent
from karcytics_plugins.gel_blot.analysis.model.bands import Target
from karcytics_plugins.gel_blot.analysis.model.geometry import Rect
from karcytics_plugins.gel_blot.analysis.model.plan import LoadingPlan
from karcytics_plugins.gel_blot.analysis.session import BlotSession, Opening
from karcytics_plugins.gel_blot.analysis.steps import StepId, checklist
from karcytics_plugins.gel_blot.analysis.synthetic import (
    Band,
    BlotSpec,
    make_blot,
    sample_plan_rows,
    sample_spec,
    write_sample,
)

pytestmark = pytest.mark.functional


@pytest.fixture
def session(tmp_path):
    s = BlotSession()
    s.open_image(write_sample(tmp_path), plan=LoadingPlan.from_rows(sample_plan_rows()))
    return s


@pytest.fixture
def dusty(tmp_path):
    """A blot with dust in its lanes."""
    bands = tuple(Band(lane, "A", 50, 0.2 + 0.2 * lane, 3.0) for lane in range(4))
    blot = make_blot(BlotSpec(n_lanes=4, bands=bands, noise=0.004, seed=3, speckles=10))
    s = BlotSession()
    s.open_image(blot.write_tiff(tmp_path / "dusty.tif"))
    return s


@pytest.fixture
def speck_searches(monkeypatch):
    """Each time the specks are looked for, the lanes they were looked for in."""
    searches = []
    real = derive_module.find_specks

    def counted(signal, lanes):
        searches.append(lanes)
        return real(signal, lanes)

    monkeypatch.setattr(derive_module, "find_specks", counted)
    return searches


def _speck_issue(session) -> bool:
    return any(i.fix == "exclude_specks" for i in session.issues())


# ── The caches ───────────────────────────────────────────────────────────


def test_a_recent_cache_forgets_what_was_used_longest_ago():
    cache: Recent[int] = Recent(2)
    cache.put("a", 1)
    cache.put("b", 2)
    assert cache.get("a") == 1  # now the most recent
    cache.put("c", 3)
    assert "b" not in cache and len(cache) == 2
    assert cache.get_or_make("a", lambda: 99) == 1


def test_many_edits_keep_every_cache_within_its_size(session):
    for i in range(CACHE_SIZES["measured"] + 3):
        session.images.exclude(Rect(30 + 8 * i, 40, 4, 4))
        session.issues()
    sizes = session.derive.cache_sizes()
    assert all(sizes[name] <= CACHE_SIZES[name] for name in sizes), sizes
    assert sizes["measured"] == CACHE_SIZES["measured"]  # it filled up, then forgot


def test_excluding_regions_does_not_turn_the_image_again(session, monkeypatch):
    session.images.straighten(1.5)  # a fine angle: resampling the image is the slow part
    assert session.measured() is not None
    turned = []
    real = derive_module.measure
    monkeypatch.setattr(derive_module, "measure", lambda im, e: turned.append(e) or real(im, e))
    for i in range(3):
        session.images.exclude(Rect(40 + 12 * i, 60, 4, 4))
        assert session.measured() is not None
    assert turned == []


def test_only_a_fine_angle_leaves_empty_corners_to_mask(session):
    session.images.turn(1)
    assert session.measured().inside is None
    session.images.straighten(1.5)
    assert session.measured().inside is not None


# ── Specks ───────────────────────────────────────────────────────────────


def test_specks_are_looked_for_once_per_image_and_lanes(session, speck_searches):
    session.issues()
    assert len(speck_searches) == 1
    session.bands.name_target(Target("p-AKT", 100, 120, 60))
    session.set_plan(LoadingPlan.from_rows([["Name"]] + [[f"L{i}"] for i in range(7)]))
    session.issues()
    assert len(speck_searches) == 1
    session.lanes.remove(0)
    session.issues()
    assert len(speck_searches) == 2


def test_a_checklist_without_the_speck_check_never_looks_for_specks(session, speck_searches):
    checklist(session, StepId.LANES)
    assert speck_searches == []
    checklist(session, StepId.CROP)
    assert len(speck_searches) == 1


def test_the_quality_inputs_are_made_once_per_membrane(session):
    first = session.qc_context()
    assert session.qc_context() is first
    session.bands.name_target(Target("p-AKT", 100, 120, 60))
    assert session.qc_context() is not first


def test_specks_found_in_the_background_reach_the_checks(dusty, speck_searches):
    dusty.specks.in_background = True
    assert not _speck_issue(dusty) and speck_searches == []  # not known yet: nothing said
    job = dusty.specks.job()
    assert job is not None
    dusty.specks.keep(job, job.run())
    assert _speck_issue(dusty)
    assert dusty.specks.job() is None  # known now


def test_specks_found_for_lanes_that_have_since_moved_are_not_used(dusty):
    dusty.specks.in_background = True
    job = dusty.specks.job()
    dusty.lanes.remove(0)
    dusty.specks.keep(job, job.run())
    assert not _speck_issue(dusty)
    assert dusty.specks.job() is not None  # the new lanes still need looking at


# ── Opening in two halves ────────────────────────────────────────────────


def test_preparing_an_open_leaves_the_session_alone_until_it_is_finished(session, tmp_path):
    before, seen = session.membrane, []
    session.add_listener(seen.append)
    path = make_blot(sample_spec()).write_tiff(tmp_path / "next.tif")
    opening = Opening.prepare(session.loader, path)
    assert session.membrane is before and seen == []
    session.open_image(opening)
    assert session.membrane == opening.membrane and session.membrane.image.path == str(path)
    assert session.membrane.lanes.lanes and seen

"""The step checklists, the group summaries and the exports, on the sample blot."""

import math

import pandas as pd
import pytest
from karcytics_sdk.plugin.citations import resolve

from karcytics_plugins.gel_blot.analysis import export
from karcytics_plugins.gel_blot.analysis.groups import group_labels, group_summary, summarise
from karcytics_plugins.gel_blot.analysis.model.bands import Target, TargetRole
from karcytics_plugins.gel_blot.analysis.model.plan import LoadingPlan
from karcytics_plugins.gel_blot.analysis.session import BlotSession
from karcytics_plugins.gel_blot.analysis.steps import (
    STEPS,
    Mark,
    StepId,
    checklist,
    needs_attention,
)
from karcytics_plugins.gel_blot.analysis.synthetic import (
    mw_to_y,
    sample_plan_rows,
    sample_spec,
    write_sample,
)

pytestmark = pytest.mark.functional


def _window(kda: float) -> tuple[int, int]:
    y = round(mw_to_y(sample_spec(), kda))
    return y - 8, y + 8


@pytest.fixture
def session(tmp_path):
    s = BlotSession()
    s.open_image(write_sample(tmp_path), LoadingPlan.from_rows(sample_plan_rows()))
    return s


@pytest.fixture
def named(session):
    session.bands.name_target(Target("p-AKT", *_window(60), 60))
    session.bands.name_target(Target("GAPDH", *_window(37), 37, TargetRole.LOADING))
    return session


def test_every_step_has_a_checklist(session):
    for step in STEPS:
        assert checklist(session, step.id), step.id


def test_unnamed_rows_need_attention_until_named(session, named):
    fresh = BlotSession()
    assert needs_attention(checklist(fresh, StepId.IMAGE))
    assert not needs_attention(checklist(named, StepId.PROTEINS))


def test_the_normalise_fixes_choose_the_loading_control_and_control_lane(named):
    items = checklist(named, StepId.NORMALISE)
    fixes = [i.fix for i in items if i.mark == Mark.WARN and i.fix]
    assert fixes == ["loading:GAPDH", "control:1"]
    for fix in fixes:
        assert named.apply_fix(fix)
    assert not needs_attention(checklist(named, StepId.NORMALISE))


def test_groups_come_from_the_plan_factors(session):
    groups = group_labels(session.membrane.plan)
    assert len(groups) == 2 and all(len(lanes) == 3 for lanes in groups.values())


def test_summary_statistics():
    s = summarise([1.0, 2.0, 3.0])
    assert s["n"] == 3 and s["mean"] == 2.0 and s["sd"] == 1.0
    assert math.isclose(s["ci_high"] - s["mean"], 4.302653 / math.sqrt(3), rel_tol=1e-5)


def test_the_treated_group_is_higher(named):
    named.apply_fix("loading:GAPDH")
    named.apply_fix("control:1")
    results = named.results().frame
    summary = group_summary(results, named.membrane.plan, "p-AKT", "fold_change")
    assert summary["ratio"].iloc[1] > 1.5


def test_the_workbook_has_every_sheet(named):
    sheets = export.workbook(named)
    assert list(sheets) == ["Results", "Groups", "Bands", "Lanes", "Methods", "QC"]
    assert sheets["Results"]["lane"].min() == 2  # the ladder (lane 1) has no result
    assert "Image SHA-256" in set(sheets["Methods"]["item"])


def test_writing_the_file_exports(named, tmp_path):
    files = export.write(named, set(export.AVAILABLE), tmp_path / "out", "blot")
    names = sorted(p.name for p in files)
    assert names == [
        "blot_methods.txt", "blot_profiles.csv", "blot_references.bib",
        "blot_results.csv", "blot_results.xlsx",
    ]  # fmt: skip
    assert set(pd.read_excel(tmp_path / "out" / "blot_results.xlsx", sheet_name=None)) == {
        "Results", "Groups", "Bands", "Lanes", "Methods", "QC",
    }  # fmt: skip


def test_any_file_export_brings_the_methods_and_references(named, tmp_path):  # 5.7
    named.apply_fix("total_protein")
    files = export.write(named, {export.ExportKind.TIDY}, tmp_path / "csv", "blot")
    assert sorted(p.name for p in files) == [
        "blot_methods.txt", "blot_references.bib", "blot_results.csv",
    ]  # fmt: skip
    bib = (tmp_path / "csv" / "blot_references.bib").read_text(encoding="utf-8")
    papers = resolve(export.citation_keys(named))
    assert any(c.key == "pillaikastoori2020" for c in papers)
    for paper in papers:
        assert (paper.doi or paper.title) in bib

"""ResultTable: fold change per target against the same target in the control lane (5.3)."""

import pandas as pd
import pytest

from karcytics_plugins.gel_blot.analysis.model.membrane import Normalization
from karcytics_plugins.gel_blot.analysis.model.plan import LoadingPlan
from karcytics_plugins.gel_blot.analysis.quantify import BAND_COLUMNS, BandTable
from karcytics_plugins.gel_blot.analysis.results import ResultTable
from karcytics_plugins.gel_blot.analysis.stages.normalize import NORMALIZERS


def _table(rows):
    records = [
        dict(zip(("lane", "target", "area"), r, strict=True))
        | {"named": True, "position": 0, "top": 0, "bottom": 1, "height": 1.0, "width": 1.0,
           "snr": 10.0, "saturated": False, "manual": False}
        for r in rows
    ]  # fmt: skip
    return BandTable(pd.DataFrame(records, columns=BAND_COLUMNS), [])


def _results(rows, control, loading=""):
    plan = LoadingPlan.from_rows([["Name"], ["a"], ["b"], ["c"]])
    method = "loading_target" if loading else "none"
    normalizer = NORMALIZERS.get(method)
    return ResultTable.build(
        _table(rows), plan, Normalization(loading, control), normalizer, NORMALIZERS.params(method)
    ).frame.set_index(["lane", "target"])


ROWS = [(0, "T", 1.0), (1, "T", 2.0), (2, "T", 4.0), (0, "L", 1.0), (1, "L", 2.0), (2, "L", 1.0)]


def test_each_target_is_compared_with_itself_in_the_control_lane():
    frame = _results(ROWS, control=0, loading="L")
    assert frame.loc[(1, "T"), "fold_change"] == pytest.approx(1.0)  # 2/2 against 1/1
    assert frame.loc[(2, "T"), "fold_change"] == pytest.approx(4.0)
    assert frame.loc[(2, "L"), "fold_change"] == pytest.approx(1.0)


def test_a_target_with_nothing_in_the_control_lane_is_flagged():
    frame = _results([(0, "T", 0.0), (1, "T", 2.0), (2, "T", 4.0)], control=0)
    assert frame.loc[(1, "T"), "fold_change"] != frame.loc[(1, "T"), "fold_change"]  # NaN
    assert "no measurable band in the control lane" in frame.loc[(1, "T"), "flags"]
    assert "control lane" not in _results(ROWS, control=0).loc[(1, "T"), "flags"]

"""What leaves the lab in an export: no local folders, and no text a spreadsheet would run."""

import csv
from pathlib import Path

import openpyxl
import pandas as pd
import pytest

from karcytics_plugins.gel_blot.analysis import export
from karcytics_plugins.gel_blot.analysis.model.bands import Target, TargetRole
from karcytics_plugins.gel_blot.analysis.model.plan import LoadingPlan
from karcytics_plugins.gel_blot.analysis.session import BlotSession
from karcytics_plugins.gel_blot.analysis.synthetic import (
    mw_to_y,
    sample_plan_rows,
    sample_spec,
    write_sample,
)

pytestmark = pytest.mark.functional

RISKY = '=HYPERLINK("https://example.invalid","click")'


def _window(kda: float) -> tuple[int, int]:
    y = round(mw_to_y(sample_spec(), kda))
    return y - 8, y + 8


@pytest.fixture
def session(tmp_path):
    rows = sample_plan_rows()
    rows[2][0] = RISKY  # the first sample lane (lane 1 is the ladder)
    s = BlotSession()
    s.open_image(write_sample(tmp_path / "private" / "folders"), LoadingPlan.from_rows(rows))
    s.bands.name_target(Target("p-AKT", *_window(60), 60))
    s.bands.name_target(Target("GAPDH", *_window(37), 37, TargetRole.LOADING))
    return s


def test_the_methods_sheet_names_images_by_file_name_only(session, tmp_path):
    rows = dict(export.methods_frame(session).itertuples(index=False))
    assert rows["Image"] == Path(session.membrane.image.path).name
    assert len(rows["Image SHA-256"]) == 64  # still traceable to the exact file
    assert not any(str(tmp_path) in str(v) for v in rows.values())


def test_a_name_a_spreadsheet_would_run_is_written_as_text(session, tmp_path):
    kinds = {export.ExportKind.TIDY, export.ExportKind.WORKBOOK}
    export.write(session, kinds, tmp_path / "out", "blot")

    with open(tmp_path / "out" / "blot_results.csv", newline="", encoding="utf-8") as handle:
        cells = [cell for row in csv.reader(handle) for cell in row]
    assert "'" + RISKY in cells and RISKY not in cells
    assert "+" in cells and "−" in cells  # factor levels stay as they are

    book = openpyxl.load_workbook(tmp_path / "out" / "blot_results.xlsx")
    written = [c for sheet in book for row in sheet.iter_rows() for c in row if c.value]
    assert not [c.coordinate for c in written if c.data_type == "f"]  # no formulas at all
    assert "'" + RISKY in {c.value for c in written}


def test_only_text_that_could_run_is_changed():
    frame = pd.DataFrame(
        {"=total": ["-2h", "+", "-5", "@user", "GAPDH"], "value": [-1.0, 2.0, 3.0, 4.0, 5.0]}
    )
    safe = export.spreadsheet_safe(frame)
    assert list(safe.columns) == ["'=total", "value"]
    assert safe["'=total"].tolist() == ["'-2h", "+", "-5", "'@user", "GAPDH"]
    assert safe["value"].tolist() == frame["value"].tolist()

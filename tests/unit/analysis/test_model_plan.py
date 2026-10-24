"""The loading plan: lanes, factor rows, spreadsheet paste in either orientation, CSV."""

import pytest

from karcytics_plugins.gel_blot.analysis.model.plan import LaneKind, LaneSpec, LoadingPlan

pytestmark = pytest.mark.unit


def test_lane_names_fall_back_to_numbers():
    plan = LoadingPlan((LaneSpec("Ctrl"), LaneSpec()))
    assert [plan.lane_name(i) for i in range(2)] == ["Ctrl", "Lane 2"]


def test_resizing_keeps_existing_lanes():
    plan = LoadingPlan((LaneSpec("A"),)).resized(3)
    assert len(plan) == 3 and plan.spec(0).name == "A"
    assert len(plan.resized(0)) == 0


def test_fill_repeats_levels_over_sample_lanes_only():
    plan = LoadingPlan(
        (LaneSpec(), LaneSpec(), LaneSpec(kind=LaneKind.LADDER), LaneSpec(), LaneSpec())
    )
    filled = plan.filled("LPS", ("−", "+"))
    assert [filled.spec(i).factor("LPS") for i in range(5)] == ["−", "+", "", "−", "+"]
    assert filled.factor_names == ("LPS",)
    blocks = plan.filled("LPS", ("−", "+"), block=2)
    assert [blocks.spec(i).factor("LPS") for i in (0, 1, 3, 4)] == ["−", "−", "+", "+"]


def test_removing_a_factor_clears_it_from_every_lane():
    plan = LoadingPlan((LaneSpec(),)).filled("LPS", ("+",)).without_factor("LPS")
    assert plan.factor_names == () and plan.spec(0).factors == ()


def test_paste_with_a_row_per_lane():
    text = "Lane\tName\tKind\tLPS\tReplicate\n1\tCtrl\tsample\t−\tA\n2\tLadder\tladder\t\t\n3\tLPS 1h\t\t+\tA"
    plan = LoadingPlan.from_text(text)
    assert [s.name for s in plan.lanes] == ["Ctrl", "Ladder", "LPS 1h"]
    assert plan.spec(1).kind is LaneKind.LADDER
    assert plan.factor_names == ("LPS",)
    assert plan.spec(2).factor("LPS") == "+"
    assert plan.spec(0).replicate == "A"


def test_paste_with_a_row_per_field_as_the_header_shows_it():
    text = "Name\tCtrl\tLPS\tLadder\nKind\tsample\tsample\tmarker\nTreatment\t−\t+\t\nAmount\t20\t20 µg\t"
    plan = LoadingPlan.from_text(text)
    assert [s.name for s in plan.lanes] == ["Ctrl", "LPS", "Ladder"]
    assert plan.spec(2).kind is LaneKind.LADDER
    assert plan.spec(1).factor("Treatment") == "+"
    assert plan.spec(1).amount == 20.0


def test_csv_round_trip():
    plan = LoadingPlan((LaneSpec("Ctrl", amount=20), LaneSpec("Ladder", LaneKind.LADDER))).filled(
        "LPS", ("−",)
    )
    again = LoadingPlan.from_text(plan.to_csv())
    assert again == plan


def test_dict_round_trip():
    plan = LoadingPlan((LaneSpec("Ctrl", replicate="1"),)).filled("LPS", ("−",))
    assert LoadingPlan.from_dict(plan.to_dict()) == plan

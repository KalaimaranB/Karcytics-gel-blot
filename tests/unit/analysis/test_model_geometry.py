"""Rectangles and lane layouts: edits return new geometry, impossible edits change nothing."""

import pytest

from karcytics_plugins.gel_blot.analysis.model.geometry import Lane, LaneGeometry, Rect

pytestmark = pytest.mark.unit

THREE = LaneGeometry((Lane(0, 40), Lane(40, 80), Lane(90, 130)), top=5, bottom=105)


def test_rect_clips_to_the_image():
    assert Rect(-5, 10, 50, 200).clipped((100, 30)) == Rect(0, 10, 30, 90)


def test_region_spans_the_lane_rows():
    assert THREE.region(2) == Rect(90, 5, 40, 100)


def test_lane_at_finds_the_lane_and_misses_gaps():
    assert THREE.lane_at(45) == 1
    assert THREE.lane_at(85) is None


def test_split_makes_two_touching_lanes():
    assert THREE.split(20).lanes[:2] == (Lane(0, 20), Lane(20, 40))


def test_split_that_leaves_a_sliver_is_ignored():
    assert THREE.split(5) == THREE


def test_merge_joins_a_lane_with_its_right_neighbour():
    assert THREE.merge(1).lanes == (Lane(0, 40), Lane(40, 130))


def test_gap_cuts_a_lane_in_two_with_space_between():
    lanes = LaneGeometry((Lane(0, 100),)).gap(50, width=20).lanes
    assert lanes == (Lane(0, 40), Lane(60, 100))


def test_moving_a_shared_edge_resizes_both_lanes():
    moved = THREE.move_edge(0, "right", 30)
    assert moved.lanes[:2] == (Lane(0, 30), Lane(30, 80))


def test_an_edge_never_passes_its_neighbour():
    moved = THREE.move_edge(2, "left", 10)
    assert moved.lanes[2] == Lane(80, 130)


def test_an_edge_keeps_the_minimum_width():
    assert THREE.move_edge(0, "right", 2).lanes[0] == Lane(0, 10)


def test_round_trip():
    assert LaneGeometry.from_dict(THREE.to_dict()) == THREE


def test_lanes_share_one_width_about_their_centres():
    from karcytics_plugins.gel_blot.analysis.model.geometry import Lane, LaneGeometry

    lanes = LaneGeometry((Lane(10, 60), Lane(100, 140), Lane(180, 210)), 0, 100)
    same = lanes.uniform()
    assert {lane.width for lane in same.lanes} == {40}
    assert [lane.centre for lane in same.lanes] == [35, 120, 195]
    wide = lanes.with_width(500)  # never into the next lane
    assert wide.lanes[0].right <= wide.lanes[1].left


def test_dragging_one_edge_sets_every_lanes_width():
    from karcytics_plugins.gel_blot.analysis.model.geometry import Lane, LaneGeometry

    lanes = LaneGeometry((Lane(10, 50), Lane(100, 140)), 0, 100)
    resized = lanes.resized(0, "right", 40)
    assert resized.lanes[0] == Lane(10, 40)
    assert resized.lanes[1].width == 30 and resized.lanes[1].centre == 120

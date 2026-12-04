"""A multichannel file (LI-COR 700/800 style) becomes one image per channel, lined up (4.6)."""

import numpy as np
import pytest
import tifffile

from karcytics_plugins.gel_blot.analysis.model.image import ImageRole
from karcytics_plugins.gel_blot.analysis.model.placement import PlaceMethod
from karcytics_plugins.gel_blot.analysis.model.plan import LoadingPlan
from karcytics_plugins.gel_blot.analysis.session import BlotSession
from karcytics_plugins.gel_blot.analysis.synthetic import (
    Band,
    BlotSpec,
    make_blot,
    total_protein_spec,
)

pytestmark = pytest.mark.functional

LOADING = (0.8, 1.0, 1.2, 1.0)


def _two_channel(tmp_path, ome=True):
    spec = BlotSpec(
        n_lanes=4, bands=tuple(Band(i, "T", 50, 0.5, 3.0) for i in range(4)), dark_bands=False
    )
    target = make_blot(spec)
    stain = make_blot(total_protein_spec(spec, LOADING))
    planes = np.stack([target.image, stain.image])  # (C, Y, X): 800 = target, 700 = stain
    path = tmp_path / "licor.tif"
    if ome:
        tifffile.imwrite(
            path, planes, ome=True, metadata={"axes": "CYX", "Channel": {"Name": ["800", "700"]}}
        )
    else:
        tifffile.imwrite(path, planes)
    return path


def _session(path):
    session = BlotSession()
    rows = [["Name"]] + [[f"S{i + 1}"] for i in range(4)]
    session.open_image(path, plan=LoadingPlan.from_rows(rows))
    return session


@pytest.mark.parametrize("ome", [True, False])
def test_each_channel_is_its_own_image_already_lined_up(tmp_path, ome):
    session = _session(_two_channel(tmp_path, ome))
    images = session.membrane.images
    assert [e.channel for e in images] == ["0", "1"]
    assert images[0].name.endswith("800" if ome else "Page 1")
    assert images[1].placement is not None and images[1].placement.method == PlaceMethod.FRAMING
    assert not images[0].orientation.dark_bands  # fluorescence: light bands
    assert len(session.membrane.lanes) == 4


def test_the_stain_channel_normalises_the_target_channel(tmp_path):
    session = _session(_two_channel(tmp_path))
    session.other_images.set_role(1, ImageRole.TOTAL_PROTEIN)
    session.normalise_by("total_protein")
    totals = session.lane_totals()
    assert totals is not None
    values = [totals.values[i] for i in range(4)]
    mean = sum(values) / 4
    assert [v / mean for v in values] == pytest.approx(LOADING, rel=0.05)


def test_adding_a_multichannel_file_adds_every_channel(tmp_path):
    single = make_blot(
        BlotSpec(n_lanes=4, bands=tuple(Band(i, "T", 50, 0.5, 3.0) for i in range(4)))
    )
    session = _session(single.write_tiff(tmp_path / "chemi.tif"))
    assert session.other_images.add(str(_two_channel(tmp_path)))
    assert [e.channel for e in session.membrane.images[1:]] == ["0", "1"]
    session.undo()
    assert len(session.membrane.images) == 1

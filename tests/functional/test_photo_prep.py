"""A phone photo squared up to its membrane and flattened, through the session (4.2)."""

import numpy as np
import pytest
import tifffile

from karcytics_plugins.gel_blot.analysis import membrane_photo as mp
from karcytics_plugins.gel_blot.analysis.model.geometry import Rect
from karcytics_plugins.gel_blot.analysis.session import BlotSession

pytestmark = pytest.mark.functional

TRUE = ((60.0, 50.0), (330.0, 70.0), (320.0, 420.0), (75.0, 400.0))


def _photo_file(tmp_path):
    from skimage.draw import polygon

    rng = np.random.default_rng(0)
    photo = 200 + rng.normal(0, 9.0, (480, 400))
    rr, cc = polygon([p[1] for p in TRUE], [p[0] for p in TRUE], photo.shape)
    photo[rr, cc] = 205 + rng.normal(0, 1.0, rr.size)
    photo *= 0.8 + 0.4 * np.mgrid[0:480, 0:400][1] / 400
    path = tmp_path / "photo.tif"
    tifffile.imwrite(path, np.clip(photo, 0, 255).astype(np.uint8))
    return path


def test_squaring_up_a_photo_reframes_it_and_undo_brings_it_back(tmp_path):
    session = BlotSession()
    session.open_image(_photo_file(tmp_path))
    session.images.crop(Rect(10, 10, 100, 100))
    raw_shape = session.measured().signal.shape
    assert session.images.find_corners()
    entry = session.membrane.image
    assert entry.corners is not None and entry.crop is None
    assert session.measured().signal.shape == mp.rectified_shape(entry.corners)
    assert session.images.set_flatten(True)
    assert session.membrane.image.flatten
    session.undo()
    session.undo()
    assert session.membrane.image.corners is None
    assert session.measured().signal.shape == raw_shape


def test_corners_and_lighting_are_saved_with_the_workflow(tmp_path):
    from karcytics_plugins.gel_blot.analysis.model.image import ImageEntry

    entry = ImageEntry("x.png", corners=TRUE, flatten=True)
    again = ImageEntry.from_dict(entry.to_dict())
    assert again.corners == TRUE and again.flatten


def test_evening_out_the_light_changes_the_traces_even_with_the_same_lanes(tmp_path):
    from dataclasses import replace

    session = BlotSession()
    session.open_image(_photo_file(tmp_path))
    m = session.membrane
    flat = m.with_entry(
        m.active, replace(m.image, flatten=True)
    )  # same lanes, only the light differs
    before, after = session.derive.traces(m), session.derive.traces(flat)
    assert before and not np.allclose(before[0].profile, after[0].profile)

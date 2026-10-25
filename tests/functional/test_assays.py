"""Assays: what a membrane is measured as, kept with it, and how it sets the normalisation."""

from __future__ import annotations

import numpy as np
import pytest

from karcytics_plugins.gel_blot.analysis import assays
from karcytics_plugins.gel_blot.analysis.model.image import ImageRole
from karcytics_plugins.gel_blot.analysis.model.membrane import Membrane
from karcytics_plugins.gel_blot.analysis.session import BlotSession
from karcytics_plugins.gel_blot.analysis.steps import StepId
from karcytics_plugins.gel_blot.analysis.synthetic import (
    make_blot,
    ponceau_photo_matrix,
    sample_loading,
    sample_spec,
    write_sample_ponceau_photo,
)

pytestmark = pytest.mark.functional


@pytest.fixture
def blot(tmp_path):
    return make_blot(sample_spec()).write_tiff(tmp_path / "blot.tif")


def test_every_assay_starts_with_the_measured_image():
    for assay in assays.ASSAYS:
        assert assay.slots[0].role == ImageRole.SIGNAL
        assert all(s.role != ImageRole.SIGNAL for s in assay.slots[1:])


def test_an_assay_without_a_second_image_skips_line_up():
    for assay in assays.ASSAYS:
        assert (StepId.PLACE in assay.skips) == (len(assay.slots) == 1)


def test_opening_as_an_assay_normalises_its_way(blot):
    session = BlotSession()
    session.open_image(blot, assay=assays.WESTERN_PONCEAU)
    assert session.membrane.assay == "western_ponceau"
    assert session.method("normalize")[0].id == "total_protein"
    session.set_assay(assays.PROTEIN_GEL)
    assert session.method("normalize")[0].id == "none"


def test_the_assay_is_saved_with_the_membrane(blot):
    session = BlotSession()
    session.open_image(blot, assay=assays.WESTERN_STAIN_FREE)
    again = Membrane.from_dict(session.membrane.to_dict())
    assert assays.assay_of(again) is assays.WESTERN_STAIN_FREE


def test_an_old_workflow_gets_an_assay_from_its_images(blot, tmp_path):
    session = BlotSession()
    session.open_image(blot)
    assert session.membrane.assay == ""
    assert session.assay is assays.WESTERN_HOUSEKEEPING
    session.other_images.add(str(write_sample_ponceau_photo(tmp_path)))
    assert session.assay is assays.WESTERN_PONCEAU


def test_an_unknown_or_coming_assay_falls_back_to_the_default():
    assert assays.get("nope") is assays.DEFAULT
    assert assays.get("dot_blot") is assays.DEFAULT


def test_the_lined_up_sample_photo_gives_each_lane_its_true_loading(blot, tmp_path):
    session = BlotSession()
    session.open_image(blot, assay=assays.WESTERN_PONCEAU)
    session.other_images.add(str(write_sample_ponceau_photo(tmp_path)))
    to_photo = ponceau_photo_matrix()
    pairs = tuple((*(to_photo @ (x, y, 1.0)), x, y) for x, y in ((25, 25), (400, 330), (400, 30)))
    session.other_images.place(1, pairs)
    totals = session.lane_totals()
    assert totals is not None
    lanes = np.array([totals.values[i] for i in range(1, 7)])
    np.testing.assert_allclose(lanes / lanes.mean(), sample_loading()[1:], atol=0.01)


def test_landmark_fits_that_only_look_right_are_doubted(blot, tmp_path):
    session = BlotSession()
    session.open_image(blot, assay=assays.WESTERN_PONCEAU)
    session.other_images.add(str(write_sample_ponceau_photo(tmp_path)))

    def doubts(pairs):
        session.other_images.place(1, pairs)
        return " ".join(i.message for i in session.issues())

    # The user's pairs: close together on the blot, but a quarter turn is a fair answer.
    said = doubts(((274, 715, 429, 249), (270, 768, 381, 249)))
    assert "close together" in said and "turned" not in said and "Two pairs always fit" in said
    # A pair joining two different spots: far apart, but the photo comes out turned 45°.
    said = doubts(((100, 100, 20, 20), (400, 100, 230, 230)))
    assert "turned +45°" in said and "close together" not in said

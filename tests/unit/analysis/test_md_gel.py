"""Molecular Dynamics / Typhoon .gel files: square-root and linear storage read as linear signal (4.9)."""

import numpy as np
import pytest
import tifffile

from karcytics_plugins.gel_blot.analysis.model.image import BlotImage, read_md_gel

SCALE = (1, 21025)  # MDScalePixel as Typhoon writes it (a rational)


def _write(path, stored, file_tag):
    tifffile.imwrite(
        path,
        stored.astype(np.uint16),
        extratags=[(33445, "I", 1, file_tag, True), (33446, "2I", 1, SCALE, True)],
    )
    return path


def test_square_root_storage_is_read_as_linear_counts(tmp_path):
    linear = np.array([[0.0, 0.25, 1.0], [0.04, 0.5, 0.81]])  # share of full scale
    stored = np.sqrt(linear) * 65535  # what the scanner writes
    path = _write(tmp_path / "scan.gel", np.round(stored), file_tag=2)
    read = read_md_gel(path)
    assert read == pytest.approx(linear, abs=1e-4)
    image = BlotImage.from_file(path)
    assert image.raw.dtype == np.float64 and image.full_scale == 1.0
    assert image.grey().max() == pytest.approx(1.0)  # a full-scale pixel reads as saturated


def test_linear_storage_is_read_as_is(tmp_path):
    stored = np.array([[0, 16384, 65535]])
    read = read_md_gel(_write(tmp_path / "lin.gel", stored, file_tag=128))
    assert read == pytest.approx(stored / 65535, abs=1e-6)


def test_a_gel_without_md_tags_is_refused(tmp_path):
    path = tmp_path / "plain.gel"
    tifffile.imwrite(path, np.zeros((4, 4), np.uint16))
    with pytest.raises(ValueError, match="not a Molecular Dynamics"):
        read_md_gel(path)


def test_a_typhoon_scan_opens_and_measures_true_folds(tmp_path):
    from karcytics_plugins.gel_blot.analysis.model.plan import LoadingPlan
    from karcytics_plugins.gel_blot.analysis.session import BlotSession
    from karcytics_plugins.gel_blot.analysis.synthetic import Band, BlotSpec, make_blot

    amounts = (0.2, 0.4, 0.6)
    spec = BlotSpec(n_lanes=3, bands=tuple(Band(i, "A", 50, a, 3.0) for i, a in enumerate(amounts)),
                    dark_bands=False)  # fmt: skip
    blot = make_blot(spec)
    linear = blot.image.astype(float) / blot.full_scale
    path = _write(tmp_path / "typhoon.gel", np.round(np.sqrt(linear) * 65535), file_tag=2)
    session = BlotSession()
    session.open_image(path, plan=LoadingPlan.from_rows([["Name"], ["a"], ["b"], ["c"]]))
    frame = session.band_table().frame.sort_values("lane")
    folds = (frame["area"] / frame["area"].iloc[0]).tolist()
    assert folds == pytest.approx([blot.ratio((i, "A"), (0, "A")) for i in range(3)], rel=0.03)

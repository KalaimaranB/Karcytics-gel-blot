"""Drive the current (legacy) analysis engine on a synthetic blot, as the wizard does.

Kept apart from the tests so the accuracy suite reads as scenarios. Removed
with the legacy engine at the parity gate (plan checkpoint 3.10), when the
same scenarios run against the new session instead.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from karcytics_plugins.gel_blot.analysis.ponceau import PonceauAnalyzer
from karcytics_plugins.gel_blot.analysis.synthetic import BandKey, SyntheticBlot
from karcytics_plugins.gel_blot.analysis.western_blot import WesternBlotAnalyzer


def quantify(
    blot: SyntheticBlot, folder: Path, **preprocess: Any
) -> tuple[WesternBlotAnalyzer, pd.DataFrame]:
    """Load, preprocess, find lanes and bands, and compute densitometry with defaults."""
    analyzer = WesternBlotAnalyzer()
    analyzer.load_image(blot.write_tiff(folder / "blot.tif"))
    analyzer.preprocess(invert_lut="auto", **preprocess)
    analyzer.detect_lanes(num_lanes=blot.spec.n_lanes)
    analyzer.detect_bands()
    results = analyzer.compute_densitometry(match_bands_across_lanes=False)
    return analyzer, results


def ponceau_factors(blot: SyntheticBlot, folder: Path, mode: str) -> dict[int, float]:
    """Run the Ponceau analyzer in `mode` and return its per-lane loading factors."""
    analyzer = PonceauAnalyzer()
    analyzer.mode = mode
    analyzer.load_image(blot.write_tiff(folder / "ponceau.tif"))
    analyzer.preprocess(invert_lut="auto")
    analyzer.detect_lanes(num_lanes=blot.spec.n_lanes)
    analyzer.detect_bands()
    return analyzer.get_loading_factors(dict.fromkeys(range(blot.spec.n_lanes), "Sample"))


def row_for(
    results: pd.DataFrame, blot: SyntheticBlot, key: BandKey, tolerance_px: float = 4.0
) -> pd.Series:
    """The results row the engine reported for the synthetic band `key`, matched by lane and position."""
    lane, _ = key
    rows = results[results["lane"] == lane]
    distance = (rows["position"] - blot.band_y[key]).abs()
    if rows.empty or distance.min() > tolerance_px:
        raise AssertionError(
            f"no band reported within {tolerance_px}px of {key} (y={blot.band_y[key]:.1f})"
        )
    return rows.loc[distance.idxmin()]

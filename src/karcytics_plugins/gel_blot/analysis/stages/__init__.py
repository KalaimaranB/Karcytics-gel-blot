"""Stage families. Each has a Protocol and a registry; the first method registered is its default."""

from .background import BACKGROUNDS, Background
from .bands import BAND_FINDERS, BandFinder, Peak
from .integrate import INTEGRATORS, Integrator
from .lanes import LANE_FINDERS, LaneFinder
from .normalize import NORMALIZERS, Normalizer
from .registry import Method, Registry

__all__ = [
    "BACKGROUNDS",
    "BAND_FINDERS",
    "INTEGRATORS",
    "LANE_FINDERS",
    "NORMALIZERS",
    "Background",
    "BandFinder",
    "Integrator",
    "LaneFinder",
    "Method",
    "Normalizer",
    "Peak",
    "Registry",
]

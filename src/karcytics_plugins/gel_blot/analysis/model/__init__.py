"""The domain model: plain, immutable values with no Qt and no pixels-derived state."""

from .bands import Band, Target, TargetRole
from .geometry import Lane, LaneGeometry, Rect
from .image import BlotImage, DisplayRange, ImageEntry, ImageRole, Measured, Orientation
from .membrane import Membrane, Normalization, StageChoice
from .plan import LaneKind, LaneSpec, LoadingPlan

__all__ = [
    "Band",
    "BlotImage",
    "DisplayRange",
    "ImageEntry",
    "ImageRole",
    "Lane",
    "LaneGeometry",
    "LaneKind",
    "LaneSpec",
    "LoadingPlan",
    "Measured",
    "Membrane",
    "Normalization",
    "Orientation",
    "Rect",
    "StageChoice",
    "Target",
    "TargetRole",
]

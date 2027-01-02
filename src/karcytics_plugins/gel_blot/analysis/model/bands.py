"""Bands and targets.

A :class:`Band` is where signal was integrated in one lane: a peak row and
an integration window. A :class:`Target` names a row of bands across lanes
("p-ERK1/2, 42/44 kDa") by a window of rows; a band belongs to the target
whose window holds its peak. Bands outside every named target are grouped
into unnamed rows so that nothing found is ever silently dropped.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Any


@dataclass(frozen=True)
class Band:
    """A band in lane ``lane``: peak at row ``position``, integrated over rows [top, bottom)."""

    lane: int
    position: int
    top: int
    bottom: int
    manual: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "lane": self.lane,
            "position": self.position,
            "top": self.top,
            "bottom": self.bottom,
            "manual": self.manual,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Band:
        return cls(
            int(data["lane"]),
            int(data["position"]),
            int(data["top"]),
            int(data["bottom"]),
            bool(data.get("manual", False)),
        )


class TargetRole(StrEnum):
    TARGET = "target"
    LOADING = "loading"  # a housekeeping protein (β-actin, GAPDH, …) used to normalise
    TOTAL_PROTEIN = "total_protein"


#: Housekeeping proteins blots are normalised to, as a row's name starts (Greek letters and
#: their spelled-out names dropped): "β-actin", "GAPDH", "alpha-tubulin", "Histone H3".
_LOADING_NAMES = ("actin", "gapdh", "tubulin", "vinculin", "histone h3", "h3", "lamin b1",
                  "loading control")  # fmt: skip
#: A modified form is measured, not normalised to: phospho- and acetyl- forms and residues
#: such as S473, Y1068 or K27 (as in H3K27ac).
_MODIFIED = re.compile(r"(^|[\s(])p-|phospho|acetyl|[stykr]\d+", re.IGNORECASE)
#: Isoform letters in front: "β-actin", "alpha-tubulin", "b-actin".
_GREEK = re.compile(r"^(?:(?:α|β|γ|alpha|beta|gamma)[-\s]?|[ab][-\s])", re.IGNORECASE)


def is_loading_control(name: str) -> bool:
    """Whether a row called `name` is a housekeeping protein (its default role when first named).

    Only the whole protein counts: "Histone H3" is a loading control, "Histone H3K27ac" and
    "p-Actin" are targets. The role can always be changed after.
    """
    words = name.strip().lower()
    if not words or _MODIFIED.search(words):
        return False
    words = _GREEK.sub("", words.removeprefix("total ").strip())
    return any(words == n or words.startswith(n + " ") for n in _LOADING_NAMES)


@dataclass(frozen=True)
class Target:
    """A named row of bands: everything whose peak lies in rows [top, bottom)."""

    name: str
    top: int
    bottom: int
    expected_kda: float | None = None
    role: TargetRole = TargetRole.TARGET
    named: bool = True  # False for a row grouped automatically from unnamed bands
    on: str = ""  # the image it is measured on (``ImageEntry.key``); "" for the measured image

    def holds(self, band: Band) -> bool:
        return self.top <= band.position < self.bottom

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "top": self.top,
            "bottom": self.bottom,
            "expected_kda": self.expected_kda,
            "role": self.role.value,
            "on": self.on,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Target:
        return cls(
            str(data["name"]),
            int(data["top"]),
            int(data["bottom"]),
            data.get("expected_kda"),
            TargetRole(data.get("role", "target")),
            on=str(data.get("on", "")),
        )


#: Bands whose peaks are this close (rows) fall into one unnamed row.
ROW_TOLERANCE_PX = 12


def band_rows(
    bands: list[Band], targets: tuple[Target, ...], tolerance: int = ROW_TOLERANCE_PX
) -> list[Target]:
    """The named targets plus an unnamed row ("Band at y = …") for every cluster of other bands."""
    loose = sorted(b.position for b in bands if not any(t.holds(b) for t in targets))
    clusters: list[list[int]] = []
    for y in loose:
        if clusters and y - clusters[-1][-1] <= tolerance:
            clusters[-1].append(y)
        else:
            clusters.append([y])
    unnamed = [
        Target(
            f"Band at y = {round(sum(c) / len(c))}",
            c[0] - tolerance // 2,
            c[-1] + tolerance // 2 + 1,
            named=False,
        )
        for c in clusters
    ]
    return sorted([*targets, *unnamed], key=lambda t: t.top)


def target_of(band: Band, rows: list[Target]) -> Target | None:
    """The row `band` belongs to; a named target wins over an unnamed row it overlaps."""
    holding = [t for t in rows if t.holds(band)]
    return next((t for t in holding if t.named), holding[0] if holding else None)

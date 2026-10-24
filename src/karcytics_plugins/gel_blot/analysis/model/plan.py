"""The loading plan: what was loaded in each lane.

Each lane has a name, a kind (sample, ladder, …), the levels of the
experiment's factors (user-defined rows such as "LPS: − / +"), a
biological-replicate id and, optionally, the amount loaded. Plans can be
pasted from a spreadsheet in either orientation (a row per lane, or a row
per field with a column per lane, as the plan header shows them).
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any


class LaneKind(StrEnum):
    SAMPLE = "sample"
    LADDER = "ladder"
    STANDARD = "standard"  # a known amount, for a standard curve (Phase 6)
    BRIDGE = "bridge"  # the same sample on every membrane, to join membranes (Phase 7)
    BLANK = "blank"

    @property
    def label(self) -> str:
        return self.value.capitalize()

    @classmethod
    def parse(cls, text: str) -> LaneKind:
        key = text.strip().lower()
        aliases = {
            "marker": "ladder",
            "mw": "ladder",
            "empty": "blank",
            "": "sample",
            "control": "sample",
        }
        return (
            cls(aliases.get(key, key))
            if aliases.get(key, key) in cls._value2member_map_
            else cls.SAMPLE
        )


@dataclass(frozen=True)
class LaneSpec:
    """What one lane holds."""

    name: str = ""
    kind: LaneKind = LaneKind.SAMPLE
    factors: tuple[tuple[str, str], ...] = ()
    replicate: str = ""
    amount: float | None = None

    def factor(self, name: str) -> str:
        return dict(self.factors).get(name, "")

    def with_factor(self, name: str, value: str) -> LaneSpec:
        factors = dict(self.factors)
        factors[name] = value
        return replace(self, factors=tuple(factors.items()))

    def cell(self, column: str) -> str:
        """The plan table's cell for this lane: "Name", "Kind", "Replicate" or a factor."""
        if column == "Name":
            return self.name
        if column == "Kind":
            return self.kind.label
        if column == "Replicate":
            return self.replicate
        return self.factor(column)

    def with_cell(self, column: str, value: str) -> LaneSpec:
        """This lane with the cell `column` set to `value` (as typed in the plan table)."""
        if column == "Name":
            return replace(self, name=value)
        if column == "Kind":
            return replace(self, kind=LaneKind.parse(value))
        if column == "Replicate":
            return replace(self, replicate=value)
        return self.with_factor(column, value)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind.value,
            "factors": dict(self.factors),
            "replicate": self.replicate,
            "amount": self.amount,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> LaneSpec:
        return cls(
            name=str(data.get("name", "")),
            kind=LaneKind(data.get("kind", "sample")),
            factors=tuple((str(k), str(v)) for k, v in dict(data.get("factors", {})).items()),
            replicate=str(data.get("replicate", "")),
            amount=data.get("amount"),
        )


# Field names a pasted table may use, mapped to LaneSpec attributes.
_FIELDS = {
    "name": "name",
    "sample": "name",
    "lane name": "name",
    "kind": "kind",
    "type": "kind",
    "lane type": "kind",
    "replicate": "replicate",
    "rep": "replicate",
    "biological replicate": "replicate",
    "amount": "amount",
    "load": "amount",
    "amount loaded": "amount",
}
_LANE_HEADERS = {"lane", "lane #", "#", "well"}


@dataclass(frozen=True)
class LoadingPlan:
    """A spec per lane, left to right, plus the names of the factor rows."""

    lanes: tuple[LaneSpec, ...] = ()
    factor_names: tuple[str, ...] = ()

    def __len__(self) -> int:
        return len(self.lanes)

    def spec(self, index: int) -> LaneSpec:
        return self.lanes[index] if 0 <= index < len(self.lanes) else LaneSpec()

    def lane_name(self, index: int) -> str:
        return self.spec(index).name or f"Lane {index + 1}"

    def indices(self, *kinds: LaneKind) -> list[int]:
        return [i for i, spec in enumerate(self.lanes) if spec.kind in kinds]

    # ── Edits ────────────────────────────────────────────────────────────

    def resized(self, count: int) -> LoadingPlan:
        """The plan for `count` lanes: extra lanes are new samples, missing ones dropped."""
        lanes = list(self.lanes[:count]) + [LaneSpec() for _ in range(count - len(self.lanes))]
        return replace(self, lanes=tuple(lanes))

    def covering(self, count: int) -> LoadingPlan:
        """This plan, grown to at least `count` lanes (never shrunk)."""
        return self if len(self.lanes) >= count else self.resized(count)

    def with_kind(self, index: int, kind: LaneKind) -> LoadingPlan:
        return self.with_spec(index, replace(self.spec(index), kind=kind))

    def with_spec(self, index: int, spec: LaneSpec) -> LoadingPlan:
        plan = self if index < len(self.lanes) else self.resized(index + 1)
        lanes = list(plan.lanes)
        lanes[index] = spec
        return replace(plan, lanes=tuple(lanes))

    def with_factor(self, name: str) -> LoadingPlan:
        if not name or name in self.factor_names:
            return self
        return replace(self, factor_names=(*self.factor_names, name))

    def without_factor(self, name: str) -> LoadingPlan:
        lanes = tuple(
            replace(s, factors=tuple(f for f in s.factors if f[0] != name)) for s in self.lanes
        )
        return LoadingPlan(lanes, tuple(f for f in self.factor_names if f != name))

    def filled(self, factor: str, levels: tuple[str, ...], block: int = 1) -> LoadingPlan:
        """Set `factor` on the sample lanes by repeating `levels`, each for `block` lanes.

        ``levels=("−", "+")`` with ``block=1`` gives − + − +; with ``block=2``
        it gives − − + +.
        """
        if not levels or block < 1:
            return self
        plan = self.with_factor(factor)
        lanes = list(plan.lanes)
        for n, i in enumerate(plan.indices(LaneKind.SAMPLE)):
            lanes[i] = lanes[i].with_factor(factor, levels[(n // block) % len(levels)])
        return replace(plan, lanes=tuple(lanes))

    # ── Tables (paste, CSV) ──────────────────────────────────────────────

    def to_rows(self) -> list[list[str]]:
        """A header row, then one row per lane."""
        header = ["Lane", "Name", "Kind", *self.factor_names, "Replicate", "Amount"]
        rows = [header]
        for i, spec in enumerate(self.lanes):
            amount = "" if spec.amount is None else f"{spec.amount:g}"
            rows.append(
                [
                    str(i + 1),
                    spec.name,
                    spec.kind.value,
                    *(spec.factor(f) for f in self.factor_names),
                    spec.replicate,
                    amount,
                ]
            )
        return rows

    def to_csv(self) -> str:
        out = io.StringIO()
        csv.writer(out, lineterminator="\n").writerows(self.to_rows())
        return out.getvalue()

    @classmethod
    def from_text(cls, text: str) -> LoadingPlan:
        """Parse a table pasted from a spreadsheet (tab-separated) or a CSV file."""
        delimiter = "\t" if "\t" in text else ","
        rows = [
            row
            for row in csv.reader(io.StringIO(text.strip()), delimiter=delimiter)
            if any(c.strip() for c in row)
        ]
        return cls.from_rows(rows)

    @classmethod
    def from_rows(cls, rows: list[list[str]]) -> LoadingPlan:
        """A plan from a table whose first row (or first column) names the fields."""
        if not rows:
            return cls()
        width = max(len(r) for r in rows)
        rows = [[c.strip() for c in r] + [""] * (width - len(r)) for r in rows]

        def known(cells: list[str]) -> int:
            return sum(c.lower() in _FIELDS or c.lower() in _LANE_HEADERS for c in cells)

        if known([r[0] for r in rows[1:]]) > known(rows[0][1:]):
            rows = [
                list(col) for col in zip(*rows, strict=True)
            ]  # a row per field → a row per lane
        header, body = rows[0], rows[1:]
        factor_names: list[str] = []
        specs: list[LaneSpec] = []
        for row in body:
            values: dict[str, Any] = {}
            factors: list[tuple[str, str]] = []
            for title, cell in zip(header, row, strict=True):
                key = title.lower()
                if key in _LANE_HEADERS or not title:
                    continue
                field_name = _FIELDS.get(key)
                if field_name is None:
                    if title not in factor_names:
                        factor_names.append(title)
                    if cell:
                        factors.append((title, cell))
                elif field_name == "kind":
                    values["kind"] = LaneKind.parse(cell)
                elif field_name == "amount":
                    values["amount"] = _number(cell)
                else:
                    values[field_name] = cell
            specs.append(LaneSpec(factors=tuple(factors), **values))
        return cls(tuple(specs), tuple(factor_names))

    # ── Persistence ──────────────────────────────────────────────────────

    def to_dict(self) -> dict[str, Any]:
        return {"lanes": [s.to_dict() for s in self.lanes], "factor_names": list(self.factor_names)}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> LoadingPlan:
        return cls(
            tuple(LaneSpec.from_dict(s) for s in data.get("lanes", [])),
            tuple(str(f) for f in data.get("factor_names", [])),
        )


def _number(text: str) -> float | None:
    try:
        return float(text.replace(",", ".").split()[0]) if text.strip() else None
    except ValueError:
        return None

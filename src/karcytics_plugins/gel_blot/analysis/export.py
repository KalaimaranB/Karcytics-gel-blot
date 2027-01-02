"""Everything the Export step writes, built from the session's one band table.

``workbook(session)`` gives the sheets (results, bands, lanes, groups,
methods, QC) as data frames; ``write(session, kinds, folder, stem)`` writes
the chosen exports and returns the files. Every export carries the methods
paragraph, the parameters used and the image's SHA-256, so a number can
always be traced back to the pixels and settings that made it.

Exports leave the lab (to journals and collaborators), so images are named
by file name only: a full path names the user's folders, often their
login. Text a spreadsheet would run as a formula (a lane named
"=HYPERLINK(…)") is written as plain text.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

import pandas as pd
from karcytics_sdk.plugin.citations import methods_text, to_bibtex

from .. import __version__
from .derive import REGISTRIES
from .groups import group_summary
from .model.image import ImageEntry
from .model.plan import LaneKind

if TYPE_CHECKING:
    from .session import BlotSession

SOFTWARE = "Karcytics Gel & Blot"
RESEARCH_USE = "For research use only. Not for use in diagnostic procedures."


class ExportKind(StrEnum):
    WORKBOOK = "xlsx"
    TIDY = "csv"
    PRISM = "prism"
    FIGURE = "figure"
    SUPPLEMENT = "supplement"
    PROFILES = "profiles"
    METHODS = "methods"
    REPORT = "report"
    WORKFLOW = "workflow"


@dataclass(frozen=True)
class ExportOption:
    kind: ExportKind
    title: str
    description: str
    formats: tuple[str, ...]
    coming: str = ""  # the overhaul phase that adds it (for developers; never shown)


OPTIONS: tuple[ExportOption, ...] = (
    ExportOption(ExportKind.WORKBOOK, "Excel workbook",
                 "Results, bands, lanes, groups, methods and QC, one sheet each.", ("XLSX",)),
    ExportOption(ExportKind.TIDY, "Tidy table",
                 "One row per lane × protein. Reads straight into R, Python or JMP.", ("CSV",)),
    ExportOption(ExportKind.PRISM, "Prism table",
                 "Grouped layout: a column per condition, replicates side by side.", ("CSV",),
                 "Phase 8"),
    ExportOption(ExportKind.FIGURE, "Figure",
                 "The figure from the Figure step, at journal resolution.",
                 ("TIFF", "PNG", "SVG", "PDF"), "Phase 8"),
    ExportOption(ExportKind.SUPPLEMENT, "Uncropped supplement",
                 "The whole membrane with crop boxes and ladder labels, as journals require.",
                 ("TIFF", "PDF"), "Phase 8"),
    ExportOption(ExportKind.PROFILES, "Lane profiles",
                 "Every lane's signal and background, row by row, for your own re-analysis.", ("CSV",)),
    ExportOption(ExportKind.METHODS, "Methods and citations",
                 "A methods paragraph with every setting, plus the papers behind them. Comes with every export.",
                 ("TXT", "BibTeX")),
    ExportOption(ExportKind.REPORT, "Full report",
                 "Everything above, the image checksum, every parameter and any open issues.",
                 ("PDF",), "Phase 8"),
    ExportOption(ExportKind.WORKFLOW, "Workflow",
                 "Saves to the project so you or a colleague can reopen and change it.", ("Project",)),
)  # fmt: skip

#: One-click sets of exports (the unavailable ones are skipped).
PRESETS: dict[str, tuple[ExportKind, ...]] = {
    "Journal submission": (ExportKind.WORKBOOK, ExportKind.FIGURE, ExportKind.SUPPLEMENT,
                           ExportKind.METHODS, ExportKind.REPORT),
    "Lab notebook": (ExportKind.WORKBOOK, ExportKind.METHODS, ExportKind.WORKFLOW),
    "Analyse elsewhere": (ExportKind.TIDY, ExportKind.PROFILES, ExportKind.METHODS),
    "Everything": tuple(o.kind for o in OPTIONS),
}  # fmt: skip

AVAILABLE = frozenset(o.kind for o in OPTIONS if not o.coming)


def sha256(path: str | Path) -> str:
    """The file's SHA-256 (remembered until the file changes)."""
    p = Path(path)
    stat = p.stat()
    return _sha256(str(p), stat.st_mtime_ns, stat.st_size)


@lru_cache(maxsize=16)
def _sha256(path: str, _mtime: int, _size: int) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _one_based(frame: pd.DataFrame) -> pd.DataFrame:
    """Lanes are numbered from 1 in every file, as on the screen."""
    return frame.assign(lane=frame["lane"] + 1) if "lane" in frame and not frame.empty else frame


def metric_of(results: pd.DataFrame) -> str:
    """The most finished number the results have: fold change, then normalised, then area."""
    if not results.empty and results["fold_change"].notna().any():
        return "fold_change"
    if not results.empty and (results["loading"] != 1.0).any():
        return "normalized"
    return "area"


def results_frame(session: BlotSession) -> pd.DataFrame:
    return _one_based(session.results().frame.drop(columns=["named"], errors="ignore"))


def lanes_frame(session: BlotSession) -> pd.DataFrame:
    m = session.membrane
    records = []
    for i, lane in enumerate(m.lanes.lanes):
        spec = m.plan.spec(i)
        records.append(
            {
                "lane": i + 1,
                "name": m.plan.lane_name(i),
                "kind": spec.kind.value,
                **{f: spec.factor(f) for f in m.plan.factor_names},
                "replicate": spec.replicate,
                "left_px": lane.left,
                "right_px": lane.right,
                "top_px": m.lanes.top,
                "bottom_px": m.lanes.bottom,
            }
        )
    return pd.DataFrame(records)


def groups_frame(session: BlotSession) -> pd.DataFrame:
    results = session.results().frame
    metric = metric_of(results)
    frames = []
    for target in [t.name for t in session.membrane.targets if t.named]:
        summary = group_summary(results, session.membrane.plan, target, metric)
        if not summary.empty:
            # n is lanes on this one blot: technical, not independent experiments
            frames.append(summary.assign(target=target, value=metric, n_counts="lanes on one blot"))
    if not frames:
        return pd.DataFrame()
    out = pd.concat(frames, ignore_index=True)
    return out[["target", "value", *[c for c in out.columns if c not in ("target", "value")]]]


def profiles_frame(session: BlotSession) -> pd.DataFrame:
    records = []
    for lane, trace in enumerate(session.traces()):
        for i, (raw, base) in enumerate(zip(trace.profile, trace.baseline, strict=True)):
            records.append(
                {
                    "lane": lane + 1,
                    "row_px": trace.top + i,
                    "signal": float(raw),
                    "background": float(base),
                    "corrected": float(max(raw - base, 0.0)),
                }
            )
    return pd.DataFrame(records)


def citation_keys(session: BlotSession) -> list[str]:
    keys: list[str] = []
    for step in session.methods_steps():
        keys += [k for k in step.citations if k not in keys]
    return keys


def methods(session: BlotSession) -> str:
    return methods_text(SOFTWARE, __version__, session.methods_steps())


def methods_frame(session: BlotSession) -> pd.DataFrame:
    m = session.membrane
    entry = m.image
    rows: list[tuple[str, str]] = [
        ("Software", f"{SOFTWARE} {__version__}"),
        ("Use", RESEARCH_USE),
    ]
    if entry is not None:
        rows.append(("Image", Path(entry.path).name))
        if Path(entry.path).is_file():
            rows.append(("Image SHA-256", sha256(entry.path)))
        o = entry.orientation
        rows.append(
            (
                "Orientation",
                f"{o.quarter_turns * 90}° turned, {o.angle:+.2f}° straightened"
                f"{', mirrored' if o.flip_horizontal else ''}"
                f"{', flipped' if o.flip_vertical else ''}",
            )
        )
        if entry.crop is not None:
            c = entry.crop
            rows.append(("Crop", f"x {c.x}, y {c.y}, {c.width} × {c.height} px"))
    for i in m.others():
        rows += _other_image_rows(m.images[i])
    for family in REGISTRIES:
        method, params = session.method(family)
        settings = ", ".join(f"{k} = {v}" for k, v in params.items())
        rows.append((family.capitalize(), f"{method.label}{f' ({settings})' if settings else ''}"))
    norm = m.normalization
    rows.append(("Normalised by", session.loading_label() or "nothing (raw signal)"))
    rows.append(
        (
            "Control lane",
            m.plan.lane_name(norm.control_lane) if norm.control_lane is not None else "none",
        )
    )
    rows.append(("Methods", methods(session)))
    return pd.DataFrame(rows, columns=["item", "value"])


def _other_image_rows(entry: ImageEntry) -> list[tuple[str, str]]:
    """Another image of the membrane: what it is, its checksum and how it was lined up."""
    label = entry.role.label
    rows = [(label, Path(entry.path).name)]
    if Path(entry.path).is_file():
        rows.append((f"{label} SHA-256", sha256(entry.path)))
    if entry.exposure_s:
        rows.append((f"{label} exposure", f"{entry.exposure_s:g} s"))
    p = entry.placement
    if p is None:
        placed = "not lined up (not used)"
    elif p.pairs:
        placed = (
            f"{len(p.pairs)} landmark pairs, RMS {p.residual:.2f} px, turned {p.rotation:+.2f}°, "
            f"scaled {p.scale:.3f}×{', mirrored' if p.mirrored else ''}"
        )
    else:
        dx, dy = p.shift
        placed = f"same framing, shifted {dx:+.1f}, {dy:+.1f} px"
    rows.append((f"{label} placement", placed))
    return rows


def qc_frame(session: BlotSession) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "stage": i.stage.value,
                "severity": i.severity.name.lower(),
                "issue": i.message,
                "lane": i.lane + 1 if i.lane is not None else "",
            }
            for i in session.issues()
        ],
        columns=["stage", "severity", "issue", "lane"],
    )


def workbook(session: BlotSession) -> dict[str, pd.DataFrame]:
    """The Excel workbook's sheets, in order."""
    bands = _one_based(session.band_table().frame)
    ladders = {i + 1 for i in session.membrane.plan.indices(LaneKind.LADDER)}
    return {
        "Results": results_frame(session),
        "Groups": groups_frame(session),
        "Bands": bands.assign(ladder=bands["lane"].isin(ladders)) if not bands.empty else bands,
        "Lanes": lanes_frame(session),
        "Methods": methods_frame(session),
        "QC": qc_frame(session),
    }


#: A cell starting with one of these is read as a formula by Excel, LibreOffice and Sheets.
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def _as_text(value: object) -> object:
    """`value`, with a ' in front when a spreadsheet would run it as a formula.

    A lone "+" or "−" (a factor level) and a number such as "-5" are left as
    they are: neither can be a formula.
    """
    if not isinstance(value, str) or len(value) < 2 or not value.startswith(_FORMULA_START):
        return value
    try:
        float(value)
    except ValueError:
        return "'" + value
    return value


def spreadsheet_safe(frame: pd.DataFrame) -> pd.DataFrame:
    """`frame` with every text cell and heading that would run as a formula made plain text."""
    out = frame.rename(columns=lambda c: _as_text(c))
    for column in out.columns:
        if not pd.api.types.is_numeric_dtype(out[column]):
            out[column] = out[column].map(_as_text)
    return out


def _write_workbook(session: BlotSession, folder: Path, stem: str) -> list[Path]:
    path = folder / f"{stem}_results.xlsx"
    with pd.ExcelWriter(path) as writer:
        for name, frame in workbook(session).items():
            spreadsheet_safe(frame).to_excel(writer, sheet_name=name, index=False)
    return [path]


def _write_tidy(session: BlotSession, folder: Path, stem: str) -> list[Path]:
    path = folder / f"{stem}_results.csv"
    spreadsheet_safe(results_frame(session)).to_csv(path, index=False)
    return [path]


def _write_profiles(session: BlotSession, folder: Path, stem: str) -> list[Path]:
    path = folder / f"{stem}_profiles.csv"
    spreadsheet_safe(profiles_frame(session)).to_csv(path, index=False)
    return [path]


def _write_methods(session: BlotSession, folder: Path, stem: str) -> list[Path]:
    text, bib = folder / f"{stem}_methods.txt", folder / f"{stem}_references.bib"
    text.write_text(methods(session) + "\n", encoding="utf-8")
    bib.write_text(to_bibtex(citation_keys(session)), encoding="utf-8")
    return [text, bib]


_WRITERS: dict[ExportKind, Callable[[BlotSession, Path, str], list[Path]]] = {
    ExportKind.WORKBOOK: _write_workbook,
    ExportKind.TIDY: _write_tidy,
    ExportKind.PROFILES: _write_profiles,
    ExportKind.METHODS: _write_methods,
}


def write(
    session: BlotSession, kinds: set[ExportKind], folder: str | Path, stem: str
) -> list[Path]:
    """Write the file exports in `kinds` to `folder` as ``<stem>_….``; returns the files written.

    Any file export brings the methods paragraph and its references with it,
    so a number never leaves without the methods and papers behind it. The
    workflow is saved by the panel (it goes to the project, not a folder).
    """
    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    chosen = {k for k in kinds if k in _WRITERS}
    if chosen:
        chosen.add(ExportKind.METHODS)
    written: list[Path] = []
    for kind in (o.kind for o in OPTIONS):  # in the order the cards show
        if kind in chosen:
            written += _WRITERS[kind](session, out, stem)
    return written

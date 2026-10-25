"""Opening a blot (from the start page, a recent image, a file, the sample) and adding its other images.

The panel hands in its session, itself (for dialogs and toasts) and a
callback for a freshly opened blot, so it can forget the last workflow's
file name and confirmed steps and go to the first step.
"""

from __future__ import annotations

import tempfile
from collections.abc import Callable
from pathlib import Path

from karcytics_sdk.plugin import PluginBase
from karcytics_sdk.plugin.dialogs import get_image_path, show_error

from ...analysis import assays
from ...analysis.assays import Assay
from ...analysis.model.image import ImageRole
from ...analysis.model.plan import LoadingPlan
from ...analysis.session import BlotSession
from ...analysis.synthetic import (
    sample_plan_rows,
    write_sample,
    write_sample_ponceau_photo,
    write_sample_stain,
)
from .guide.method_box import my_defaults
from .start_page import remember_recent
from .start_parts import recent_assay


class Opener:
    def __init__(self, session: BlotSession, panel: PluginBase, opened: Callable[[], None]) -> None:
        self.session, self.panel, self._opened = session, panel, opened

    def open_image(
        self, path: str, plan: LoadingPlan | None = None, assay: Assay | None = None
    ) -> bool:
        """Open `path` as a new blot measured as `assay` (by default as it was last time)."""
        assay = assay or assays.get(recent_assay(path) or self.session.assay.id)
        defaults = {f: (d.get("method", ""), d.get("params", {})) for f, d in my_defaults().items()}
        try:
            self.session.open_image(path, plan, defaults, assay)
        except (OSError, ValueError) as exc:
            show_error(self.panel, "Could not open the image", f"{Path(path).name}:\n{exc}")
            return False
        if plan is None:
            remember_recent(path, assay.id)
        self._opened()
        return True

    def choose_image(self) -> None:
        path = get_image_path(self.panel, "Open a blot image")
        if path:
            self.open_image(path)

    def start(self, assay_id: str, paths: list[str | None]) -> None:
        """Open the start page's images as `assay_id`: the first measured, the rest added."""
        assay = assays.get(assay_id)
        if not paths or not paths[0] or not self.open_image(paths[0], assay=assay):
            return
        for slot, path in zip(assay.slots[1:], paths[1:], strict=False):
            if path:
                self.add_image(path, slot.role)

    def open_recent(self, path: str) -> None:
        self.open_image(path, assay=assays.get(recent_assay(path) or assays.DEFAULT.id))

    def open_sample(self, assay_id: str = "") -> None:
        """The sample blot as `assay_id`, with the stain image that assay takes."""
        assay = assays.get(assay_id)
        folder = Path(tempfile.gettempdir()) / "karcytics_gel_blot"
        plan = LoadingPlan.from_rows(sample_plan_rows())
        if not self.open_image(str(write_sample(folder)), plan, assay):
            return
        stain = assay.stain
        if stain is not None:
            photo = stain.framing == assays.Framing.PHOTO
            path = write_sample_ponceau_photo(folder) if photo else write_sample_stain(folder)
            self.session.other_images.add(str(path), stain.role, stain.channel)
        self.panel.show_toast(
            "A made-up blot to practise on. Each step says what to check; Continue moves on."
        )

    # ── The membrane's other images ──────────────────────────────────────

    def choose_other(self, role: ImageRole | None = None) -> None:
        """Ask for the assay's image with `role` (by default its stain) and add it."""
        assay = self.session.assay
        slot = assay.slot_for(role) if role is not None else assay.stain
        name = slot.in_text if slot is not None else "image of this membrane"
        path = get_image_path(self.panel, f"Add the {name}")
        if path:
            role = slot.role if slot is not None else ImageRole.TOTAL_PROTEIN
            self.add_image(path, role)

    def add_image(self, path: str, role: ImageRole) -> bool:
        """Add `path` to the membrane as `role`, and say what comes next for it."""
        slot = self.session.assay.slot_for(role)
        try:
            added = self.session.other_images.add(path, role, slot.channel if slot else "")
        except (OSError, ValueError) as exc:
            show_error(self.panel, "Could not add the image", f"{Path(path).name}:\n{exc}")
            return False
        if added:
            entry = self.session.membrane.images[-1]
            name = self.session.assay.image_in_text(entry.role)
            where = (
                "It lined itself up (same framing)."
                if entry.placement
                else "Line it up in Prepare › Line up."
            )
            self.panel.show_toast(f"Added {entry.title} as the {name}. {where}")
        return added

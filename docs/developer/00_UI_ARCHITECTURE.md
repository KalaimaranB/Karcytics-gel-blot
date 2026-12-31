# Gel & Blot: UI Architecture

Gel & Blot has one UI: the **workbench** (`ui/workbench/`). The old step-by-step wizard and its separate results pane were removed in 1.3.0.

The design rule is that **views never change anything themselves**. Everything the user decides lives in one `BlotSession`. The views draw it, and they turn mouse gestures into calls to session commands.

## 1. The session: `analysis/session.py`

`BlotSession` owns the membrane, its undo history and everything derived from it. It has no Qt.

- **The membrane holds decisions only**: image paths, orientation, crop, lanes, bands, the plan, targets and chosen methods (`analysis/model/`).
- **Commands** (`analysis/commands.py`, `analysis/image_commands.py`) are the only way to change it, for example `session.lanes.split(x)` or `session.bands.add(lane, y)`. Each command is one undo step. It also re-runs the automatic detections that depend on what it changed, in stage order: an image change finds lanes and bands again, and a lane edit finds bands again. The user's own bands are kept.
- **Derivations** (`analysis/derive.py`) compute pixels, lane traces and detections on demand. Each result is cached by exactly the inputs it depends on, so undo, redo and loading need no bookkeeping. Each cache keeps only its few most recently used results (`Recent`, sized in `CACHE_SIZES`), so a long session's memory doesn't grow with every edit. The turned image is cached apart from the regions excluded from it, so excluding a speck doesn't turn the image again.
- **Quality inputs** (`session.qc_context()`) are made once per membrane. The slow ones, specks and exposure advice, are worked out only when a check asks for them, and specks are found once per image and lanes.
- **Saving** stores `GelBlotState` (`analysis/state.py`): the membrane as plain JSON, plus the steps the user confirmed. Pixels and numbers are recomputed on load.

## 2. The steps: `analysis/steps.py`

The workbench walks through fourteen steps in four stages: **Prepare, Lanes, Bands, Results**. `checklist(session, step)` says in plain words what is already right and what still needs the user. It reuses the QC checks (`analysis/qc.py`), so a problem is worded the same way everywhere. Each assay (`analysis/assays.py`) brings its own images, steps and wording.

## 3. The panel: `ui/workbench/panel.py`

`WorkbenchPanel` is the plugin's `PluginBase`. `get_panel_class()` returns it. It builds the views, wires them up, and owns the lifecycle: the start page, moving between steps, undo, saving, loading, exporting and autosave.

```
┌ step bar: Prepare | Lanes | Bands | Results · undo redo open save ? ┐
├ the stage (the bench, or Compare / Figure / Export) ─┬ guide ───────┤
└ status line ─────────────────────────────────────────┴──────────────┘
```

| Part | Module | What it does |
| --- | --- | --- |
| Start page | `start_page.py`, `start_picker.py`, `start_setup.py` | Pick what you're measuring, then bring its images (a slot per image). |
| Opening | `opening.py` | Opens a blot or adds its other images. Files are brought into the project first with the SDK's `bring_into_project`. The file is read and its lanes and bands found in a worker thread (`Opening.prepare`, then `session.open_image(opening)`), so the panel stays responsive. |
| Step bar | `journey.py` | The four stages as cards, each with a live thumbnail, a status line and its steps. |
| Bench | `bench/bench.py` | The blot in the middle and, around it, only what the open step needs: ruler, plan header, targets, the step's pane, the strip. |
| Canvas | `bench/blot_canvas.py` | Built on the SDK's `ImageView`. Reports intentions (`edge_moved`, `band_requested`, `window_drawn`, `rect_drawn`, `context_requested`) and never edits anything. |
| Presenter | `bench_presenter.py` | The one place that connects bench and session. It redraws what a change touched, keeps the selection valid, and maps each gesture to its command. |
| Guide panel | `guide/panel.py` | Every step has the same shape: where you are, the checklist, the step's controls, *Fine-tune* (method boxes with help, citation, reset and saving as your defaults), then Back and Continue. |
| Results views | `views/` | Compare, Figure and Export, which use the whole stage. |

**Slow work runs off the GUI thread**, through the SDK's `submit_task`. That covers opening an image, and looking for specks in the lanes: `SpeckFinder` (`speck_finder.py`) sets `session.specks.in_background`, so the checks read only the specks already found, and the checklist adds the speck warning when the search finishes. Their results come back on the GUI thread. When specks arrive, only the checklist and the step bar's marks are refreshed (`_refresh_checks`), never the step's controls, which may be mid-edit. Commands (split a lane, add a band, straighten) still run on the GUI thread. They take a fraction of a second on a full-size scan, because what they read is cached.

## 4. Shared selection: `bench/selection.py`

`Selection` is what the user clicked: a lane, a band in it, a target row, and which image the Prepare steps work on (`subject`). `Pointer` is where the mouse is, in image pixels. Every view shows the same spot: the blot, the ruler, the plan header, the profiles, the charts and the tables.

## 5. Several images per membrane

A Ponceau or other total-protein photo is prepared with the blot's own steps (`prepare_order.py`). It is then lined up from the two crops, or from pairs of points (`line_up.py`). Its role decides how it is used. A total-protein image normalises each lane by its whole-lane signal.

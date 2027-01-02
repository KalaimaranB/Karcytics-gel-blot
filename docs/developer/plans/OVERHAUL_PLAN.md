# Plan: turn Western Blot into the Gel & Blot workbench

**Status:** Phases 0–3 done up to 3.9, plus 3.9b, the guided UI rebuild (2026-10-24). Phase 4's first chunk (4.1, 4.3, 4.5: several images, lining them up, total-protein normalisation) done 2026-10-24; waiting for the user's live test. 3.10 (parity gate) can now be checked. Resume from the first unchecked checkpoint in [Phases and checkpoints](#7-phases-and-checkpoints).

**Commits:** everything goes directly on `main` in this repo, `Karcytics-SDK` and `Karcytics-Distribution`. The Hub (`Karcytics`) keeps its `develop` + `chore/*` branch flow. At least one commit per checkpoint group, conventional-commit messages. Other sessions may have uncommitted edits in these repos, so stage by path.

**Pace:** one phase at a time. After each phase: commit, report what can be tried live, and wait for review before starting the next one. The plugin must stay runnable at every commit.

**Living document.** Change it as we learn; record why in the [decision log](#11-decision-log).

UI concept (interactive mockup): https://claude.ai/artifact/711BaN78TEwiGfkZhRGbYz

---

## 1. Why

Today the module quantifies one image of one blot for one target: load → lanes → bands → fold change, with Ponceau as an optional second pass through the same wizard. About 6,900 lines of source, 1,111 of them in `analysis/western_blot.py` and 912 in `ui/results_widget.py`.

The goal is a tool that covers how blots are actually run and published:

- several images of one membrane (exposures, fluorescent channels, reprobes, total-protein stains, phone photos), including membranes cut into pieces
- named targets with molecular weights
- replicate blots with thorough statistics
- publication figures with their uncropped source
- other gel and blot types (total-protein stains, DNA/RNA gels, dot/slot blots, EMSA, zymography)

The module is renamed **Gel & Blot** everywhere: id `gel_blot`, package `karcytics_plugins.gel_blot`, repo `Karcytics-gel-blot`. No one else uses it, so nothing needs migrating.

The overhaul is UI-first, as agreed: the new workbench is built on a clean domain model wrapping today's algorithms, then the algorithms are corrected and extended underneath it.

```
Images ─► Lanes ─► Bands ─► Normalize ─► Compare
(roles,    (geometry,  (targets,   (loading control,  (replicates,
 placement, ladder,     background, total protein,     statistics,
 cleanup)   curvature)  fitting)    bridge sample)     figure)
```

## 2. Findings this plan fixes

### 2.1 Measured: `karcytics-sdk doctor` (2026-10-22)

0 errors, **306 warnings**:

| Rule | Count | What it means here |
|---|---|---|
| KS342 | 73 | Reads another object's private attribute. The panel reaches into `_wizard._steps`, `_wizard._max_idx` and `results_widget._slots`/`_num_slots`/`_rebuild_slots`. |
| KS360 | 64 | Imports inside functions, mostly hiding import cycles between steps and the panel. |
| KS210 | 37 | A raw Qt widget used where the SDK provides one. |
| KS310 | 31 | `noqa` without a reason. |
| KS302 | 26 | Functions over 80 lines (e.g. `WesternBlotPanel.load_workflow`, 96). |
| KS343 | 24 | `hasattr(self, …)` on attributes that should be set in `__init__`. |
| KS240/242/243 | 15 | Hard-coded colours, hand-built themed stylesheets, combo boxes rebuilt by hand. |
| KS250 | 11 | Standard-library logger instead of the SDK's `get_logger`. |
| KS220 | 7 | Raw Qt dialogs instead of the SDK's `dialogs`. |
| KS300 | 4 files | `western_blot.py` 1,111 lines, `results_widget.py` 912, `image_utils.py` 688, `peak_analysis.py` 633 (limit 600). |
| KS320 | 6 | The same helper written out in several modules (`_build_extra_ui`, `_ensure_canvas`, `_get_status_prefix`). |
| KS133/134 | 2 | No doctor hook in pre-commit or for Claude Code. |

### 2.2 SOLID
- **SRP:** `WesternBlotAnalyzer` owns loading, preprocessing, lane and band detection, manual editing, matching, normalisation and export. `AnalysisState` mixes data with UI metadata (`metadata` holds the wizard position).
- **OCP:** a new background method, lane finder or normalisation means editing the analyzer and the step classes. No registries.
- **LSP:** `PonceauAnalyzer` is an `AnalysisBase` that forwards `*args, **kwargs` to a wrapped `WesternBlotAnalyzer`. "Ponceau" is a second pipeline when it should be an image with a role.
- **ISP:** step classes receive the whole wizard panel and emit on its signals.
- **DIP:** the panel drives step internals (`step._sync_mode`, `_wb_results_step._compute_results`), and steps emit on `self._panel`. In the Hub, `hub_manager.py` falls back to the module id `"western_blot"` for workflows with no module recorded: the Hub shouldn't know any plugin's id.

### 2.3 DRY
- Parallel `ponceau_*` and `wb_*` step classes over shared `base_*_step` bases. They exist only because Ponceau is modelled as a separate flow.
- Band records serialised three ways: `DetectedBand.to_dict`, `AnalysisState.to_workflow_dict`, and the results DataFrame.
- `ponceau.py` and `apply_scientific_bands.py` both list the excluded lane types as string literals (`"Ladder"`, `"Exclude"`, `"None"`, `"Unmapped"`).

### 2.4 KISS
- A back-compat alias (`original_image`) and `getattr(self, …, default)` reads on the dataclass's own fields.
- `from_workflow_dict` defaults to contrast 1.5 / −0.7 while the dataclass defaults to 1.0 / 0.0.
- Up to four image copies held in state (`raw`, `base`, `processed`, `detection`) where one raw image plus transforms would do.
- A slot-based "professor" comparison mode in the results widget that the panel drives through private attributes.

### 2.5 Quantification correctness

These are fixed in Phase 5. Phase 0 documents them as strict `xfail` accuracy tests.

1. **Display contrast changes measured values.** `preprocess` applies α·x+β with clipping to the image that lanes and bands are measured on.
2. **Raw counts lost.** `load_and_convert` rescales to [0,1] and runs `rgb2gray`, so saturation can't be detected and two-colour fluorescent images are destroyed.
3. **The "rolling ball" is an erosion, not an opening.** A min-filter plus box blur sits below the true background, so every area is inflated.
4. **Ponceau "Total lane" sums detected bands**, not the whole lane.
5. **"Set control to 1.0" divides by the first row of the lowest lane**, whichever band that is.
6. **Close doublets merge into one band.** Bands closer than the minimum peak distance (10 px by default) are reported as a single band: a p44/p42-style doublet 8 px apart came back as one band holding both. (Measured 2026-10-23: at 12 px apart both bands are found and their ratio is right, so the ±FWHM windows themselves don't double-count.)
7. **Lanes are straight full-height rectangles** with boundaries at the midpoints between centres, so lane edges and smiling gels are measured as-is.

### 2.6 What the user's own images show (2026-10-23)

Kept locally in `tests/data/private/` (gitignored, because the repo is public).

**`western_chemi_01.png`** (chemiluminescent):
- An 8-bit RGBA export. The alpha channel isn't fully opaque (237–246) and the RGB channels aren't identical, so the reader must handle both properly instead of calling `rgb2gray`.
- Maximum value 216, so it's probably rescaled by the imager software. Treat it as display-scaled data and say so in QC.
- Bands are dark on light. Three lanes (confirmed by the user, 2026-10-23): two experimental lanes, J774A.1 macrophages with and without short LPS stimulation, then the **ladder** on the right. The experiment (MICB 323 Lab 5, P2-01) asks whether LPS activates MAPK signalling; the target is **phospho-ERK1/2 (Thr202/Tyr204)**, a p44/p42 doublet, detected by HRP chemiluminescence on a Bio-Rad ChemiDoc MP. The ladder is most likely Bio-Rad Precision Plus Protein Kaleidoscope (10–250 kDa); its marker colours match the Ponceau photo.
- Black dust specks (1,545 pixels at 0) and pale blotches.
- It looks like **a piece of a larger membrane**.

**`ponceau_photo_01.jpg`** (Ponceau S):
- A phone photo: perspective, paper-towel texture around the membrane, uneven lighting.
- Red stain, plus a **coloured prestained ladder** (blue, pink, yellow-green).
- It looks like the whole membrane, with more lanes than the chemi piece.

What this means for the plan:
1. **Images can cover part of a membrane.** An image needs a *placement* in membrane coordinates (a similarity transform, optionally mirrored), found by matching landmarks such as ladder bands. Phase correlation only works between images with the same framing.
2. **Phone photos are a real input.** They need membrane straightening (four-corner perspective correction), illumination flattening, a membrane ROI, and a stain-aware colour-to-signal conversion (colour deconvolution with a red-stain vector).
3. **Prestained ladders are coloured**, so a colour photo can identify the ladder lane and its marker bands. The ChemiDoc MP also records a colour image of the markers in the same framing as the chemi image, so overlaying the two needs no landmark placement; the protocol overlays them exactly this way.
4. **Artifacts are common.** The tool needs speckle and blotch detection as a QC check, and an *exclude region* brush whose pixels are filled from the surrounding background.
5. **The lane finder fails on this image** (measured 2026-10-23). Asked for 3 lanes, it puts one in the empty left margin (centre 44 px) and merges the second experimental lane with the ladder (centre 375 px). The real centres are about 152, 268 and 367 px. The lane count from the loading plan should constrain the finder, and the finder should look for lane-shaped signal rather than dark mass.

### 2.7 Test gap (closed in Phase 0)
- 11 test files.
- No synthetic ground-truth blots, so no test checks that a number is *right*.
- Three tests only check that something exists (KS371).
- No functional or integration tiers.

### 2.8 Accuracy of today's engine, measured (2026-10-23)

| Scenario | Truth | Today's engine |
|---|---|---|
| Clean blot, fold change | 2, 3, 4 | 2.03, 3.04, 4.03 (within 1.3%) |
| Same, display contrast α 1.6 / β −0.3 | 2, 3, 4 | 6.9, 13.5, 20.2 |
| Same, background rising 40% of full scale top to bottom | 2, 3, 4 | 1.62, 2.24, 2.82 |
| Saturated lane | fold 5.0, flagged | fold 4.16, nothing flagged |
| Ponceau "total" loading ratio | 1.34–2.02 | 1.02–1.03 |
| Second target in the control lane, "control = 1" | 1.0 | 0.40 |
| Lane width (lanes 30 px wide, 56 px pitch) | ≤ 45 px | 56–76 px |

Each row is a test in `tests/functional/` (the bugs as strict xfails).

## 3. Ground rules

1. **SDK first, SDK to the max.** Before writing a widget, dialog, task runner, form, logger, undo stack, citation or image reader, use the SDK's (see [§5](#5-sdk-usage-map)). The doctor is the referee: new and rewritten files must have **zero** doctor warnings, and the baseline only ever goes down.
2. **What goes into the SDK.** Code moves into the SDK only when ≥2 plugins use it, or another plugin clearly can and should, now or as soon as it lands (user, 2026-10-22 and 2026-10-23). When a second plugin already has its own copy, the move and that plugin's switch to the SDK happen in the same change. Each item was checked against the other plugins' code on 2026-10-23:
   - the stage rail: CytoMetrics' `ui/widgets/step_bar.py` is the same one-line step bar, minus statuses
   - the parameter form: CytoMetrics declares `parameters()` in six segmenters and builds `ui/params_form.py` from them
   - illumination flattening: CytoMetrics' `segment/spheroid.illumination()` (polynomial background surface) is what Gel & Blot needs for phone photos
   - the condition plot: CytoMetrics' `ui/widgets/comparison_plot.py` (replicate dots, mean, error bars) is Gel & Blot's Experiment plot
   - statistics: CytoMetrics' replicate-aware `batch.condition_summary`/`condition_points`; the tests are new, and CytoMetrics' Conditions view and Flow's Comparisons tab should offer them

   Rejected: an `ImageView.view_changed` signal. No other plugin aligns side views to a canvas, so it stays in Gel & Blot's `BlotCanvas`. Everything blot-specific stays local. SDK changes land with a version bump before the Gel & Blot commit that needs them.
3. **SOLID in practice.**
   - `analysis/` never imports Qt.
   - Every algorithm family is a `Protocol` plus a registry, so adding one means adding a file, not editing a switch.
   - The UI talks to one session object through its public methods only. No private reads across objects.
   - Views receive what they draw, never the panel.
4. **DRY in practice.**
   - One geometry model is read by every view.
   - One band table is the source of exports, results, figures and statistics.
   - An image's role replaces every parallel "Ponceau vs WB" code path.
5. **KISS in practice.**
   - One raw image per file, never modified. Orientation, placement and crop are transforms and an ROI; display contrast is a view setting.
   - No back-compat code: old workflows don't exist, so nothing is migrated.
   - Delete code as soon as its replacement reaches parity.
6. **Accuracy is tested against ground truth.** Synthetic blots with known amounts, not snapshots of today's output (which would freeze today's bugs). Real images test the readers, cleanup and UX.
7. **Cite published methods in the app and in every export**, through the SDK citation registry. Entries are checked against Crossref when added, never written from memory.
8. **Licenses: 100% sure or not at all.** Only dependencies with an explicit license compatible with PolyForm Noncommercial (BSD, MIT, Apache). `check-licenses` gates every commit. GPL packages such as `pingouin` are out.
9. **Pre-commit gates commits.** While iterating, run only the tests for the area being changed.
10. **Real lab images stay local** (`tests/data/private/`, gitignored). Tests that use them skip when the folder is absent. Publishing them takes the user's explicit approval.

## 4. UX principles: obvious for a first-timer, complete for an expert

The workbench has to be usable by someone who has never opened Karcytics, without a separate "beginner mode" (two modes would double every screen; KISS).

| Principle | How it shows up |
|---|---|
| **Start with something on screen** | The start page offers *Drop a blot image*, *Open a sample blot*, and recent workflows. The bundled sample blot is synthetic (made by the test fixture), so a first-timer can explore before risking their own data. |
| **Do the obvious thing automatically** | Opening an image runs orientation, lane finding and band finding with defaults. The user starts by correcting, not by configuring. |
| **One instruction, one main button per stage** | The stage panel always opens with a plain sentence ("Check that each lane sits between two dashed lines") and one primary action ("Find lanes again"). |
| **Progressive disclosure** | Each stage shows 2–4 basic settings. Everything else sits under *Advanced*, generated from the algorithm's declared parameters, each with a help tooltip and units. |
| **Problems come with a fix** | Stage lights go amber or red with a plain sentence and a *Fix* button where one exists ("Lane 3 is saturated in Chemi 30 s. Use Chemi 10 s for p-ERK"). |
| **Spatial, not numbered** | Lane information sits above its lane and results below it, so nobody has to map "Lane 5" between panels. |
| **Nothing is final** | Any stage can be reopened at any time and later stages update live. Every edit is undoable (Ctrl+Z / Ctrl+Shift+Z). |
| **Consistent gestures** | The same mouse actions everywhere (table below). Press **?** to see them over the canvas. Hovering anything shows its action in the status line. |
| **Words, not jargon** | "Background" before "rolling ball", "signal-to-noise" before "SNR". Terms of art are kept, with a tooltip on first use. Units are always shown. |
| **Statistics answer a question** | The user picks the question ("Is each treatment different from control?"). The tool recommends a test from the design and the assumption checks, and says why in one sentence. Experts can override every choice. |
| **Colour is never the only signal** | Saturated values are hatched and prefixed with ≥. Status lights also carry an icon and text. Colours come from the theme. |
| **Flexible where experts need it** | Every automatic result can be overridden by hand. All parameters are exposed under *Advanced*, and *Save as my defaults* is remembered per user via `PluginConfig`. Factor rows in the loading plan are user-defined. Every number is exportable. |
| **Learn by doing** | Academy courses (Phase 10) run on the bundled sample blots. |

### Interaction model (the same on every stage)

| Gesture | Action |
|---|---|
| Click | Select a lane, band or target. The selection is shared by the header, canvas, trace and results. |
| Double-click in a lane | Add a band there (snapped to the nearest peak). |
| Drag a dashed line | Move a lane edge. |
| Right-click | Context menu for what's under the cursor (split or merge lanes, add a gap, delete a band, name a target, exclude a region). |
| Shift + drag on a lane | Draw a manual integration window. |
| Middle-drag or Ctrl+drag / wheel | Pan / zoom. All aligned views move with the canvas. |
| ← → and ↑ ↓ | Previous/next lane, previous/next band. |
| Ctrl+Z / Ctrl+Shift+Z | Undo / redo. |
| ? | Show the shortcuts over the canvas. |

### Screen layout

The mockup omits one thing: a **stage panel** on the right. It holds the instruction, the primary action, the settings and the issue list for the current stage. The lane trace sits between the bench and the stage panel.

```
┌ top bar: Membrane | Experiment | Figure · assay chip · stage rail (Images › Lanes › Bands › Normalize › Compare) ┐
├ membrane rail ┬ loading-plan header (aligned to lanes) ┬───────────┬ stage panel ───────────┤
│ images +      ├ MW ruler │ blot canvas │ targets │ lane trace│ instruction + action    │
│ roles +       │          │             │         │           │ basic settings          │
│ saturation %  ├──────────┴ results strip (aligned) ┴─────────┤ ▸ Advanced              │
│               │                                     readout   │ issues (with Fix)       │
└ experiment shelf (other membranes in this experiment) ────────┴─────────────────────────┘
```

## 5. SDK usage map

| Need | SDK piece | Replaces |
|---|---|---|
| Plugin shell, undo/redo | `PluginBase`, `push_state`, `bind_undo_history`, `UndoHistory` | Panel-level history handling |
| Background work | `submit_task`, `FunctionalTask` (with progress), `TaskHandle.cancel/detach` | Hand-wired task signals |
| Debounced live recompute | `Debouncer` | Ad-hoc timers |
| Image reading | `contrib.imaging.read_image` (native dtype, channels, pixel size, OME/ImageJ/ND2) | `load_and_convert` |
| Canvas | `ImageView` (zoom, pan, fit, empty state, file drop, named layers), `array_to_pixmap`, `ZoomControls` | Most of `ui/image_canvas.py` |
| Charts | `LayeredMatplotlibCanvas`, `style_axes`, `AxesColors`, `RenderPipelineController` | Raw matplotlib figures in `results_widget.py` |
| Widgets | `PrimaryButton`, `SecondaryButton`, `BioToggleButton`, `BioComboBox`, `repopulate_combo`, `BioSpinBox`, `BioDoubleSpinBox`, `BioTableWidget`, `BioSplitter`, `BioScrollArea`, `BioSectionLabel`, `BioCaptionLabel`, `BioStatusLabel`, `BioHelpButton`, `ModuleCard` | 37 raw Qt widgets (KS210), 3 hand-rebuilt combos (KS243) |
| Dialogs and feedback | `dialogs.*` (`get_image_path`, `get_save_path`, `ask_yes_no`, `confirm_destructive`, `show_error`), `show_toast` | 7 raw dialogs (KS220) |
| Theme | `Colors`/`theme_manager` via `apply_component_style` | 11 hard-coded colours (KS240) |
| Logging | `get_logger` | 11 stdlib loggers (KS250) |
| Save, load, autosave | Project-manager workflows, `WorkflowContext`/`WorkflowAttachment`, `setup_workflow_autosave` | Custom load path in `load_workflow` |
| Preferences | `PluginConfig`, `populate_preferences` | — (new: defaults, preview switch) |
| Citations and methods | `Citation`, `MethodStep`, `methods_text`, `to_bibtex`, `CitationLabel`, `CitationsPanel` | — (new) |
| Teaching | `AcademyManager`, `AcademyStepDriver`, `TutorialOverlay`, `open_academy` | — (new) |
| Signals | `safe_disconnect`, `move_to_gui_thread`, `Signal(object)` for dicts | — |
| Quality gates | `karcytics-sdk doctor --baseline`, `check-licenses`, `testing.contract`, `testing.ui_daemon` | — |
| **New in SDK (Phase 1)** | `StageRail` (horizontal stepper with per-stage status) | CytoMetrics' local `StepBar`; the vertical `StepIndicator` doesn't fit a top bar |
| **New in SDK (Phase 1)** | `Param` + `ParamsForm` (declared parameters → generated Basic/Advanced form) | CytoMetrics' `segment/base.Param` + `ui/params_form.py` |
| **New in SDK (Phase 4)** | `contrib.imaging.illumination()` (smooth background surface, robust to objects) | CytoMetrics' `segment/spheroid.illumination()`, moved rather than copied |
| **New in SDK (Phase 7)** | `contrib.stats` and `contrib.experiment`: grouping, summaries, tests, effect sizes, power (§7, Phase 7) | CytoMetrics' `batch.condition_summary`/`condition_points` and experiment grouping |
| **New in SDK (Phase 7)** | `ConditionPlot` widget (replicate dots, mean ± SD/SEM/CI, significance brackets) | CytoMetrics' `ui/widgets/comparison_plot.py`, moved and extended |

## 6. Target architecture

```
karcytics_plugins/gel_blot
  analysis/                       no Qt; strict typing; fully unit-tested
    model/
      image.py        BlotImage: raw array (native dtype, never modified), role, exposure_s, channel,
                      detector max → saturation mask; Orientation (rotate/flip/invert) as a transform;
                      Placement (similarity transform, optional mirror) into membrane coordinates;
                      exclusion mask (painted-out artifacts)
      signal.py       colour → signal conversion: grey, single channel, stain-vector deconvolution
      geometry.py     Geometry protocol; LaneGeometry (edges, per-lane centreline for curvature, ROI);
                      GridGeometry (dot/slot blots, Phase 9)
      plan.py         LoadingPlan: LaneSpec(name, kind: sample|ladder|standard|bridge|blank,
                      factors: dict[str, str], biological_replicate, amount)
      target.py       Target(name, expected_mw, window, role: target|loading|total_protein)
      membrane.py     Membrane: images (each with placement), geometry, targets
      experiment.py   Experiment: membranes, shared plan template, replicate assignment
    stages/           one Protocol + registry per family; each implementation declares
                      id, label, params (SDK Param), citations, describe() → MethodStep
      prepare/        perspective (four-corner), flatten (illumination), despeckle detection
      lanes/          projection (today's), periodicity, plan-constrained, manual
      background/     rolling_ball (true opening), lane_edge, linear, als
      bands/          peaks (today's), peak_fit (Gaussian/EMG mixture)
      integrate/      window, valley_split, volume_2d
      calibrate/      log_linear, cubic, point_to_point; ladders.json presets (incl. marker colours)
      place/          landmarks (similarity/affine from point pairs), phase_correlation, manual
      normalize/      loading_target, total_protein, none
    qc.py             Check protocol → Issue(stage, severity, message, lane, target, fix)
    quantify.py       Membrane → BandTable (tidy pandas: one row per lane × target × component)
    results.py        BandTable → ResultTable (normalised, fold change, flags)
    statistics.py     blot-specific layer over SDK contrib.stats: log-ratio handling, replicate
                      structure from the plan, the question → test recommendation
    session.py        BlotSession: the single owner; command methods; stage dependency graph
                      (editing lanes marks bands, normalise and compare stale)
    state.py          GelBlotState (PluginState); no v1 migration
    assays.py         AssayPreset (data only): axes, units, stages, default stage choices, checks
    export/           tables (csv/xlsx), figure, supplement, report (methods + BibTeX + hashes)
    citations.py      this plugin's Citation entries
  ui/
    panel.py          PluginBase: builds views, connects them to the session; nothing else
    start_page.py     drop/open image, sample blots, recent workflows, assay choice
    bench/
      lane_axis.py    shared x/y mapping that the aligned views follow (from BlotCanvas.view_changed)
      blot_canvas.py  ImageView + layers: lanes, bands, saturation, exclusions, selection, placement overlay
      plan_header.py  loading-plan rows aligned to lanes; inline edit; paste from spreadsheet
      mw_ruler.py     px → kDa/bp once calibrated
      target_column.py, lane_trace.py, results_strip.py, readout.py
    membrane_rail.py  images, roles, exposure/channel, saturation %, placement status
    stage_panel.py    instruction, primary action, ParamsForm, CitationLabel, issues with Fix
    experiment_view.py, stats_view.py, figure_view.py, shelf.py
    dialogs/          placement (landmark pairs side by side), straighten photo
```

Dependency direction: `ui → analysis.session → analysis.{stages, model, qc, quantify, statistics}`. Nothing in `analysis` knows about `ui`. Views get the session (or a narrower read interface) by constructor injection.

## 7. Phases and checkpoints

Every checkpoint ends with:
- the tests for what it touched passing
- zero doctor warnings in new or rewritten files
- the plugin runnable
- a line in the report saying what can be tried live

### Phase 0: safety net, tooling and the rename
- [x] 0.1 This plan; real images stored in `tests/data/private/` (gitignored).
- [x] 0.2 **Rename to Gel & Blot.**
  - In this repo: package `karcytics_plugins.western_blot` → `karcytics_plugins.gel_blot`; `[project].name`, plugin `id`, `display_name`, `entry_point`, `tags`, `homepage`, description; `__plugin_id__`; class names (`WesternBlotPanel` → `GelBlotPanel`); CI release asset names; README, CLAUDE.md, docs, mkdocs. The signing hook regenerates `security.json`.
  - Distribution: `registry.json` key `gel_blot` and `repo_url` (the current URL is still the old `BioPro-western-blot`).
  - Hub (on a `chore/` branch from `develop`): ECOSYSTEM.md, README, CLAUDE.md, docs. Remove the hard-coded `"western_blot"` fallback in `hub_manager.py` rather than renaming it.
  - Website: module data and copy.
  - SDK: the doc and docstring mentions.
  - GitHub: rename the repo to `Karcytics-gel-blot` (GitHub redirects the old URL) and update the local remote. The local folder name is the user's to change.
  - **Done:** plugin `a38fad3` + `255fbdc` (ledger re-signed; the pre-commit hooks had never been installed in this clone, so none had run); Hub `20f7d64` on `chore/rename-gel-blot`; Distribution `cf853f3`; SDK `daadcc3`; CellAtlas `8747179`; website links `21df065`; GitHub repo renamed. Kept on purpose: the legacy `WesternBlotAnalyzer` (deleted at 3.10), the CI signing identity "Karcytics Western Blot CI Pipeline" (inside a delegation certificate signed with the author key; re-issuing it is optional), "western blot" as the technique's name in docstrings and copy, history in other plans. Left for later: the website's module page and its slug (Phase 10, with new screenshots; `modules.ts` also had another session's uncommitted edits), Flow's one comment (Flow had another session's uncommitted work), the Hub's workflow list prettifying `gel_blot` as "Gel Blot" instead of using the display name.
- [x] 0.3 Doctor in pre-commit (`karcytics-sdk doctor --baseline`), a committed `.karcytics-baseline.json`, and the Claude Code hook (KS133, KS134). **Done:** also in the release CI lint job. Baseline 301 warnings after 0.7.
- [x] 0.4 Test tiers and markers to match CytoMetrics and Flow: `tests/{unit,functional,integration,ui,fixtures,data}`, plus `functional`/`slow`/`ui`/`real_data` markers. Release CI gates on everything except `ui`. **Done:** pre-commit runs `unit` + `functional`.
- [x] 0.5 `tests/fixtures/synthetic_blot.py`: builds a blot from lanes × targets × known amounts. It has knobs for exposure gain, bit depth (8/12/16), detector saturation, smile, background gradient, speckle and noise. It returns the ground truth with the image, and also produces the bundled sample blot. **Done:** 13 tests check the truth against the rendered pixels.
- [x] 0.6 Accuracy tests for the current engine on synthetic blots. Each bug in §2.5 is an `xfail(strict=True)` that Phase 5 must flip. **Done:** 2 passing + 7 strict xfails; results in §2.8.
- [x] 0.7 Integration test that starts the real `ui_daemon` through `karcytics_sdk.testing.ui_daemon`; contract test via `testing.contract`. Replace the three existence-only tests (KS371). Smoke tests that load the two real images (skipped when absent). **Done:** the daemon test passes in under 4 s; real-image tests include one strict xfail for the lane finder (§2.6).

### Phase 1: SDK foundations (SDK repo first, then a version bump)
- [x] 1.1 `StageRail`: horizontal, clickable stages, each with a status (todo, busy, ok, warning, error), an icon plus colour, and a tooltip listing its issues. Themed, keyboard-reachable. Tests in the SDK. **Done:** SDK `beec66f`; CytoMetrics switched in the same change (`21b946c`, its `StepBar` deleted).
- [x] 1.2 `Param` + `ParamsForm`:
  - Parameter types: number (unit, range, step), integer, choice, bool, each with help text and a basic/advanced flag.
  - The form generates Basic and *Advanced* sections, offers reset to default, and saves "my defaults" through `PluginConfig`.
  - Ported from CytoMetrics' `Param` and `params_form.py`. CytoMetrics' `channel` kind became the generic `options` kind with a `source`; µm/px display became a pluggable unit display. **Done:** SDK `beec66f`; CytoMetrics `21b946c` (its form is now a thin subclass adding `set_scale`/`set_channels`).
- ~~1.3 `ImageView.view_changed`~~ dropped on 2026-10-23: no second user. `BlotCanvas` (3.2) emits it locally.
- [x] 1.4 SDK version bump and release (waits on the user, as CytoMetrics' 1.7 did). Gel & Blot raises `karcytics-sdk>=` to match. **Done locally:** SDK 3.3.0 committed; Gel & Blot and CytoMetrics require `>=3.3.0`. The PyPI release happens when the user pushes SDK `main`; neither plugin's CI can resolve until then.

### Phase 2: domain model and session (no Qt)
- [x] 2.1 `BlotImage` read through SDK `read_image`:
  - The native dtype is kept and the raw array is never modified. Alpha is dropped and RGB is kept for the signal conversion. Detector max comes from the dtype or metadata, giving a saturation mask.
  - Orientation (rotate, flip, invert) is stored as a transform. Rotation resamples once, into a cached measured image.
  - Contrast is a display setting only (fixes §2.5.1–2 as a side effect of the model).
- [x] 2.2 `signal.py`: grey for grey images; the channel (or stain-vector deconvolution) that maximises stain contrast for colour images. **Done:** grey, luminance, or the most contrasted channel (a Ponceau photo reads its green channel). Stain-vector deconvolution moves to Phase 4 with the colour ladder work. Band polarity comes from the median pixel (most of a blot is empty membrane); the legacy `auto_detect_inversion` missed light bands on a dark background.
- [x] 2.3 `Geometry` protocol and `LaneGeometry`: edges, per-lane centrelines (straight for now), crop as an ROI.
- [x] 2.4 `LoadingPlan`: lane kinds, user-defined factor rows, biological-replicate ids, amounts. Parsing of text pasted from a spreadsheet (tab-separated) and CSV import.
- [x] 2.5 `Target`, `Placement` and `Membrane`. **Done:** `Target` (named rows; loose bands are grouped into unnamed rows so nothing is dropped) and `Membrane` (decisions only, immutable, the undo snapshot). `Placement` waits for Phase 4.3, its first user.
- [x] 2.6 Stage protocols and registries. The first implementation in each family **wraps today's algorithm unchanged**, so the UI phase isn't blocked on fixes. Each declares its `Param`s, citations and `describe()`.
- [x] 2.7 `quantify.py` → `BandTable`; `results.py` → `ResultTable`. Exports and the results strip read only these.
- [x] 2.8 `qc.py` with the first checks: saturation, display-scaled 8-bit export, low signal-to-noise, no ladder, no control lane, sample lanes without a name. Each issue names its stage, and has a fix where one exists.
- [x] 2.9 `BlotSession`:
  - Command methods (set orientation, set lanes, split/merge/gap, add/remove/adjust band, name target, set plan, exclude region, choose stage method or params).
  - A stage dependency graph that marks downstream stages stale.
  - Snapshots for the SDK `UndoHistory`.
  - **Done (2.1–2.10):** Qt-free, under `analysis/` (`model/`, `stages/`, `profile.py`, `quantify.py`, `results.py`, `qc.py`, `pipeline.py`, `derive.py`, `commands.py`, `session.py`; `GelBlotState` in `state.py`). Commands are grouped as `session.images`, `session.lanes` and `session.bands`; numbers are derived on demand and cached by their inputs, so undo and load need no bookkeeping. The default band finder gives the legacy `analyze_lane`'s positions and areas exactly (parity test), now read in signal space. Citations checked against Crossref: Otsu 1979, SciPy 1.0 (2020), scikit-image (2014). Both real images open in the session (8-bit flagged).
- [x] 2.10 `GelBlotState` (`PluginState`) round-trip through the project manager. No v1 loader.

### Phase 3: the new workbench (behind a preview switch until parity)
- [x] 3.1 Thin `panel.py` and the start page (drop/open, *Open a sample blot*, recent workflows). A *Use the new workbench (preview)* preference via `populate_preferences`; the old wizard stays the default. **Try live:** open an image in the new shell.
- [x] 3.2 The bench layout:
  - `BlotCanvas` on `ImageView` with layers for lanes, bands, saturation, exclusions and selection. It emits `view_changed` (the visible scene rect after zoom, pan, fit or resize) itself.
  - `LaneAxis` keeps the header, ruler, trace and strip aligned through zoom and pan.
  - The ruler shows px until a ladder is calibrated.
- [x] 3.3 Stage rail (SDK) and stage panel: instruction, primary action, `ParamsForm`, "Powered by" `CitationLabel`, issues with *Fix*.
- [x] 3.4 Images stage (single image for now): auto orientation, rotate/flip/invert, crop ROI, display contrast, an *exclude region* brush. Applying it re-runs lanes and bands with defaults.
- [x] 3.5 Lanes stage: auto-find, constrained by the plan's lane count when one is set; drag edges; split, merge and gap from the context menu; ← → selection.
- [x] 3.6 Loading-plan header:
  - Inline editing and spreadsheet paste.
  - Factor rows can be added or removed; a factor builder fills ± patterns.
  - A lane-kind chip, a replicate column, and a CSV import/export of the plan.
- [x] 3.7 Bands stage:
  - The target column: click a band row, then *Name this target* (with MW).
  - The lane trace shows the profile, background and integration windows.
  - Click to add a band, Shift+drag for a manual window, right-click to delete.
- [x] 3.8 Normalize stage and results: loading-control target, control lane, results strip with hatched saturated bars, readout, table view (`BioTableWidget`), CSV/XLSX export.
- [x] 3.9 Undo/redo everywhere, the **?** shortcut overlay, a status hint line, toasts, autosave via `setup_workflow_autosave`, save/load through the project manager.
- **Done (3.1–3.9):** `ui/workbench/` (`panel.py`, `start_page.py`, `bench_presenter.py`, `stage_panel.py`, `stage_controls.py`, `preferences.py`, `bench/`). Turned on in Preferences → Workbench (both panels offer it); `get_panel_class()` picks the panel. The sample blot is the synthetic generator, moved from `tests/fixtures/` into `analysis/synthetic.py` (one copy; the tests import it from there). Results export to CSV and XLSX (`openpyxl` added; the wizard's XLSX export had no writer installed). 14 UI tests drive the panel like a user. Not yet: exposure/channel per image (Phase 4), the **ruler in kDa** (Phase 6), the trace drawn with `LayeredMatplotlibCanvas` (a plain QPainter view follows the canvas rows more simply), the factor builder as one dialog (three prompts for now).
- [x] 3.9b **Guided UI rebuild** (after the user's first look: "confusing, unintuitive and overwhelming"; mockup https://claude.ai/artifact/4Yk9foi5WhPqhKNBg79BLu). Thirteen steps in four stages replace the five-stage rail: Prepare (check image, straighten, crop), Lanes (find lanes, name samples), Bands (background, find bands, name proteins, sizes), Results (normalise, compare, figure, export).
  - The step bar shows each stage on the user's own blot (live thumbnail), a one-line status and its steps (✓ done, ! needs you). `analysis/steps.py` holds the steps and their checklists (Qt-free; worded through the QC checks). Confirmed steps are saved with the workflow (`GelBlotState.steps_done`).
  - The guide panel: where you are, the step's sentence, a checklist that ticks itself with inline fixes (`apply_fix` takes `loading:<target>`, `control:<lane>`, `auto_orient`), the step's controls, *Fine-tune* (the method boxes with help and citations), Back and a Continue that says where it goes (Ctrl+Enter).
  - Each step shows only what it needs; the pane beside the blot fills the space with what helps: histogram and file facts, a band-row loupe and per-lane band heights, a crop preview, the lanes table and an across-lane profile with a column profile under the blot, the editable sample table, the lane trace, the ladder lane, the per-lane normalisation table. After cropping, later steps fit the view to the crop.
  - Compare (group means, SD, SEM, 95% CI, CV, ratio, chart with lanes as dots, "before you trust it"), Figure (live preview of the planned layout) and Export (nine outputs with presets and a workbook preview; `analysis/export.py` writes the workbook, tidy CSV, lane profiles, methods + BibTeX, with the image SHA-256 and every parameter) use the whole stage. Tests, Prism table, figure, supplement and report are marked with their phase.
  - The straighten angle now applies as you drag, type or use the arrows (it needed Enter); the shortcuts are a small card under ?; the start page is rebuilt (drop zone, the four stages on the sample blot, recent blots, tips).
  - 22 UI tests and 8 functional tests (`test_guide_and_export.py`).
- [x] 3.9c **Polish after the second live look** (2026-10-24): the start page fills the window (stages in a 2 × 2 grid whose pictures grow, *What you take away*, no Academy card: none is planned for this module); the toolbar's icons stay visible after a theme change (`StyledButton`: the SDK button re-applies its own style on every change); captions inside cards no longer paint a dark box. One shared pointer (`Selection.pointer`): pointing at the blot, the ruler, the plan header, the column profile, a chart or a table row marks the same spot everywhere, with a crosshair and the lane tinted on the blot and the signal there in the status line. Every chart has labelled axes (`bench/charts.py`); the pane beside the blot starts level with the plan header and its chart takes the spare height; Normalise shows each lane's loading.
- [x] 3.10 **Parity gate.** Everything the old wizard does must work in the new bench:
  - invert, rotate, crop
  - lanes: auto, drag, split, merge, gap
  - bands: auto, add, delete, Shift+drag
  - Ponceau normalisation (as an image role, landing in 4.5; the gate waits for it)
  - fold change
  - CSV/XLSX/PNG export

  It must also handle the user's own chemi and Ponceau images end to end. Then the new bench becomes the default and the old code is deleted:
  - `ui/steps/`, `setup_screen.py`, `results_widget.py`, `lane_profile_dialog.py`, `canvas_items.py` (as replaced)
  - `PonceauAnalyzer`, `ApplyScientificBandsAction`, `WesternBlotAnalyzer`

  Finally, lower the doctor baseline.

  **Done (2026-12-04, 1.3.0):** on the user's call the workbench is the only UI. Deleted the wizard (`ui/gel_blot_panel.py`, `ui/steps/`, `setup_screen.py`, `results_widget.py`, `image_canvas.py`, `canvas_items.py`, `lane_profile_dialog.py`), the preview switch (`ui/workbench/legacy.py`, `preferences.py`), the legacy engine (`western_blot.py`, `ponceau.py`, `band_matching.py`, `image_utils.py`, `actions/`, `AnalysisState`), the wizard-only lane helpers (`split_lane_at`, `merge_lanes_at`, `insert_gap_at`) and their tests. The `ui.*` mypy exemption is gone (two narrowing fixes). Doctor warnings 302 → 15; baseline lowered. The legacy-engine xfails went with the engine.

### Phase 4: several images per membrane
- [x] 4.1 Membrane rail: add images, assign roles, read exposure and channel from metadata (editable), thumbnails, saturated %, placement status. **Done:** the list sits at the top of Check image (`bench/membrane_views.py`); `session.other_images` adds, removes, sets the role and exposure. The exposure is read from any text the file carries (`model/exposure.py`); the SDK reader has no exposure field and only this plugin needs it. Per-image channel choice waits for 4.6. The sample blot now comes with a same-framed Ponceau-style stain (`synthetic.total_protein_spec`).
- [x] 4.2 **Photo straightening:**
  - Detect the membrane's four corners (or let the user drag them) and correct the perspective.
  - Flatten the illumination and set a membrane ROI that excludes the paper or bench. The flattening is CytoMetrics' `illumination()`, moved into SDK `contrib.imaging` first (with its tests) and adopted by CytoMetrics in the same change, so there is one copy.

  **Done (2026-12-03):** SDK 3.3.8 `contrib.illumination` (`illumination`, `flatten`; NumPy/scikit-image, NaN-aware; CytoMetrics switched in the same change, `8ab5bd8`). `analysis/membrane_photo.py`: `find_corners` splits the photo by brightness and by texture (a membrane is smooth, a bench has grain), keeps the part holding the middle that doesn't run off three edges and best fills its corners' quadrilateral, then fits a straight line to each side of its convex hull; `rectify` (projective warp onto an upright rectangle, so the membrane is the whole image: the ROI), `flatten_lighting` (one surface for every colour, in the file's dtype). `ImageEntry.corners`/`flatten` are applied before orientation (`Derivations.image_at`; `raw_image_at` is the file as taken), so crop, angle, lanes and line-up work on the squared-up image unchanged; squaring up starts crop, exclusions, angle and a photo's line-up again. Check image has *Find the corners* / *Mark the corners* / *Undo squaring* / *Even out the lighting*. *Mark the corners* shows the photo as taken and takes four clicks, in any order (put in order around their middle, `ui/workbench/corner_marking.py`); clicking replaces dragging handles. On the user's Ponceau photo the automatic corners sit on the membrane. On the user's photo (squared up, flattened, green channel, turned upright: it lies a quarter turn from the blot) the lane finder boxes the two sample lanes and the ladder, plus two boxes on bare membrane that the plan's lane count trims.
- [x] 4.3 **Placement:**
  - Landmark pairs (click the same ladder band in both images, ≥2 pairs → similarity, ≥3 → affine), with mirror detection and a residual readout.
  - Phase correlation for images with the same framing.
  - A blend/flicker toggle to check the result, and a manual nudge.

  **Done:** a new step, *Line up* (Prepare, after Crop), with the other image beside the blot. `model/placement.py`: `Placement` (2 × 3 affine from the other image's oriented pixels to the measured image's), `fit_landmarks` (similarity; with ≥3 pairs the mirrored fit is tried too; *Allow a stretch* gives an affine), per-pair errors and RMS, `warp_onto` (NaN outside the image). Same framing follows the measured image's orientation, so straightening later keeps them together. Deviation: phase correlation locked onto bands when the two images show different proteins (a blot and its stain), so same framing finds only the sideways shift, from the lanes' column profiles, and the user nudges the rest. Blend only, no flicker.
- [x] 4.3b **Prepare each image the same way** (the user's third live look, 2026-10-24). Check image, Straighten and Crop work on one image at a time (`Selection.subject`, the *Preparing:* bar above the image, *Show* in the image list); Continue confirms each step for the blot, then the Ponceau photo (`PrepareOrder`). `MembraneImages.prepare(index)` gives any image the blot's commands. A photo cropped to the same part of the membrane as the blot lines itself up from the two crops and snaps onto the lanes (`refit`); Line up is now a check: a two-colour overlay (blot green, photo magenta, dark where both agree; each image stretched from its median), a snap, nudges, *from the crops again*, and matching points for experts. The blot opens unstraightened and is straightened when Straighten first shows it; a quarter turn re-levels. Display is one two-handle slider; the histogram counts the pixels inside the crop; exposure fields are gone from the list (still read from metadata and exported). Excluded specks are now filled in from their sides before anything is measured (5.6). File dialogs open in the project's assets folder (SDK `9e0b3a4`, `project_assets_dir`).
- [x] 4.3c **One image at a time, crop before straighten** (the user, 2026-10-24: "do one blot all steps … then the Ponceau"). Prepare is Check image → Crop → Straighten; the blot goes through all three, then Continue brings the photo back to Check image, and only then Line up (`PrepareOrder.finish`). A crop (and every exclusion) turns with its image: `follow_crop` moves its centre through the turn and keeps its size (`to_oriented`/`from_oriented` invert `Orientation.apply`, tested against it). Straighten zooms to the crop. The sample table opens for typing again: it was rebuilt on every click (the click selects a lane), which threw away the editor.
- [x] 4.3c′ **Straighten before Crop again** (the user, after trying crop-first): Prepare is Check image → Straighten → Crop, still one image start to finish; a crop drawn earlier still turns with its image.
- [x] 4.3d **Lanes all one width** (the user: "each lane MUST be the same width"). Found lanes are made the median width about their centres (`LaneGeometry.uniform`, never overlapping); dragging any edge sets every lane's width (`resized`); a *Lane width* box in Find lanes. The Lanes pane plots the selected lane down its length (`DownLaneView`, bands as peaks, found bands dashed) in place of the across-the-lane hill.
- [x] 4.3d′ **Tight crops** (the user's screenshot: lanes split in two). A frame cut close to the lanes made the autocorrelation's first peak half the pitch (a dip inside each lane's top), so the top-hat ate the lanes. The pitch is now the first peak where the shifted profile matches itself (a positive correlation; the half-pitch peak is negative), searched up to 80% of the width. Regression test with the user's frame.
- [x] 4.3e **Bands as rows across the lanes** (the user: "bands should line up across lanes"). The sample lanes' corrected profiles are averaged and the bands found on that (`stages.bands.band_rows`); every sample lane gets a band in each row, integrated over the same rows. Ladder lanes (and every lane, with fewer than two samples) find their own. Changing which lane is the ladder finds the bands again. Overlapping windows are cut at the valley between the peaks (`split_at_valleys`: the first half of 5.2).
- [x] 4.3f **Normalise shows the stain** (the user: "for normalising with Ponceau I should be looking at the Ponceau, not the blot"). Normalising to total protein, the canvas shows the lined-up stain with the lane frames and no band boxes (`BenchPresenter.stain_shown`); *Show the stain* switches back to the blot.
- [ ] 4.4 Coloured prestained ladders: find the ladder lane and its marker bands from colour, using `ladders.json` marker colours. These also become placement landmarks.
- [x] 4.5 Total-protein normalisation from an image with the total-protein role, integrating the **whole lane** of each placed lane (fixes §2.5.4). Ponceau is now just this role. **Done:** `quantify.whole_lanes` sums each lane's median profile above a per-row membrane background (the space between lanes, or the row's faintest pixels after smoothing when lanes touch). The `total_protein` normaliser gives factors relative to the average sample lane. Within 3% of the truth on a same-framed stain and 5% on a turned, mirrored, rescaled photo (`tests/functional/test_membrane_images.py`; the legacy engine's xfail stays until the legacy code goes at 3.10). QC: unplaced images, a loose landmark fit, lanes off the stain, a saturated stain.
- [x] 4.6 Multichannel files become one image per channel (LI-COR 700/800, Azure, iBright exports).
  **Done (2026-12-03):** a file whose channels are detector channels (named, and not just Red/Green/Blue; or a few pages with no channel axis, read as `Page n`) opens as one image per channel: the first is measured, the others are lined up already (same pixels: same framing), named `<file> · <channel>`, role Signal until the user changes it. Adding such a file adds every channel in one step. Two-channel synthetic: the stain channel set to Total protein normalises the target channel to its true loading within 5% (`tests/functional/test_multichannel.py`). A real LI-COR Odyssey CLx export (one float16 TIFF per channel, with a resolution pyramid) opens unsaturated and its 700 channel lines up on the 800 as the same framing; no multi-channel single file from Azure/iBright tried yet. Measuring a target on one channel against a loading control on another (multiplex) is 9.2.
- [x] 4.7 Exposure advisor: suggest the longest unsaturated exposure per target. A target can be measured on a different exposure from the loading control.
  **Done (2026-12-03):** `analysis/exposure_advice.py`: with two or more lined-up signal images that have an exposure time, each named target's best exposure is the longest on which none of its sample bands clip (else the shortest). `Target.on` (an `ImageEntry.key`: file and channel) measures a target on another image: its bands are read from that image's lanes, lined up onto the blot (`Derivations.traces_on`), and the band table says which image (`image` column). A QC warning (saturated here, not there) or note (clearer on a longer exposure) on Find bands offers *Measure it there*. Synthetic series (60 s and 15 s): the strong target moves to 15 s and gives true 1:2:3 folds unsaturated; the faint loading control stays on 60 s, and the two normalise across exposures. Also found: shared rows split a saturated band's flat top as a "close pair"; a band with clipped rows is now never split.
- [x] 4.8 Artifact QC: speckle and blotch detection inside lanes, with *Exclude these* as the fix.
  **Done (2026-12-03):** `analysis/artifacts.py`: a speck rises far above both a running median along its row (a lane wide) and one down its column (a band rises above only the second), by ≥ 8 robust SDs of the noise and ≥ half the signal around it, covers ≥ 4 pixels, and stays small and round-ish. `session.specks()`; a QC warning on Crop and Find bands with *Exclude them* (one undo step, `ImageCommands.exclude_all`). Synthetic: none on a clean blot or its bands, ≥ 75% of in-lane dust found (a speck on a strong band is left alone). The user's chemi image: 3 specks, all real black dots. Fix links now read *Exclude them* / *Fit peaks* instead of *Fix*.
- [x] 4.9 Readers: MD/Typhoon `.gel` (square-root encoded) via `tifffile`, if verified. Others export TIFF, so no proprietary parsers.
  **Done (2026-12-03), verified on real Typhoon scans** (a phosphor dot blot and a Cy5 EMSA gel, public CC BY files; `tests/functional/test_public_images.py`): `model.image.read_md_gel` reads the MD tags with tifffile and decodes the stored page itself (MDFileTag 2: (stored/65535)²; 128: stored/65535), so a pixel reads as its share of full scale and a saturated one as 1. A square-root-encoded synthetic scan opens and gives true folds within 3% (`tests/unit/analysis/test_md_gel.py`). `.gel` can be dropped on the canvas; the SDK's open dialog reaches it through *All Files*. 

### Phase 5: quantification correctness (flip the Phase 0 xfails)
- [x] 5.1 Background methods: a true rolling ball (an opening; 1-D and 2-D via `skimage.restoration.rolling_ball`), lane-edge, linear, asymmetric least squares (§2.5.3).
  **Done in part (2026-10-24):** *Rolling ball* (a flat 1-D opening, Sternberg 1983, checked against Crossref) is the new default; *Smooth curve (ALS)* (Eilers & Boelens 2005, a report with no DOI) is offered; the rolling minimum stays for parity. On the §2.5 scenarios the worst fold-change error with a sloped background drops from 48 % (rolling minimum) to 3.4 % (rolling ball) and 1.1 % (ALS); clean, noisy, smiling and 8-bit blots stay under 1 %. Lane-edge and linear backgrounds wait (they need the 2-D strip, not only the profile). Also: a 12- or 14-bit camera saved as 16 bits is read against its own ceiling (`signal.detector_max`), so its bands are no longer read the wrong way round. `tests/functional/test_accuracy.py` runs the §2.5 scenarios through the session; the close doublet is an expected failure until 5.2.
  **Rest done (2026-12-03):** *Lane edges* reads the bare membrane just left and right of each lane on every row (never into a neighbour; a rolling ball where lanes touch), via the new `beside` argument every background receives (`quantify.beside_lane`). *Straight line* joins the lowest points near each end of the lane. Both keep fold changes within 5% on clean and sloped blots; lane edges gives a band's true area within 5% under a 40% slope (`tests/unit/analysis/test_backgrounds.py`, `test_accuracy.py`).
- [x] 5.2 Integration windows split at the valley between neighbours (§2.5.6). A `peak_fit` integrator (Gaussian/EMG mixture via `scipy.optimize`) for doublets.
  **Done (2026-12-03):** `analysis/peak_fit.py`. Band finding fits one and two Gaussians to every band and splits it into a close pair only when two fit far better (Schwarz's BIC gain ≥ 10), both are a band's width, the smaller is ≥ 10% of the larger and they are ≥ 1.5 σ apart; the windows meet where the two peaks are equally high (*Split close pairs*, on by default; it changes nothing on the user's chemi image). The *Fit peaks* integrator fits one Gaussian per band, touching bands together, and reports each peak's area; integrators now measure a lane at once (`integrate_lane`). A QC note offers *Fit peaks* when band windows touch. The 44/42 kDa doublet at 0.3: two bands, ratio within 1% fitted (window sum within 25%). Deviation: Gaussian only, no EMG (no tailing seen on real or synthetic bands yet).
- [x] 5.3 Normalisation per target: control-lane fold change uses the same target in the control lane (§2.5.5); loading factors per lane.
  **Done (2026-12-03):** the new engine already did both (`results._fold_change` maps each target to the control lane's value for it; normalisers return a factor per lane; `test_each_target_is_one_in_the_control_lane`). Added: a result whose fold change can't be computed because the control lane has no measurable band for that target says so in its flags (`tests/unit/analysis/test_results.py`). The legacy engine's xfail goes with the legacy code at 3.10. Seen on the way, and fixed: a wholly empty lane wasn't found even when the plan gave the lane count, so later lanes took its index; the lane finder now tops the count up at the lane pitch (gaps first, then outwards on the roomier side; `lane_finding._completed`).
- [x] 5.4 A periodicity lane finder (autocorrelation of the column profile) that finds faint lanes. The measured lane width is smaller than the pitch, so edges are excluded (§2.5.7). **Done (2026-10-24):** `lane_finding.py`, the new default *Lane profile* method. Column profile above each row's background → a stiff asymmetric-least-squares baseline takes off uneven lighting (`baselines.py`, ready for 5.1) → morphological top-hat → pitch from the detrended autocorrelation (halved or thirded when every gap holds a faint lane) → strong hills, comb-filled, hills with a shallow valley between them merged → edges where the hill falls to 25% (a parameter), never past the valley. Turned images: the corners a turn adds are NaN and ignored (`Measured.inside`). Synthetic: every lane within 4 px, width 0.8–1.5× the true lane, auto and counted, with faint lanes, narrow lanes, a slope, a smear and a lighting ramp. **The user's chemi image now gives the two experimental lanes and the ladder** (`test_real_images.py`).
  - The tilt detector was also wrong, which was half of the chemi failure: it read a known 2° tilt as −7.75° and −3.5° as −13.75°, because its score changed as the image's corners rotated in and out. `tilt.py` scores only a central disc with outlier edges capped: within 0.2° on every synthetic tilt, and 6.55° on the chemi image (level by eye). Images lined up by landmarks are no longer auto-turned; their placement absorbs the turn.
  - Not yet: lanes on a phone photo of a whole membrane (needs 4.2's perspective correction first). The legacy engine's lane-width and real-image xfails stay until the legacy code goes at 3.10; `test_lane_finding.py` holds the new engine's passing versions.
- [ ] 5.5 Curved lanes: per-lane centreline from band positions, with band boxes that follow it.
- [x] 5.6 Excluded regions are filled from the surrounding background before integration. **Done with 4.3b:** `model.image.without_exclusions` fills each row across the rectangle from its two sides.
- [x] 5.7 Citations registered and checked; the methods text and BibTeX are written with every export.
  **Done (2026-12-03):** Schwarz 1978 (close-pair splitting), Taylor et al. 2013 (loading control, total protein) and Pillai-Kastoori et al. 2020 (total protein) added, each checked against Crossref. Any file export now writes `_methods.txt` and `_references.bib` with it. `tests/unit/test_citations.py`: every key a method cites is registered, the methods step cites only its method's papers, and every paper has a DOI or is marked a report.

### Phase 6: calibration and dynamic range
- [ ] 6.1 Molecular weight:
  - Ladder presets in `ladders.json`, with values and marker colours taken from vendor documents and the source recorded. First preset: Bio-Rad Precision Plus Protein Kaleidoscope (10–250 kDa), the ladder on the user's blot.
  - Automatic matching of ladder bands, a choice of fit model, and a residual plot.
  - Every band gets a MW, shown in kDa or bp.
- [ ] 6.2 Standard curve from `standard` lanes with amounts (linear and 4-parameter logistic). It gives the linear range and LOD/LOQ, and flags bands outside the range.
- [ ] 6.3 `volume_2d` integrator: box or contour with local background, for smeared or tilted bands.

### Phase 7: Experiment mode and statistics ("the more the better")
- [ ] 7.1 Experiment shelf; *Add membrane* copies the plan and targets from a template. A replicate number per membrane.
- [ ] 7.2 Cross-blot scaling through a bridge sample on every blot, or per-blot control.
- [ ] 7.3 SDK `contrib.stats` + `contrib.experiment` (generic). CytoMetrics replaces `condition_summary`/`condition_points` with it in the same change, and its Conditions view gains the tests; Flow's Comparisons tab is noted as a candidate in Flow's plan:
  - **Descriptives:** n, mean, SD, SEM, 95% CI, CV%, median, IQR; geometric mean and its CI for ratios.
  - **Assumption checks:** Shapiro–Wilk (normality), Levene and Brown–Forsythe (equal variance), Q–Q data. Each comes with a plain-language verdict.
  - **Two groups:** Student and Welch t-tests, paired t-test, Mann–Whitney U, Wilcoxon signed-rank, one-sample t-test against 1 (fold change).
  - **Three or more groups:** one-way ANOVA, Welch's ANOVA, Kruskal–Wallis, repeated-measures ANOVA, Friedman.
  - **Post-hoc and multiplicity:**
    - Tukey HSD, Dunnett (vs control), Games–Howell, Dunn.
    - Pairwise tests with Bonferroni, Holm, Šidák or Benjamini–Hochberg (FDR) correction.
  - **Factorial designs:** two- and n-way ANOVA with interactions (type II/III sums of squares).
  - **Mixed models:** a linear mixed model with blot (membrane) as a random effect. This is the right model when replicates are spread across blots.
  - **Effect sizes:** Cohen's d, Hedges' g, Glass's Δ, η², partial η², ω², rank-biserial r. Every comparison reports a difference with a CI.
  - **Trend and response:** linear regression, linear trend across ordered groups, 4-parameter logistic fit (EC50/IC50 with CI).
  - **Correlation:** Pearson and Spearman, between targets or against a covariate.
  - **Outliers:** Grubbs and the IQR rule. Outliers are flagged and never removed automatically.
  - **Power and sample size:** for t-tests and ANOVA, to plan the next experiment.
- [ ] 7.4 Blot-specific statistics layer (`analysis/statistics.py`):
  - Fold changes are analysed as log2 ratios, and results are shown back on the fold scale.
  - Each replicate is normalised to the mean of its own controls, so control lanes keep their variance instead of being pinned to 1.
  - Technical replicates (the same sample in several lanes) are averaged before testing, to guard against pseudoreplication.
- [ ] 7.5 Stats view: pick the question; see the recommended test, the reason, and the assumption checks; switch to any other test.
  - Results tables give exact p, adjusted p, CI and effect size.
  - Plots use the SDK `ConditionPlot`: CytoMetrics' `ComparisonPlot` moved into the SDK and given significance brackets and a CI option, with CytoMetrics switched over in the same change.
  - A written results paragraph goes into the report.

### Phase 8: Figure mode and reporting
- [ ] 8.1 Figure composer: target strips cropped from the chosen image, the treatment matrix from the plan, MW labels, lane order and selection. Export to PNG/TIFF/SVG/PDF at a chosen DPI.
- [ ] 8.2 Uncropped supplement generated with every figure, with crop boxes and ladder labels drawn on.
- [ ] 8.3 Report bundle: tables, figure, supplement, statistics with the methods text, BibTeX, SHA-256 of every raw image, every parameter, and the open QC issues.

### Phase 9: assays
- [x] 9.1 `AssayPreset` framework (data only) and assay choice on the start page, remembered per project.
  **Done early (user request, 2026-10-24):** `analysis/assays.py` (`Assay`, `ImageSlot`, `Loading`, `Framing`): Western · Ponceau S, Western · stain-free, Western · housekeeping protein, Protein gel, with 9.2–9.5 shown as coming. An assay names its images (one start-page slot each), picks the normaliser, skips steps it doesn't need (single-image assays have no *Line up*), and has its own sentence and tip per step. `Membrane.assay` is saved; older workflows get one from their images (`assay_of`). Start page: a picker, then the assay's images page. Workbench: an assay chip in the step bar switches it; the image list shows missing images with their own Add button and a *Line up →* button. The sample opens as a Ponceau western with a phone-style Ponceau photo (`write_sample_ponceau_photo`, turned 4°, 0.8×) to practise lining up; lined up, it gives each lane's true loading to 1 %. Landmark fits now say why they may be wrong (`placement.doubts`: points close together, a large turn, only two pairs).
  **Guided line-up (2026-10-24, after the user found matching points confusing on their own images):** a photo is lined up in three numbered steps: (1) turn it (quarter turns, mirror; it is straightened at each turn) until its lanes run like the blot's; (2) drag a box on it around the same lanes the blot's dashed box marks (`placement.outlined`, method *outline*); (3) check the coloured overlay (opacity slider, snap again, nudge). The box snaps onto the lanes by itself (`snap_to_lanes`: sideways from the column profiles, up and down from the lane that matches best, the prestained ladder; profiles squashed so the ladder doesn't outweigh the lanes). Pointing at either image marks the same spot on the other. Matching points stay one click away for experts. A Ponceau photo is read in its green channel (`ImageSlot.channel`): Ponceau absorbs green, and the auto pick chose red on the user's photo, where the stain doesn't show. On the user's images, the photo is a quarter turn from the blot and outlining gives the two sample lanes 10.6 and 10.3 (even loading). Step 1 then became *Prepare the photo* at the user's request, with the blot's own tools (`guide/photo_prep.py`, `MembraneImages.straighten/auto_straighten/crop/set_display/set_channel`): quarter turns and mirror, a fine angle (slider, box, Auto; an outline is fitted again from the same box), a crop that frames the membrane and zooms the view (never changes the placement), contrast, and the colour channel. Done steps fold to their title with *Change*.
- [ ] 9.2 Total-protein stain and fluorescent multiplex presets. (Total-protein presets done with 9.1; multiplex waits for 4.6.)
- [ ] 9.3 DNA/RNA gels: bp/nt ladders, mass-ladder quantification, 28S:18S ratio.
- [ ] 9.4 Dot/slot blots: `GridGeometry`, with a grid plan editor in place of the lane header.
- [ ] 9.5 EMSA (bound ÷ (bound + free)) and zymography (negative bands).

### Phase 10: learning and release
- [ ] 10.1 Bundled sample blots and Academy courses (SDK academy): *Your first blot*, *Exposures and saturation*, *Normalising to total protein*, *Placing a membrane piece on its Ponceau*, *Replicates and statistics*.
- [ ] 10.2 Rewrite the user guide and developer docs (architecture, stages, adding a stage method); mkdocs.
- [ ] 10.3 Version 2.0.0 and leave beta.

## 8. Citations to add (verify each against Crossref before adding)

| Method | Candidate reference |
|---|---|
| Rolling-ball background | Sternberg, "Biomedical image processing", *Computer* 1983 |
| Otsu threshold (current lane finder) | Otsu, *IEEE Trans. Syst. Man Cybern.* 1979 |
| Asymmetric least squares baseline | Eilers & Boelens 2005 (technical report; no DOI, cite as such) |
| Phase-correlation registration | Guizar-Sicairos et al., *Opt. Lett.* 2008 (the scikit-image implementation) |
| Colour deconvolution | Ruifrok & Johnston, *Anal. Quant. Cytol. Histol.* 2001 |
| Quantitative western blot practice | Taylor et al., *Mol. Biotechnol.* 2013; Pillai-Kastoori et al., *Anal. Biochem.* 2020 (total-protein normalisation) |
| Statistics | Seabold & Perktold 2010 (statsmodels, SciPy proceedings); Dunnett, *JASA* 1955; Tukey 1949; Benjamini & Hochberg, *JRSS B* 1995; Holm, *Scand. J. Stat.* 1979; Games & Howell 1976; Dunn, *Technometrics* 1964 |
| scikit-image / SciPy | van der Walt et al., *PeerJ* 2014; Virtanen et al., *Nat. Methods* 2020 |

## 9. Dependency license ledger

| Dependency | Use | License | Status |
|---|---|---|---|
| scikit-image | rolling ball, registration, transforms, filters | BSD-3 | in use |
| SciPy | peaks, curve fitting, most tests | BSD-3 | in use |
| tifffile | TIFF, MD `.gel` | BSD-3 | via SDK |
| pandas, NumPy, matplotlib | tables, charts | BSD-3 / BSD-3 / PSF-based | in use |
| statsmodels | factorial ANOVA, mixed models, multiplicity, power | BSD-3 | accepted (user, 2026-10-23); verify at adoption |
| scikit-posthocs | Dunn, Games–Howell | MIT | candidate; verify at adoption, else implement |
| openpyxl | XLSX export | MIT | in use (3.8) |
| tifffile | writing the sample blot | BSD-3 | in use (3.1); also via SDK |
| pingouin | — | GPL-3 | rejected |

## 9b. Public test images (2026-12-03)

Real imager exports with open licences, listed and credited in `tests/data/public/manifest.json` and fetched by `scripts/fetch_public_images.py` (not kept in the repo): two Amersham Typhoon `.gel` scans, two Syngene G:box LZW TIFFs, LI-COR Odyssey CLx 700/800 float TIFFs, an RGB overlay, and a raw 16-bit strip of touching lanes with its white-light marker image. Trying them found: LZW TIFFs didn't open (SDK reader fixed, Pillow fallback), float exports read as saturated, 8-bit RGB TIFFs split into three channels, a membrane off the middle of its photo was missed, band direction was decided with the tray in the picture, and many narrow lanes beside a bright blob came back as three. All fixed; `test_public_images.py` keeps them fixed. Still missing: a phospho-ERK doublet, a colour photo of a prestained ladder with a known ladder, a gel with curved lanes.

## 10. Open questions for the user

1. Where the chemi piece sits on the Ponceau membrane (which Ponceau lanes, and whether it was imaged mirrored). It becomes the end-to-end test case for placement. Which experimental lane is LPS doesn't matter to the software: the user types it into the loading plan, and the tests don't assert biology.
2. Which prestained ladder was used (the photo shows blue, pink and yellow-green markers)?
3. Can the real images ever be published (as test data or a sample blot), or should they stay local for good?

## 11. Decision log

- 2026-10-22: UI first, wrapping today's algorithms, then correctness fixes (user's call). The accuracy bugs are recorded as strict xfails in Phase 0 so they can't be forgotten.
- 2026-10-22: one workbench with progressive disclosure, no beginner/expert modes (KISS).
- 2026-10-22: Ponceau and every other extra image become **image roles** on one membrane, which removes the parallel Ponceau pipeline.
- 2026-10-22: SDK additions limited to what CytoMetrics also needs. The ≥2-plugins rule confirmed by the user. (Revised 2026-10-23, below.)
- 2026-10-22: the new UI ships behind a preview preference until the parity gate (3.10), then the old wizard is deleted in the same phase.
- 2026-10-23: rename everything to Gel & Blot: id `gel_blot`, package, repo, project (user: no one else uses it). Done first, in Phase 0, so later work isn't renamed twice.
- 2026-10-23: no v1 workflow migration (none exist).
- 2026-10-23: statistics as broad as possible, so statsmodels is accepted. GPL statistics packages stay out.
- 2026-10-23: the user's real images (one chemi PNG, one Ponceau phone photo) show membrane pieces, phone photos, coloured ladders and dust are normal inputs. Added photo straightening, landmark placement, colour signal conversion and artifact exclusion.
- 2026-10-23: real images stay out of the public repo (`tests/data/private/`, gitignored) until the user approves publishing them.
- 2026-10-23: §2.5.6 restated after measuring: the ±FWHM windows don't double-count at realistic separations; the real failure is close doublets merging into one band.
- 2026-10-23: pip-audit flagged pillow, urllib3 and certifi in the locked dependencies of this repo and the Hub; both locks moved to fixed versions. pytest 8.4.2 has an advisory fixed only in 9.x; it is dev-only and pinned `<9.0`, so the pin is left for a separate change.
- 2026-10-23: every planned SDK item checked against the other plugins' code, at the user's request. `ImageView.view_changed` dropped (no second user; kept in `BlotCanvas`). Added two things CytoMetrics already has and Gel & Blot would otherwise copy: `illumination()` (Phase 4) and the condition plot (Phase 7). Each moves into the SDK in the same change where CytoMetrics switches to it. The rule now reads "used by ≥2 plugins, or another plugin clearly can and should".
- 2026-10-23 (Phase 2): the legacy tilt detector returns the edge of its search (±15°) when nothing is tilted; automatic straightening now ignores a result at the edge. It reads 7.25° on the user's chemi image, whose bands do slope; whether that is the right amount is for the Images stage (3.4) and Phase 5 to settle.
- 2026-10-23 (Phase 2): manual bands follow their lane by position when lanes are split, merged or removed.
- 2026-10-23 (Phase 3): adding a band is a double-click, not a click, so a click can always select a lane or band safely.
- 2026-10-23 (Phase 3): ladder marks are measured but never grouped into unnamed target rows; the target column lists sample rows only.
- 2026-10-23 (Phase 3): auto-straightening ignores tilts under 1° (a smiling gel reads as one).
- 2026-10-24 (5.4): the lane finder runs before the parity gate, because the gate needs the user's chemi image measured end to end. The tilt detector was rewritten in the same change (it caused half the failure).
- 2026-10-24 (Phase 4): same-framed images are lined up sideways only (lanes) plus a nudge; phase correlation between a blot and its stain followed the bands, not the membrane.
- 2026-10-24 (Phase 4): a stain's background is estimated per row: Ponceau backgrounds drift down the membrane, and a constant baseline pulled every lane's factor toward 1.
- 2026-10-23: the chemi image's third lane is the ladder after all (the user corrected an earlier message). From the course protocol: target phospho-ERK1/2, J774A.1 ± LPS, ChemiDoc MP, Kaleidoscope ladder. The Kaleidoscope becomes the first ladder preset (6.1), with its values and colours checked against Bio-Rad's own document.
- 2026-10-24: assays (9.1) brought forward at the user's request, to make two-image Ponceau work followable. Lining up by hand still confused the user on their real images; a guided line-up comes next.
- 2026-10-24: Line up is outline-first (turn, box the same lanes, check), matching points for experts. Doubts allow any quarter turn: the user's Ponceau photo lies 90° from the blot.
- 2026-12-31: speed and CI, from the code-quality review. The panel froze for 10–40 s per action on a 1720×1600 scan, because the checklist built every step's checks after each change, and each build looked for specks again (about 2.4 s each). Now the quality inputs are made once per membrane, the slow ones only when a check reads them, and specks are found once per image and lanes. Opening and the speck search run in the SDK's task scheduler. The derivation caches are bounded (LRU); before, 20 exclusions and 5 straighten angles held about 720 MB. CI (`ci.yml`) now runs lint, types, audit and the whole suite, UI included, on every pull request, on macOS and Windows, with the public images fetched. Both workflows pin the SDK to a tag (`KARCYTICS_SDK_REF`), and the release's UI tests block it.

# Plan: turn Western Blot into the Gel & Blot workbench

**Status:** written 2026-10-22. Nothing started. Resume from the first unchecked checkpoint in [Phases and checkpoints](#7-phases-and-checkpoints).

**Commits:** everything goes directly on `main` in `Karcytics-western-blot` and `Karcytics-SDK`. No branches. At least one commit per checkpoint group, conventional-commit messages. Other sessions may have uncommitted edits in these repos, so stage by path.

**Pace:** one phase at a time. After each phase: commit, report what can be tried live, and wait for review before starting the next one. The plugin must stay runnable at every commit.

**Living document.** Change it as we learn; record why in the [decision log](#11-decision-log).

UI concept (interactive mockup): https://claude.ai/artifact/711BaN78TEwiGfkZhRGbYz

---

## 1. Why

Today the module quantifies one image of one blot for one target: load → lanes → bands → fold change, with Ponceau as an optional second pass through the same wizard. About 6,900 lines of source, 1,111 of them in `analysis/western_blot.py` and 912 in `ui/results_widget.py`.

The goal is a tool that covers how blots are actually run and published:

- several images of one membrane (exposures, fluorescent channels, reprobes, total-protein stains)
- named targets with molecular weights
- replicate blots with statistics
- publication figures with their uncropped source
- other gel and blot types (total-protein stains, DNA/RNA gels, dot/slot blots, EMSA, zymography)

The overhaul is UI-first, as agreed: the new workbench is built on a clean domain model wrapping today's algorithms, then the algorithms are corrected and extended underneath it.

```
Images ─► Lanes ─► Bands ─► Normalize ─► Compare
(roles,    (geometry,  (targets,   (loading control,  (replicates,
 exposures, ladder,     background, total protein,     stats,
 alignment) curvature)  fitting)    bridge sample)     figure)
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
- **DIP:** the panel drives step internals (`step._sync_mode`, `_wb_results_step._compute_results`), and steps emit on `self._panel`.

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

These are fixed in Phase 5. Phase 0 documents them as `xfail` accuracy tests.

1. **Display contrast changes measured values.** `preprocess` applies α·x+β with clipping to the image that lanes and bands are measured on.
2. **Raw counts lost.** `load_and_convert` rescales to [0,1] and runs `rgb2gray`, so saturation can't be detected and two-colour fluorescent images are destroyed.
3. **The "rolling ball" is an erosion, not an opening.** A min-filter plus box blur sits below the true background, so every area is inflated.
4. **Ponceau "Total lane" sums detected bands**, not the whole lane.
5. **"Set control to 1.0" divides by the first row of the lowest lane**, whichever band that is.
6. **Integration windows are ±FWHM**, so neighbouring bands overlap and share signal. Doublets aren't separated.
7. **Lanes are straight full-height rectangles** with boundaries at the midpoints between centres, so lane edges and smiling gels are measured as-is.

### 2.6 Test gap
- 11 test files.
- No synthetic ground-truth blots, so no test checks that a number is *right*.
- Three tests only check that something exists (KS371).
- No functional or integration tiers.

## 3. Ground rules

1. **SDK first, SDK to the max.** Before writing a widget, dialog, task runner, form, logger, undo stack, citation or image reader, use the SDK's (see [§5](#5-sdk-usage-map)). The doctor is the referee: new and rewritten files must have **zero** doctor warnings, and the baseline only ever goes down.
2. **What goes into the SDK.** Code moves into the SDK only when ≥2 plugins use it, now or as soon as it lands. Three items qualify, because CytoMetrics already has local versions of each: the stage rail, the parameter form, and the experiment/condition statistics. Everything else stays local. Changes land in the SDK with a version bump before the Western Blot commit that needs them.
3. **SOLID in practice.**
   - `analysis/` never imports Qt.
   - Every algorithm family is a `Protocol` plus a registry, so adding one means adding a file, not editing a switch.
   - The UI talks to one session object through its public methods only. No private reads across objects.
   - Views receive what they draw, never the panel.
4. **DRY in practice.**
   - One geometry model is read by every view.
   - One band table is the source of exports, results, figures and stats.
   - An image's role replaces every parallel "Ponceau vs WB" code path.
5. **KISS in practice.**
   - One raw image per file, never modified. Orientation and crop are transforms and an ROI; display contrast is a view setting.
   - No back-compat aliases and no `getattr` on own fields.
   - Delete code as soon as its replacement reaches parity.
6. **Accuracy is tested against ground truth.** Synthetic blots with known amounts, not snapshots of today's output (which would freeze today's bugs).
7. **Cite published methods in the app and in every export**, through the SDK citation registry. Entries are checked against Crossref when added, never written from memory.
8. **Licenses: 100% sure or not at all.** Only dependencies with an explicit license compatible with PolyForm Noncommercial (BSD, MIT, Apache). `check-licenses` gates every commit.
9. **Pre-commit gates commits.** While iterating, run only the tests for the area being changed.

## 4. UX principles: obvious for a first-timer, complete for an expert

The workbench has to be usable by someone who has never opened Karcytics, without a separate "beginner mode" (two modes would double every screen; KISS).

| Principle | How it shows up |
|---|---|
| **Start with something on screen** | The start page offers *Drop a blot image*, *Open a sample blot*, and recent workflows. The sample blot is bundled, so a first-timer can explore before risking their own data. |
| **Do the obvious thing automatically** | Opening an image runs orientation, lane finding and band finding with defaults. The user starts by correcting, not by configuring. |
| **One instruction, one main button per stage** | The stage panel always opens with a plain sentence ("Check that each lane sits between two dashed lines") and one primary action ("Find lanes again"). |
| **Progressive disclosure** | Each stage shows 2–4 basic settings. Everything else sits under *Advanced*, generated from the algorithm's declared parameters, each with a help tooltip and units. |
| **Problems come with a fix** | Stage lights go amber or red with a plain sentence and a *Fix* button where one exists ("Lane 3 is saturated in Chemi 30 s. Use Chemi 10 s for p-ERK"). |
| **Spatial, not numbered** | Lane information sits above its lane and results below it, so nobody has to map "Lane 5" between panels. |
| **Nothing is final** | Any stage can be reopened at any time and later stages update live. Every edit is undoable (Ctrl+Z / Ctrl+Shift+Z). |
| **Consistent gestures** | The same mouse actions everywhere (table below). Press **?** to see them over the canvas. Hovering anything shows its action in the status line. |
| **Words, not jargon** | "Background" before "rolling ball", "signal-to-noise" before "SNR". Terms of art are kept, with a tooltip on first use. Units are always shown. |
| **Colour is never the only signal** | Saturated values are hatched and prefixed with ≥. Status lights also carry an icon and text. Colours come from the theme. |
| **Flexible where experts need it** | Every automatic result can be overridden by hand. All parameters are exposed under *Advanced*, and *Save as my defaults* is remembered per user via `PluginConfig`. Factor rows in the loading plan are user-defined. Every number is exportable. |
| **Learn by doing** | Academy courses (Phase 10) run on the bundled sample blots. |

### Interaction model (the same on every stage)

| Gesture | Action |
|---|---|
| Click | Select a lane, band or target. The selection is shared by the header, canvas, trace and results. |
| Drag a dashed line | Move a lane edge. |
| Right-click | Context menu for what's under the cursor (split or merge lanes, add a gap, delete a band, name a target). |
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
| **New in SDK (Phase 1)** | `ImageView.view_changed` signal (visible scene rect after zoom or pan) | Lets aligned views follow the canvas without subclass hacks |
| **New in SDK (Phase 7)** | `contrib.experiment`: condition/replicate grouping, summaries (mean, SD, SEM, n), standard tests | CytoMetrics' `batch.condition_summary` and experiment grouping |

## 6. Target architecture

```
karcytics_plugins/western_blot
  analysis/                       no Qt; strict typing; fully unit-tested
    model/
      image.py        BlotImage: raw array (native dtype, never modified), role, exposure_s, channel,
                      detector max → saturation mask; Orientation (rotate/flip/invert) as a transform
      geometry.py     Geometry protocol; LaneGeometry (edges, per-lane centreline for curvature, ROI);
                      GridGeometry (dot/slot blots, Phase 9)
      plan.py         LoadingPlan: LaneSpec(name, kind: sample|ladder|standard|bridge|blank,
                      factors: dict[str, str], amount)
      target.py       Target(name, expected_mw, window, role: target|loading|total_protein)
      membrane.py     Membrane: images, geometry, targets, registration per image
      experiment.py   Experiment: membranes, shared plan template, replicate assignment
    stages/           one Protocol + registry per family; each implementation declares
                      id, label, params (SDK Param), citations, describe() → MethodStep
      lanes/          projection (today's), periodicity, manual
      background/     rolling_ball (true opening), lane_edge, linear, als
      bands/          peaks (today's), peak_fit (Gaussian/EMG mixture)
      integrate/      window, valley_split, volume_2d
      calibrate/      log_linear, cubic, point_to_point; ladders.json presets
      register/       phase_correlation, manual
      normalize/      loading_target, total_protein, none
    qc.py             Check protocol → Issue(stage, severity, message, lane, target, fix)
    quantify.py       Membrane → BandTable (tidy pandas: one row per lane × target × component)
    results.py        BandTable → ResultTable (normalised, fold change, flags)
    session.py        BlotSession: the single owner; command methods; stage dependency graph
                      (editing lanes marks bands, normalise and compare stale)
    state.py          WesternBlotState v2 (PluginState) + migrate() from v1 workflows
    assays.py         AssayPreset (data only): axes, units, stages, default stage choices, checks
    export/           tables (csv/xlsx), figure, supplement, report (methods + BibTeX + hashes)
    citations.py      this plugin's Citation entries
  ui/
    panel.py          PluginBase: builds views, connects them to the session; nothing else
    start_page.py     drop/open image, sample blots, recent workflows, assay choice
    bench/
      lane_axis.py    shared x/y mapping that the aligned views follow (from ImageView.view_changed)
      blot_canvas.py  ImageView + layers: lanes, bands, saturation, selection, registration overlay
      plan_header.py  loading-plan rows aligned to lanes; inline edit; paste from spreadsheet
      mw_ruler.py     px → kDa/bp once calibrated
      target_column.py, lane_trace.py, results_strip.py, readout.py
    membrane_rail.py  images, roles, exposure/channel, saturation %
    stage_panel.py    instruction, primary action, ParamsForm, CitationLabel, issues with Fix
    experiment_view.py, figure_view.py, shelf.py
    dialogs/          only what the SDK dialogs can't cover
```

Dependency direction: `ui → analysis.session → analysis.{stages, model, qc, quantify}`. Nothing in `analysis` knows about `ui`. Views get the session (or a narrower read interface) by constructor injection.

## 7. Phases and checkpoints

Every checkpoint ends with:
- the tests for what it touched passing
- zero doctor warnings in new or rewritten files
- the plugin runnable
- a line in the report saying what can be tried live

### Phase 0: safety net and tooling
- [ ] 0.1 This plan.
- [ ] 0.2 Doctor in pre-commit (`karcytics-sdk doctor --baseline`), a committed `.karcytics-baseline.json` (306 warnings today), and the Claude Code hook (KS133, KS134).
- [ ] 0.3 Test tiers and markers to match CytoMetrics and Flow: `tests/{unit,functional,integration,ui,fixtures,data}`, plus `functional`/`slow`/`ui` markers. Release CI gates on everything except `ui`.
- [ ] 0.4 `tests/fixtures/synthetic_blot.py`: builds a blot from lanes × targets × known amounts. It has knobs for exposure gain, bit depth (8/12/16), detector saturation, smile, lane tilt, background gradient, speckle and noise, and returns the ground truth with the image.
- [ ] 0.5 Accuracy tests for the current engine on synthetic blots. Each bug in §2.5 is an `xfail(strict=True)` that Phase 5 must flip.
- [ ] 0.6 Integration test that starts the real `ui_daemon` through `karcytics_sdk.testing.ui_daemon`; contract test via `testing.contract`. Replace the three existence-only tests (KS371).

### Phase 1: SDK foundations (SDK repo first, then a version bump)
- [ ] 1.1 `StageRail`: horizontal, clickable stages, each with a status (todo, busy, ok, warning, error), an icon plus colour, and a tooltip listing its issues. Themed, keyboard-reachable. Tests in the SDK. CytoMetrics replaces its `StepBar` on its own schedule (noted in its plan).
- [ ] 1.2 `Param` + `ParamsForm`:
  - Parameter types: number (unit, range, step), integer, choice, bool, each with help text and a basic/advanced flag.
  - The form generates Basic and *Advanced* sections, offers reset to default, and saves "my defaults" through `PluginConfig`.
  - Ported from CytoMetrics' `Param` and `params_form.py`; CytoMetrics adopts it on its own schedule.
- [ ] 1.3 `ImageView.view_changed` signal carrying the visible scene rect on zoom, pan, fit or resize.
- [ ] 1.4 SDK version bump and release (waits on the user, as CytoMetrics' 1.7 did). Western Blot raises `karcytics-sdk>=` to match.

### Phase 2: domain model and session (no Qt)
- [ ] 2.1 `BlotImage` read through SDK `read_image`:
  - The native dtype is kept and the raw array is never modified. Detector max comes from the dtype or metadata, giving a saturation mask.
  - Orientation (rotate, flip, invert) is stored as a transform. Rotation resamples once, into a cached measured image.
  - Contrast is a display setting only (fixes §2.5.1–2 as a side effect of the model).
- [ ] 2.2 `Geometry` protocol and `LaneGeometry`: edges, per-lane centrelines (straight for now), crop as an ROI.
- [ ] 2.3 `LoadingPlan`: lane kinds, user-defined factor rows, amounts. Parsing of text pasted from a spreadsheet (tab-separated) and CSV import.
- [ ] 2.4 `Target` and `Membrane`.
- [ ] 2.5 Stage protocols and registries. The first implementation in each family **wraps today's algorithm unchanged**, so the UI phase isn't blocked on fixes. Each declares its `Param`s, citations and `describe()`.
- [ ] 2.6 `quantify.py` → `BandTable`; `results.py` → `ResultTable`. Exports and the results strip read only these.
- [ ] 2.7 `qc.py` with the first checks: saturation, low signal-to-noise, no ladder, no control lane, sample lanes without a name. Each issue names its stage, and has a fix where one exists.
- [ ] 2.8 `BlotSession`:
  - Command methods (set orientation, set lanes, split/merge/gap, add/remove/adjust band, name target, set plan, choose stage method or params).
  - A stage dependency graph that marks downstream stages stale.
  - Snapshots for the SDK `UndoHistory`.
- [ ] 2.9 `WesternBlotState` v2 and `migrate()` for v1 workflows. A v1 Ponceau session becomes an image with the total-protein role. Tests load real v1 workflow JSON.

### Phase 3: the new workbench (behind a preview switch until parity)
- [ ] 3.1 Thin `panel.py` and the start page (drop/open, *Open a sample blot*, recent workflows). A *Use the new workbench (preview)* preference via `populate_preferences`; the old wizard stays the default. **Try live:** open an image in the new shell.
- [ ] 3.2 The bench layout:
  - `BlotCanvas` on `ImageView` with layers for lanes, bands, saturation and selection.
  - `LaneAxis` keeps the header, ruler, trace and strip aligned through zoom and pan.
  - The ruler shows px until a ladder is calibrated.
- [ ] 3.3 Stage rail (SDK) and stage panel: instruction, primary action, `ParamsForm`, "Powered by" `CitationLabel`, issues with *Fix*.
- [ ] 3.4 Images stage (single image for now): auto orientation, rotate/flip/invert, crop ROI, display contrast. Applying it re-runs lanes and bands with defaults.
- [ ] 3.5 Lanes stage: auto-find; drag edges; split, merge and gap from the context menu; ← → selection.
- [ ] 3.6 Loading-plan header:
  - Inline editing and spreadsheet paste.
  - Factor rows can be added or removed; a factor builder fills ± patterns.
  - A lane-kind chip, and a CSV import/export of the plan.
- [ ] 3.7 Bands stage:
  - The target column: click a band row, then *Name this target* (with MW).
  - The lane trace shows the profile, background and integration windows.
  - Click to add a band, Shift+drag for a manual window, right-click to delete.
- [ ] 3.8 Normalize stage and results: loading-control target, control lane, results strip with hatched saturated bars, readout, table view (`BioTableWidget`), CSV/XLSX export.
- [ ] 3.9 Undo/redo everywhere, the **?** shortcut overlay, a status hint line, toasts, autosave via `setup_workflow_autosave`, save/load through the project manager.
- [ ] 3.10 **Parity gate.** Everything the old wizard does must work in the new bench:
  - invert, rotate, crop
  - lanes: auto, drag, split, merge, gap
  - bands: auto, add, delete, Shift+drag
  - Ponceau normalisation (as an image role, landing in 4.5; the gate waits for it)
  - fold change
  - CSV/XLSX/PNG export
  - loading v1 workflows

  Then the new bench becomes the default and the old code is deleted:
  - `ui/steps/`, `setup_screen.py`, `results_widget.py`, `lane_profile_dialog.py`, `canvas_items.py` (as replaced)
  - `PonceauAnalyzer`, `ApplyScientificBandsAction`, `WesternBlotAnalyzer`

  Finally, lower the doctor baseline.

### Phase 4: several images per membrane
- [ ] 4.1 Membrane rail: add images, assign roles, read exposure and channel from metadata (editable), thumbnails, saturated %.
- [ ] 4.2 Registration to a reference image (`skimage.registration.phase_cross_correlation`; translation, then small rotation), a manual nudge, and a blend/flicker toggle to check the alignment.
- [ ] 4.3 Multichannel files become one image per channel (LI-COR 700/800, Azure, iBright exports).
- [ ] 4.4 Exposure advisor: suggest the longest unsaturated exposure per target. A target can be measured on a different exposure from the loading control.
- [ ] 4.5 Total-protein normalisation from an image with the total-protein role, integrating the **whole lane** (fixes §2.5.4). Ponceau is now just this role.
- [ ] 4.6 Readers: MD/Typhoon `.gel` (square-root encoded) via `tifffile`, if verified. Others export TIFF, so no proprietary parsers.

### Phase 5: quantification correctness (flip the Phase 0 xfails)
- [ ] 5.1 Background methods: a true rolling ball (an opening; 1-D and 2-D via `skimage.restoration.rolling_ball`), lane-edge, linear, asymmetric least squares (§2.5.3).
- [ ] 5.2 Integration windows split at the valley between neighbours (§2.5.6). A `peak_fit` integrator (Gaussian/EMG mixture via `scipy.optimize`) for doublets.
- [ ] 5.3 Normalisation per target: control-lane fold change uses the same target in the control lane (§2.5.5); loading factors per lane.
- [ ] 5.4 A periodicity lane finder (autocorrelation of the column profile) that finds faint lanes. The measured lane width is smaller than the pitch, so edges are excluded (§2.5.7).
- [ ] 5.5 Curved lanes: per-lane centreline from band positions, with band boxes that follow it.
- [ ] 5.6 Citations registered and checked; the methods text and BibTeX are written with every export.

### Phase 6: calibration and dynamic range
- [ ] 6.1 Molecular weight:
  - Ladder presets in `ladders.json`, with values taken from vendor documents and the source recorded.
  - Automatic matching of ladder bands, a choice of fit model, and a residual plot.
  - Every band gets a MW, shown in kDa or bp.
- [ ] 6.2 Standard curve from `standard` lanes with amounts. It gives the linear range and LOD/LOQ, and flags bands outside the range.
- [ ] 6.3 `volume_2d` integrator: box or contour with local background, for smeared or tilted bands.

### Phase 7: Experiment mode
- [ ] 7.1 Experiment shelf; *Add membrane* copies the plan and targets from a template. A replicate number per membrane.
- [ ] 7.2 Cross-blot scaling through a bridge sample on every blot, or per-blot control.
- [ ] 7.3 SDK `contrib.experiment`:
  - Condition/replicate grouping and summaries, promoted from CytoMetrics.
  - Tests from `scipy.stats`: Welch t-test, one-way ANOVA with Dunnett or Tukey.
  - The default test is chosen from the plan's factors, and the user can change it.
  - Two-way ANOVA only if `statsmodels` (BSD-3) is accepted; see the open questions.
- [ ] 7.4 Plots: replicate points plus mean ± SD/SEM on `LayeredMatplotlibCanvas`. Export of the tables and plots.

### Phase 8: Figure mode and reporting
- [ ] 8.1 Figure composer: target strips cropped from the chosen image, the treatment matrix from the plan, MW labels, lane order and selection. Export to PNG/TIFF/SVG/PDF at a chosen DPI.
- [ ] 8.2 Uncropped supplement generated with every figure, with crop boxes and ladder labels drawn on.
- [ ] 8.3 Report bundle: tables, figure, supplement, methods text, BibTeX, SHA-256 of every raw image, every parameter, and the open QC issues.

### Phase 9: assays
- [ ] 9.1 `AssayPreset` framework (data only) and assay choice on the start page, remembered per project.
- [ ] 9.2 Total-protein stain and fluorescent multiplex presets.
- [ ] 9.3 DNA/RNA gels: bp/nt ladders, mass-ladder quantification, 28S:18S ratio.
- [ ] 9.4 Dot/slot blots: `GridGeometry`, with a grid plan editor in place of the lane header.
- [ ] 9.5 EMSA (bound ÷ (bound + free)) and zymography (negative bands).
- [ ] 9.6 New display name (see the open questions) and updated tags. The plugin id stays `western_blot`.

### Phase 10: learning and release
- [ ] 10.1 Bundled sample blots and Academy courses (SDK academy): *Your first blot*, *Exposures and saturation*, *Normalising to total protein*, *Replicates and statistics*.
- [ ] 10.2 Rewrite the user guide and developer docs (architecture, stages, adding a stage method); mkdocs.
- [ ] 10.3 Version 2.0.0 and leave beta.

## 8. Citations to add (verify each against Crossref before adding)

| Method | Candidate reference |
|---|---|
| Rolling-ball background | Sternberg, "Biomedical image processing", *Computer* 1983 |
| Otsu threshold (current lane finder) | Otsu, *IEEE Trans. Syst. Man Cybern.* 1979 |
| Asymmetric least squares baseline | Eilers & Boelens 2005 (technical report; no DOI, cite as such) |
| Phase-correlation registration | Guizar-Sicairos et al., *Opt. Lett.* 2008 (the scikit-image implementation) |
| Quantitative western blot practice | Taylor et al., *Mol. Biotechnol.* 2013; Pillai-Kastoori et al., *Anal. Biochem.* 2020 (total-protein normalisation) |
| scikit-image / SciPy | van der Walt et al., *PeerJ* 2014; Virtanen et al., *Nat. Methods* 2020 |

## 9. Dependency license ledger

| Dependency | Use | License | Status |
|---|---|---|---|
| scikit-image | rolling ball, registration, filters | BSD-3 | in use |
| SciPy | peaks, curve fitting, stats | BSD-3 | in use |
| tifffile | TIFF, MD `.gel` | BSD-3 | via SDK |
| pandas, NumPy, matplotlib | tables, charts | BSD-3 / BSD-3 / PSF-based | in use |
| statsmodels | two-way ANOVA | BSD-3 | proposed; open question |

## 10. Open questions for the user

1. **Name.** Display name "Gel & Blot Analysis" (the id stays `western_blot`, so saved projects keep working)? Or something else?
2. **Two-way ANOVA.** Is adding `statsmodels` worth it, or are one-way tests enough to start?
3. **Real test images.** Can you provide a few of your own blots (chemi with several exposures, a fluorescent two-channel, a Ponceau) for `tests/data` and the sample blots? Synthetic blots cover accuracy, and real ones cover the readers and the UX.
4. **v1 workflows.** Should old saved Western Blot workflows keep loading (plan: yes, through `migrate()`), or can they be dropped?

## 11. Decision log

- 2026-10-22: UI first, wrapping today's algorithms, then correctness fixes (user's call). The accuracy bugs are recorded as strict xfails in Phase 0 so they can't be forgotten.
- 2026-10-22: one workbench with progressive disclosure, no beginner/expert modes (KISS).
- 2026-10-22: Ponceau and every other extra image become **image roles** on one membrane, which removes the parallel Ponceau pipeline.
- 2026-10-22: SDK additions limited to what CytoMetrics already needs too: `StageRail`, `Param`/`ParamsForm`, `ImageView.view_changed`, `contrib.experiment`.
- 2026-10-22: the new UI ships behind a preview preference until the parity gate (3.10), then the old wizard is deleted in the same phase.

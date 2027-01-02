# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repo is

`gel_blot` (Gel & Blot Analysis, formerly `western_blot`) — a Karcytics plugin for gel and blot densitometry: Western blots and Ponceau S today, more gel/blot types as the overhaul lands. Each lane becomes a 1-D profile (the median across its centre). A background is subtracted (rolling ball by default; asymmetric least squares, lane edges and others), bands are found as peaks shared across lanes (close pairs split by a BIC test), summed or fitted, then normalised to a loading control or a total-protein stain. Runs as a **separate process** (`process_model = "isolated"`) — never import `karcytics.*` from the Hub, only `karcytics_sdk` (sibling `Karcytics-SDK` repo, editable local path via `[tool.uv.sources]`). Entry point: `karcytics_plugins.gel_blot:initialize`.

The UI is the guided workbench (`ui/workbench/`, `WorkbenchPanel`); the old wizard was removed in 1.3.0. Everything the user decides lives in a Qt-free `BlotSession`, saved as `GelBlotState`.

See `../Karcytics/ECOSYSTEM.md` for the full map of all 7 Karcytics repos and their relationships.

Read `docs/developer/01_ANALYSIS_AND_MATH.md` before touching the analysis engine and `docs/developer/00_UI_ARCHITECTURE.md` before touching the workbench. They map what each module does and why; the code is the source of truth. If a doc and the code disagree, fix the doc in the same change.

## Overhaul in progress

The module is being rebuilt as the Gel & Blot workbench. Read `docs/developer/plans/OVERHAUL_PLAN.md` first and resume at its first unchecked checkpoint. Real lab images live in `tests/data/private/` (gitignored: the repo is public); never commit them without the user's approval. Openly licensed real imager exports are fetched into `tests/data/public/` (also gitignored; only the manifest, which credits each file, is committed).

## Commands

```bash
uv sync --all-extras                      # once: pytest and the other dev tools live in the dev extra
uv run pre-commit install                 # once: without it, git commit skips the checks and the re-signing
uv run pytest tests/unit/ tests/functional/ -m "not slow" -q   # what pre-commit runs
uv run pytest tests/ -q                   # full suite incl. tests/ui
uv run pytest tests/unit/analysis/test_x.py -q
uv run ruff check src/ tests/ --fix
uv run ruff format src/ tests/
uv run mypy --explicit-package-bases src/
uv run python scripts/fetch_public_images.py   # real public test images (credited in tests/data/public/manifest.json)
```

Pre-commit runs ruff, mypy, the SDK doctor baseline, pip-audit, licence compliance, `tests/unit/` and `tests/functional/` (not the slow tests, `tests/ui` or `tests/integration`), plugin re-signing, and security-ledger verification. Don't pre-run the full suite before committing.

CI (`.github/workflows/ci.yml`) runs on every pull request and every push to main or develop: lint, types, audit, licences, the doctor baseline, then the whole suite (UI and the daemon included) on macOS and Windows, with the public images fetched. It checks out the SDK beside the plugin at `KARCYTICS_SDK_REF` (a tag). Bump that tag in both `ci.yml` and `release.yml` when raising the `karcytics-sdk` floor. `release.yml` signs and publishes only after a version bump on main.

## Structure

`src/karcytics_plugins/gel_blot/`:
- `analysis/` — no Qt. `model/` (the immutable `Membrane`: images, lanes, bands, plan), `stages/` (one registry per method family; the first registered is the default), `derive.py` (cached results), `session.py` and `commands.py` (every edit is one undo step), then `quantify.py`, `results.py`, `groups.py`, `qc.py` and `export.py`.
- `ui/workbench/` — `WorkbenchPanel` (the SDK's `PluginBase`), with the bench, the guide and the Results views.

Tests: `tests/unit/` (pure functions), `tests/functional/` (sessions and real images end to end), `tests/ui/` (Qt, needs a display or `QT_QPA_PLATFORM=offscreen`) and `tests/integration/` (the UI daemon).

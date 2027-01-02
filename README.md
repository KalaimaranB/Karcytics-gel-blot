# Gel & Blot Analysis

> Formerly *Western Blot Densitometry*. Since 1.3.0 the guided workbench is the only UI; the old wizard is gone. Ongoing work: [the overhaul plan](./docs/developer/plans/OVERHAUL_PLAN.md).

A Karcytics plugin for gel and blot densitometry: Western blots normalised to a Ponceau S or stain-free total-protein image or to a housekeeping protein, and Coomassie or silver-stained protein gels. More gel and blot types are planned.

## How it measures

A guided workbench takes you from the raw image to a table of fold changes in fourteen steps:

1. **Signal.** Pixels become signal that grows with the amount of stain, read against the detector's own range. Display contrast never changes a number.
2. **Prepare.** Straighten (automatic tilt), crop, exclude dust, and line up a stain or ladder photo with the blot.
3. **Lanes.** Found from the column profile's repeat, or set by hand.
4. **Background.** Each lane's profile (the median across its centre) has a baseline subtracted: rolling ball by default, or asymmetric least squares, the membrane beside the lane, a straight line, or none.
5. **Bands.** Peaks that stand clear of the noise, found on all lanes at once so every lane is measured over the same rows. Close pairs are split when two Gaussians fit clearly better than one.
6. **Amounts.** Each band's window is summed above the background, or a Gaussian is fitted to bands that touch.
7. **Results.** Each band is divided by its lane's loading control or total protein, then compared with a control lane. Group fold changes are averaged as geometric means. Saturated values are flagged as bounds.

The same image and settings always give the same numbers. Every automatic choice is saved with the workflow, and every export carries a Methods text with the settings used and the papers behind them.

## Documentation

| Document | What's in it |
| :--- | :--- |
| **[User guide](./docs/user/00_USER_GUIDE.md)** | The fourteen steps, and a mouse and keyboard reference. |
| **[Analysis and mathematics](./docs/developer/01_ANALYSIS_AND_MATH.md)** | Every method behind the numbers, its defaults and its references. |
| **[UI architecture](./docs/developer/00_UI_ARCHITECTURE.md)** | How the workbench, its session and its commands fit together. |

## Technical core

- **Engine:** Python, NumPy, SciPy, scikit-image, pandas. No Qt in `analysis/`.
- **UI:** PySide6, through the Karcytics SDK.
- **State:** everything the user decides lives in a Qt-free `BlotSession` (`analysis/session.py`), saved as `GelBlotState`. Every edit is one undo step.

## Development

```bash
uv sync --all-extras
uv run pre-commit install
uv run pytest tests/ -q
```

See [CLAUDE.md](./CLAUDE.md) for the commands, the checks pre-commit and CI run, and the layout of the code and tests.

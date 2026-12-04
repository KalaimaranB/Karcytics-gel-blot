# Gel & Blot Analysis

> Formerly *Western Blot Densitometry*. Since 1.3.0 the guided workbench is the only UI; the old wizard is gone. Ongoing work: [the overhaul plan](./docs/developer/plans/OVERHAUL_PLAN.md).

This module provides a high-precision pipeline for quantifying Western Blot and Ponceau S stains. It replicates the gold-standard ImageJ protocol while removing human bias through automated peak-finding and dynamic lane mapping.

## Overview
The Karcytics Western Blot plugin treats gel images as a series of 1D intensity signals. To achieve this, it uses a multi-stage mathematical engine that handles everything from background subtraction to fold-change normalization.

## 📚 Deep Dive: Support Documentation

| Document | Description |
| :--- | :--- |
| **[Analysis & Mathematics](./docs/developer/01_ANALYSIS_AND_MATH.md)** | Nitty-gritty details on Rolling Ball baselines, AUC integration, and SNR logic. |
| **[UI Architecture](./docs/developer/00_UI_ARCHITECTURE.md)** | How the workbench, its session and its commands fit together. |
| **[User Guide](./docs/user/00_USER_GUIDE.md)** | Step-by-step instructions and a quick-reference for the new split/merge interactions. |

---

## Technical Core
- **Engine**: Python / NumPy / SciPy / Scikit-Image
- **UI**: PySide6 / Matplotlib
- **Methodology**: 1D Vertical Projection + Rolling Ball Morphological Top-Hat

## Development
This module is built using the Karcytics Plugin Architecture. Its panel is the guided workbench (`ui/workbench/`); everything the user decides lives in a Qt-free `BlotSession` (`analysis/session.py`), saved as `GelBlotState`.

---

### Why use this over ImageJ?
ImageJ requires "subjective thresholding"—you decide where the baseline starts and ends by eye. Karcytics is an **objective judge**. It treats every pixel and every lane with the exact same geometric rules, making your data 100% reproducible for publication.

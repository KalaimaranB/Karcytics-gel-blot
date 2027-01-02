# Gel & Blot: User Guide

Gel & Blot walks you through a blot in fourteen steps, grouped into four stages: **Prepare, Lanes, Bands, Results**. The step bar at the top shows where you are. The guide panel on the right shows what to check at each step, ticks off what is already right, and offers a fix where one exists. Press **Continue** (or Ctrl + Enter) to go on. Every step can be revisited, and every change can be undone.

## Getting started

1. Pick what you're measuring, for example a Western blot with a Ponceau stain.
2. Bring its images: one slot per image. You can also open the bundled sample blot or a recent one.

## Prepare

- **Check image**: make sure this is the raw export, with no bands burnt out. The histogram shows saturation. A photo of a membrane can be squared up to its corners and its lighting evened out.
- **Straighten**: turn the image until the bands run along the dashed guides, with the wells at the top.
- **Crop**: drag a frame around the membrane. Only what is inside is searched for lanes. Shift + drag over dust to exclude it.
- **Line up**: a stain or ladder photo is used only once it sits exactly on the blot. In the two-colour overlay, dark means both images agree; green or magenta means they don't.

A Ponceau photo is prepared with the same steps as the blot, one image after the other.

## Lanes

- **Find lanes**: each lane should sit inside one blue frame. Drag an edge to fix it. Right-click to split or merge lanes, or to add a gap for an empty well.
- **Name samples**: say what is in each lane: its name, its kind, each treatment and which replicate it is. You can paste a plan from Excel.

## Bands

- **Background**: the dashed line in the lane profile is what is subtracted. It should hug the baseline between bands and never cut through one.
- **Find bands**: every band should have a box. Double-click to add one, right-click to delete it, and Shift + drag to set the exact rows.
- **Name proteins**: bands at the same height across lanes form a row. Name each row beside the blot. A row named like a loading control (actin, GAPDH, tubulin…) is set as the loading control; you can change its role. × beside a name forgets it, and the row's bands stay.
- **Sizes**: the ladder lane gives every band a size in kDa. This step is optional for now.

## Results

- **Normalise**: divide each protein by a loading control or by the total protein in the same lane, then compare each lane with a control lane.
- **Compare**: each group's mean, spread and fold change. Fold changes are averaged as geometric means, so 2 and 0.5 average to 1. A mean marked * includes saturated lanes, so it is a bound. Ctrl + C copies a table.
- **Figure**: a preview of the planned journal figure.
- **Export**: an Excel workbook, a tidy CSV table, the lane profiles and the workflow, or a preset. Every export carries the methods, the settings used and their references. Names that start like a spreadsheet formula (=, +, -, @) are written as text, and the Methods sheet names the image file without its folder.

Each method can be fine-tuned under *Fine-tune* in the guide panel, which also shows its help and citation. *Save as my defaults* keeps your settings for the next blot.

---

## Quick reference: mouse & keyboard

Press **?** in Gel & Blot to show this card.

| Action | Result |
| :--- | :--- |
| **Click** | Select a lane or band. |
| **Drag a lane edge** | Move it (Find lanes). |
| **Double-click in a lane** | Add a band there (Find bands). |
| **Shift + drag in a lane** | Measure exactly the rows you drag over. |
| **Right-click** | Split, merge or gap lanes; delete a band. |
| **Wheel · Ctrl + drag** | Zoom · pan. The views around the blot follow. |
| **← → · ↑ ↓** | Previous or next lane · band. |
| **Ctrl + Enter** | Continue to the next step. |
| **Ctrl + Z · Ctrl + Shift + Z** | Undo · redo. |

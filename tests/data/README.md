# Test data

- `private/` holds real lab images. It is gitignored because this repository is public: those images are unpublished data and stay on the owner's machine unless the owner approves publishing them. Tests reach them through the `real_image` fixture, which skips when a file is missing, so CI and other clones run without them.
  - `western_chemi_01.png`: a chemiluminescent western blot exported as 8-bit RGBA (J774A.1 cells with and without LPS, probed for phospho-ERK1/2 (Thr202/Tyr204), then the ladder; Bio-Rad ChemiDoc MP).
  - `ponceau_photo_01.jpg`: a phone photo of the Ponceau S-stained membrane, with a coloured prestained ladder (most likely Precision Plus Kaleidoscope).
- Synthetic blots with known amounts come from `karcytics_plugins.gel_blot.analysis.synthetic` (also the bundled sample blot), not from files.

# Test data

- `private/` holds real lab images. It is gitignored because this repository is public: those images are unpublished data and stay on the owner's machine unless the owner approves publishing them. Tests reach them through the `real_image` fixture, which skips when a file is missing, so CI and other clones run without them.
  - `western_chemi_01.png`: a chemiluminescent western blot exported as 8-bit RGBA (two experimental lanes, one LPS-stimulated and one not, then a control with the strongest bands; no ladder).
  - `ponceau_photo_01.jpg`: a phone photo of the Ponceau S-stained membrane, with a coloured prestained ladder.
- Synthetic blots with known amounts come from `tests/fixtures/synthetic_blot.py`, not from files.

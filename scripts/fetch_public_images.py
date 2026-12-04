"""Download the public test images listed in tests/data/public/manifest.json.

Real exports from imagers (Typhoon .gel, Syngene G:box LZW TIFF, LI-COR
Odyssey float TIFF), each openly licensed and credited in the manifest. They
are not kept in the repository: run this once and the tests that use them
stop skipping.

    uv run python scripts/fetch_public_images.py

Every file is checked against its SHA-256; a file already present with the
right checksum is not downloaded again.
"""

from __future__ import annotations

import hashlib
import json
import sys
import urllib.request
from pathlib import Path

FOLDER = Path(__file__).resolve().parent.parent / "tests" / "data" / "public"
_CHUNK = 1 << 20


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def fetch(entry: dict[str, str]) -> str:
    """Download one manifest entry (if needed) and say what happened."""
    target = FOLDER / entry["name"]
    if target.is_file() and _sha256(target) == entry["sha256"]:
        return f"have   {entry['name']}"
    partial = target.with_suffix(target.suffix + ".part")
    request = urllib.request.Request(entry["url"], headers={"User-Agent": "gel-blot-test-images"})
    with urllib.request.urlopen(request, timeout=120) as response, partial.open("wb") as out:  # noqa: S310 - https URLs from the manifest
        while chunk := response.read(_CHUNK):
            out.write(chunk)
    if _sha256(partial) != entry["sha256"]:
        partial.unlink()
        raise ValueError(f"{entry['name']}: checksum does not match the manifest")
    partial.replace(target)
    return f"got    {entry['name']}  ({entry['licence']}, doi:{entry['doi']})"


def main() -> int:
    manifest = json.loads((FOLDER / "manifest.json").read_text(encoding="utf-8"))
    failed = 0
    for entry in manifest["images"]:
        try:
            print(fetch(entry))
        except (OSError, ValueError) as exc:
            failed += 1
            print(f"FAILED {entry['name']}: {exc}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

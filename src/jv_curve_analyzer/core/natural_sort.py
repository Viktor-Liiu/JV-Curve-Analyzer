"""Case-insensitive natural sorting for Windows file names and paths."""

from __future__ import annotations

import re
from pathlib import Path, PurePath

_NUMBER_PATTERN = re.compile(r"(\d+)")

NaturalToken = tuple[int, int | str]
NaturalSortKey = tuple[tuple[NaturalToken, ...], str, str]


def natural_sort_key(value: str | PurePath) -> NaturalSortKey:
    """Return a deterministic, case-insensitive key with numeric path segments.

    Both slash styles are normalized to the Windows separator so callers get the same ordering
    for ``Path`` values and serialized relative paths.
    """
    normalized = str(value).replace("/", "\\")
    folded = normalized.casefold()
    tokens: list[NaturalToken] = []
    for part in _NUMBER_PATTERN.split(folded):
        if not part:
            continue
        tokens.append((1, int(part)) if part.isdecimal() else (0, part))
    return tuple(tokens), folded, normalized


def natural_path_key(path: Path) -> NaturalSortKey:
    """Return a natural key for a concrete path."""
    return natural_sort_key(path)

"""Listing record and Mercedes model normalisation."""

from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict
from typing import Any


# Mercedes model families, most specific pattern first. Each entry maps a set of
# spelling variants (English + Arabic, with and without separators) onto the
# family we group prices by. Grouping by family rather than by exact trim keeps
# each bucket big enough for a median to mean something.
_MODEL_PATTERNS: list[tuple[str, str]] = [
    ("G-Class", r"\b(?:g\s*-?\s*(?:class|wagon)|g\s*63|g\s*55|g\s*500|جي\s*كلاس|جيب\s*جي)\b"),
    ("GLA", r"\b(?:gla\s*-?\s*\d*|جي\s*ال\s*اي)\b"),
    ("GLB", r"\b(?:glb\s*-?\s*\d*)\b"),
    ("GLC", r"\b(?:glc\s*-?\s*\d*|جي\s*ال\s*سي)\b"),
    ("GLE", r"\b(?:gle\s*-?\s*\d*|جي\s*ال\s*اي\s*اي)\b"),
    ("GLS", r"\b(?:gls\s*-?\s*\d*)\b"),
    ("ML", r"\b(?:ml\s*-?\s*\d{3}|ام\s*ال)\b"),
    ("CLA", r"\b(?:cla\s*-?\s*\d*|سي\s*ال\s*اي)\b"),
    ("CLS", r"\b(?:cls\s*-?\s*\d*|سي\s*ال\s*اس)\b"),
    ("SLK", r"\b(?:slk\s*-?\s*\d*)\b"),
    ("AMG-GT", r"\b(?:amg\s*gt|gt\s*63|gt\s*53)\b"),
    ("A-Class", r"\b(?:a\s*-?\s*class|a\s*180|a\s*200|a\s*250)\b"),
    ("B-Class", r"\b(?:b\s*-?\s*class|b\s*180|b\s*200)\b"),
    ("C-Class", r"\b(?:c\s*-?\s*class|c\s*1[0-9]{2}|c\s*2[0-9]{2}|c\s*3[0-9]{2}|c\s*43|c\s*63|سي\s*كلاس|الفئة\s*c)\b"),
    ("E-Class", r"\b(?:e\s*-?\s*class|e\s*[123][0-9]{2}|e\s*43|e\s*53|e\s*63|اي\s*كلاس|الفئة\s*e)\b"),
    ("S-Class", r"\b(?:s\s*-?\s*class|s\s*[3-6][0-9]{2}|s\s*63|s\s*65|اس\s*كلاس|الفئة\s*s)\b"),
    ("V-Class", r"\b(?:v\s*-?\s*class|vito|viano)\b"),
]

_COMPILED = [(name, re.compile(pat, re.IGNORECASE)) for name, pat in _MODEL_PATTERNS]

# Kuwaiti plates and phone numbers pollute titles with 4-digit runs, so only
# accept years in a plausible car range.
_YEAR_RE = re.compile(r"\b(19[89][0-9]|20[0-4][0-9])\b")

_MERCEDES_RE = re.compile(r"\b(?:mercedes|benz|مرسيدس|مرسدس|بنز)\b", re.IGNORECASE)


def normalise_model(text: str) -> str | None:
    """Return the Mercedes family named in `text`, or None if none matches."""
    if not text:
        return None
    for name, pattern in _COMPILED:
        if pattern.search(text):
            return name
    return None


def extract_year(text: str, *, lo: int = 1980, hi: int = 2027) -> int | None:
    """Return the most plausible model year mentioned in `text`.

    When a title carries several years ("2016 shape, 2018 service") the earliest
    in range is the safer read of the model year.
    """
    if not text:
        return None
    years = [int(m) for m in _YEAR_RE.findall(text)]
    years = [y for y in years if lo <= y <= hi]
    return min(years) if years else None


def looks_like_mercedes(text: str) -> bool:
    """True when the text names Mercedes, or names a Mercedes-only model code."""
    if not text:
        return False
    if _MERCEDES_RE.search(text):
        return True
    return normalise_model(text) is not None


@dataclass
class Listing:
    """One car advert, normalised."""

    listing_id: str
    title: str
    price: float | None
    year: int | None
    model: str | None
    mileage: int | None = None
    url: str | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    def to_dict(self, *, include_raw: bool = False) -> dict[str, Any]:
        data = asdict(self)
        if not include_raw:
            data.pop("raw", None)
        return data

    @property
    def is_usable(self) -> bool:
        """Whether this row can take part in a price comparison.

        Listings priced under 100 KWD are placeholders ("price on call", deposit
        adverts, or parts miscategorised as cars) and would drag every median
        down, so they are excluded rather than reported as bargains.
        """
        return (
            self.price is not None
            and self.price >= 100
            and self.year is not None
            and self.model is not None
        )

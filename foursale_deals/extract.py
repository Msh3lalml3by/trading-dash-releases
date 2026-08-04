"""Pull listing records out of a 4Sale page.

4Sale is a Next.js app, so the listing data is already on the page as JSON —
there is no need to scrape rendered markup. Rather than binding to one exact
payload shape (which changes without warning), this module harvests every JSON
blob on the page and then walks it looking for objects that *behave* like a
listing: something with a price and a title. That survives redesigns.
"""

from __future__ import annotations

import json
import re
from typing import Any, Iterator

from .models import Listing, extract_year, looks_like_mercedes, normalise_model

# Next.js ships page data one of two ways depending on router: a single
# __NEXT_DATA__ script (pages router) or streamed self.__next_f.push chunks
# (app router). Both are handled.
_NEXT_DATA_RE = re.compile(
    r'<script[^>]+id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.DOTALL | re.IGNORECASE
)
_JSON_SCRIPT_RE = re.compile(
    r'<script[^>]+type="application/(?:ld\+)?json"[^>]*>(.*?)</script>',
    re.DOTALL | re.IGNORECASE,
)
_NEXT_F_RE = re.compile(r'self\.__next_f\.push\(\s*\[\s*1\s*,\s*(".*?")\s*\]\s*\)', re.DOTALL)

_PRICE_KEYS = ("price", "listingprice", "amount", "cost", "saleprice")
_TITLE_KEYS = ("title", "name", "listingtitle", "subject", "headline")
_ID_KEYS = ("id", "listingid", "adid", "_id", "postid")
_URL_KEYS = ("url", "link", "permalink", "sharelink", "weburl", "slug")
_MILEAGE_KEYS = ("mileage", "km", "kilometers", "kilometres", "odometer", "distance")
_YEAR_KEYS = ("year", "modelyear", "manufactureyear", "makeyear")

_DIGITS_RE = re.compile(r"[\d.]+")


def _norm_key(key: Any) -> str:
    return re.sub(r"[^a-z]", "", str(key).lower())


def _find(obj: dict[str, Any], candidates: tuple[str, ...]) -> Any:
    """Return the first value whose normalised key matches a candidate."""
    normalised = {_norm_key(k): v for k, v in obj.items()}
    for cand in candidates:
        if cand in normalised and normalised[cand] not in (None, "", [], {}):
            return normalised[cand]
    return None


def _to_number(value: Any) -> float | None:
    """Coerce a price/mileage field to a number.

    Handles plain numbers, `{"value": 1234}` wrappers, and display strings such
    as "4,350 KD" or "١٢٣" with Arabic-Indic digits.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, dict):
        for key in ("value", "amount", "raw", "number"):
            if key in value:
                return _to_number(value[key])
        return None
    if isinstance(value, str):
        # Normalise Arabic-Indic and Eastern Arabic-Indic digits to ASCII.
        trans = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
        text = value.translate(trans).replace(",", "").strip()
        match = _DIGITS_RE.search(text)
        if not match:
            return None
        try:
            return float(match.group().rstrip("."))
        except ValueError:
            return None
    return None


def iter_json_blobs(html: str) -> Iterator[Any]:
    """Yield every JSON document embedded in the page."""
    for match in _NEXT_DATA_RE.finditer(html):
        try:
            yield json.loads(match.group(1))
        except (json.JSONDecodeError, ValueError):
            continue

    for match in _JSON_SCRIPT_RE.finditer(html):
        try:
            yield json.loads(match.group(1))
        except (json.JSONDecodeError, ValueError):
            continue

    # App-router chunks are JSON *strings* holding a flight payload; the useful
    # part is any embedded JSON object, so unwrap the string then rescue any
    # top-level object or array inside it.
    for match in _NEXT_F_RE.finditer(html):
        try:
            chunk = json.loads(match.group(1))
        except (json.JSONDecodeError, ValueError):
            continue
        for candidate in _rescue_json_objects(chunk):
            yield candidate


def _rescue_json_objects(text: str) -> Iterator[Any]:
    """Yield balanced JSON objects/arrays found anywhere inside `text`."""
    decoder = json.JSONDecoder()
    for idx, char in enumerate(text):
        if char not in "{[":
            continue
        try:
            obj, _ = decoder.raw_decode(text[idx:])
        except ValueError:
            continue
        if isinstance(obj, (dict, list)) and obj:
            yield obj


def _walk(node: Any) -> Iterator[dict[str, Any]]:
    """Depth-first walk yielding every dict in a nested structure."""
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for item in node:
            yield from _walk(item)


def _as_listing(obj: dict[str, Any], *, base_url: str) -> Listing | None:
    """Interpret a dict as a Listing, or return None if it is not one."""
    title = _find(obj, _TITLE_KEYS)
    if not isinstance(title, str) or not title.strip():
        return None

    price = _to_number(_find(obj, _PRICE_KEYS))
    if price is None:
        return None

    listing_id = _find(obj, _ID_KEYS)
    listing_id = str(listing_id) if listing_id is not None else ""

    # Year may be a field, or only present in the title text.
    year = _to_number(_find(obj, _YEAR_KEYS))
    year_int = int(year) if year and 1980 <= year <= 2027 else extract_year(title)

    url = _find(obj, _URL_KEYS)
    if isinstance(url, str) and url and not url.startswith("http"):
        url = f"{base_url.rstrip('/')}/{url.lstrip('/')}"
    elif not isinstance(url, str):
        url = None
    if url is None and listing_id:
        url = f"{base_url.rstrip('/')}/en/listing/{listing_id}"

    mileage = _to_number(_find(obj, _MILEAGE_KEYS))

    return Listing(
        listing_id=listing_id,
        title=title.strip(),
        price=price,
        year=year_int,
        model=normalise_model(title),
        mileage=int(mileage) if mileage else None,
        url=url,
        raw=obj,
    )


def extract_listings(
    html: str,
    *,
    base_url: str = "https://www.q84sale.com",
    mercedes_only: bool = True,
) -> list[Listing]:
    """Extract listings from one 4Sale HTML page, de-duplicated by listing id."""
    found: dict[str, Listing] = {}
    seen_untitled = 0

    for blob in iter_json_blobs(html):
        for node in _walk(blob):
            listing = _as_listing(node, base_url=base_url)
            if listing is None:
                continue
            if mercedes_only and not looks_like_mercedes(listing.title):
                continue

            if listing.listing_id:
                key = listing.listing_id
            else:
                # Without an id, fall back to title+price so genuine duplicates
                # still collapse but distinct cars do not.
                key = f"_anon:{listing.title}:{listing.price}"
                seen_untitled += 1

            existing = found.get(key)
            # Prefer the record carrying the most detail; page payloads often
            # include both a summary and a fuller copy of the same advert.
            if existing is None or _detail_score(listing) > _detail_score(existing):
                found[key] = listing

    return list(found.values())


def _detail_score(listing: Listing) -> int:
    return sum(
        1
        for value in (listing.year, listing.model, listing.mileage, listing.url)
        if value is not None
    )

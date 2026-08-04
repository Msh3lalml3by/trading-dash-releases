"""Work out which listings are priced below their peers."""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from typing import Iterable, Sequence

from .models import Listing


@dataclass
class Deal:
    """A listing judged cheap relative to comparable cars."""

    listing: Listing
    market_price: float
    sample_size: int
    comparison: str
    high_mileage: bool = False

    @property
    def discount(self) -> float:
        """Fraction below the market price, e.g. 0.22 for 22% cheaper."""
        assert self.listing.price is not None
        return 1.0 - (self.listing.price / self.market_price)

    @property
    def saving(self) -> float:
        assert self.listing.price is not None
        return self.market_price - self.listing.price

    def to_dict(self) -> dict:
        return {
            **self.listing.to_dict(),
            "market_price": round(self.market_price, 3),
            "discount_pct": round(self.discount * 100, 1),
            "saving": round(self.saving, 3),
            "sample_size": self.sample_size,
            "comparison": self.comparison,
            "high_mileage": self.high_mileage,
        }


def _median(values: Sequence[float]) -> float:
    return statistics.median(values)


def find_deals(
    listings: Iterable[Listing],
    *,
    min_year: int = 2015,
    threshold: float = 0.20,
    min_sample: int = 4,
    year_window: int = 1,
) -> list[Deal]:
    """Return listings priced at least `threshold` below comparable cars.

    Comparables are other adverts for the same model family and year. When that
    exact bucket is too thin to trust, the search widens to the same model
    within +/- `year_window` years, and the widening is recorded on the Deal so
    the caller can see how the benchmark was formed. Buckets that stay below
    `min_sample` are skipped entirely — a "median" of two cars is not a market
    price, and reporting one would invent bargains that do not exist.
    """
    usable = [x for x in listings if x.is_usable and x.year is not None and x.year >= min_year]

    exact: dict[tuple[str, int], list[Listing]] = {}
    for item in usable:
        assert item.model is not None and item.year is not None
        exact.setdefault((item.model, item.year), []).append(item)

    deals: list[Deal] = []
    for item in usable:
        assert item.model is not None and item.year is not None and item.price is not None
        key = (item.model, item.year)
        peers = exact[key]
        comparison = f"{item.model} {item.year}"

        if len(peers) < min_sample and year_window > 0:
            widened = [
                other
                for other in usable
                if other.model == item.model
                and other.year is not None
                and abs(other.year - item.year) <= year_window
            ]
            if len(widened) > len(peers):
                peers = widened
                lo, hi = item.year - year_window, item.year + year_window
                comparison = f"{item.model} {lo}-{hi}"

        if len(peers) < min_sample:
            continue

        prices = [p.price for p in peers if p.price is not None]
        market = _median(prices)
        if market <= 0:
            continue

        discount = 1.0 - (item.price / market)
        if discount < threshold:
            continue

        # A cheap car with far above-average mileage is usually priced fairly,
        # not underpriced. Flag it rather than dropping it, since a high-mileage
        # bargain can still be the right buy.
        mileages = [p.mileage for p in peers if p.mileage]
        high_mileage = bool(
            item.mileage and mileages and item.mileage > _median(mileages) * 1.4
        )

        deals.append(
            Deal(
                listing=item,
                market_price=market,
                sample_size=len(peers),
                comparison=comparison,
                high_mileage=high_mileage,
            )
        )

    deals.sort(key=lambda d: d.discount, reverse=True)
    return deals


def summarise_market(
    listings: Iterable[Listing], *, min_year: int = 2015
) -> list[dict]:
    """Median price per model/year, for context alongside the deal list."""
    buckets: dict[tuple[str, int], list[float]] = {}
    for item in listings:
        if not item.is_usable or item.year is None or item.year < min_year:
            continue
        assert item.model is not None and item.price is not None
        buckets.setdefault((item.model, item.year), []).append(item.price)

    rows = [
        {
            "model": model,
            "year": year,
            "count": len(prices),
            "median": round(_median(prices), 3),
            "min": round(min(prices), 3),
            "max": round(max(prices), 3),
        }
        for (model, year), prices in buckets.items()
    ]
    rows.sort(key=lambda r: (r["model"], r["year"]))
    return rows

"""Command line entry point: find underpriced Mercedes on 4Sale."""

from __future__ import annotations

import argparse
import json
import sys

from .analyze import find_deals, summarise_market
from .extract import extract_listings
from .fetch import BASE_URL, FetchError, iter_local_pages, iter_search_pages
from .models import Listing


_OFFLINE_HINT = (
    "hint: if your network blocks 4Sale, open the search pages in a browser, "
    'save them ("Save page as" -> complete/HTML), and re-run with '
    "--from-dir <folder>"
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="foursale-deals",
        description="Find Mercedes listings on 4Sale (q84sale.com) priced below the market.",
    )
    parser.add_argument(
        "--pages", type=int, default=5, help="search result pages to scan (default: 5)"
    )
    parser.add_argument(
        "--min-year", type=int, default=2015, help="oldest model year to include (default: 2015)"
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=20.0,
        help="minimum %% below market to report (default: 20)",
    )
    parser.add_argument(
        "--min-sample",
        type=int,
        default=4,
        help="comparable cars needed before a median is trusted (default: 4)",
    )
    parser.add_argument(
        "--from-dir",
        metavar="DIR",
        help="parse saved HTML pages from DIR instead of fetching (offline mode)",
    )
    parser.add_argument("--json", action="store_true", help="print JSON instead of a table")
    parser.add_argument("--market", action="store_true", help="also print median price per model")
    parser.add_argument("--delay", type=float, default=1.5, help="seconds between requests")
    parser.add_argument("--base-url", default=BASE_URL, help=argparse.SUPPRESS)
    return parser


def _collect(args: argparse.Namespace) -> list[Listing]:
    if args.from_dir:
        pages = iter_local_pages(args.from_dir)
    else:
        pages = iter_search_pages(
            pages=args.pages,
            delay=args.delay,
            base_url=args.base_url,
            verbose=not args.json,
        )

    by_id: dict[str, Listing] = {}
    for source, html in pages:
        found = extract_listings(html, base_url=args.base_url)
        if not args.json:
            print(f"  - {len(found):>3} listings from {source}")
        for listing in found:
            key = listing.listing_id or f"{listing.title}:{listing.price}"
            by_id.setdefault(key, listing)
    return list(by_id.values())


def _print_table(deals, threshold: float, min_year: int) -> None:
    if not deals:
        print(
            f"\nNo Mercedes {min_year}+ found at {threshold:.0f}% or more below market.\n"
            "Try --pages 10 to widen the search, or --threshold 10 to loosen it."
        )
        return

    print(f"\n{len(deals)} listing(s) at least {threshold:.0f}% below market:\n")
    header = f"{'Model':<10} {'Year':<6} {'Price':>9} {'Market':>9} {'Off':>6}  {'KM':>8}  Link"
    print(header)
    print("-" * len(header))

    for deal in deals:
        item = deal.listing
        km = f"{item.mileage:,}" if item.mileage else "-"
        flag = " *" if deal.high_mileage else ""
        print(
            f"{item.model or '?':<10} {item.year or '?':<6} "
            f"{item.price:>9,.0f} {deal.market_price:>9,.0f} "
            f"{deal.discount * 100:>5.0f}% {km:>9}  {item.url or '-'}{flag}"
        )
        print(f"{'':13}{item.title[:100]}")
        print(f"{'':13}vs {deal.sample_size} x {deal.comparison}")

    if any(d.high_mileage for d in deals):
        print("\n* mileage well above the comparison group - the low price may be fair.")
    print("\nPrices in KWD. Always inspect the car and verify history before buying.")


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)

    if not 0 < args.threshold < 100:
        print("error: --threshold must be between 0 and 100", file=sys.stderr)
        return 2

    if not args.json:
        source = args.from_dir or args.base_url
        print(f"Scanning {source} for Mercedes {args.min_year}+ ...")

    try:
        listings = _collect(args)
    except FetchError as exc:
        print(f"error: {exc}", file=sys.stderr)
        print(_OFFLINE_HINT, file=sys.stderr)
        return 1

    if not listings:
        print("error: no listings could be parsed from the pages fetched.", file=sys.stderr)
        if not args.from_dir:
            print(_OFFLINE_HINT, file=sys.stderr)
        return 1

    deals = find_deals(
        listings,
        min_year=args.min_year,
        threshold=args.threshold / 100.0,
        min_sample=args.min_sample,
    )

    if args.json:
        payload = {
            "scanned": len(listings),
            "deals": [d.to_dict() for d in deals],
        }
        if args.market:
            payload["market"] = summarise_market(listings, min_year=args.min_year)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print(f"\nParsed {len(listings)} Mercedes listing(s).")
    if args.market:
        rows = summarise_market(listings, min_year=args.min_year)
        print(f"\nMarket medians ({args.min_year}+):\n")
        print(f"{'Model':<10} {'Year':<6} {'N':>4} {'Median':>9} {'Low':>9} {'High':>9}")
        print("-" * 52)
        for row in rows:
            print(
                f"{row['model']:<10} {row['year']:<6} {row['count']:>4} "
                f"{row['median']:>9,.0f} {row['min']:>9,.0f} {row['max']:>9,.0f}"
            )

    _print_table(deals, args.threshold, args.min_year)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

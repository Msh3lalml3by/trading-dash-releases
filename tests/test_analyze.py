import pytest

from foursale_deals.analyze import find_deals, summarise_market
from foursale_deals.models import Listing


def make(price, year=2017, model="E-Class", mileage=None, listing_id=None):
    return Listing(
        listing_id=listing_id or f"id-{price}-{year}-{mileage or 0}",
        title=f"Mercedes {model} {year}",
        price=price,
        year=year,
        model=model,
        mileage=mileage,
    )


def test_flags_listing_below_median():
    listings = [make(p) for p in (5000, 5100, 5000, 4900)] + [make(3000)]
    deals = find_deals(listings, threshold=0.20)

    assert len(deals) == 1
    assert deals[0].listing.price == 3000
    assert deals[0].market_price == 5000
    assert deals[0].discount == pytest.approx(0.40)
    assert deals[0].saving == pytest.approx(2000)


def test_respects_threshold():
    listings = [make(p) for p in (5000, 5100, 5000, 4900)] + [make(4500)]
    # 10% below median: reported at a 5% threshold, not at 20%.
    assert find_deals(listings, threshold=0.20) == []
    assert len(find_deals(listings, threshold=0.05)) == 1


def test_min_year_filter():
    listings = [make(p, year=2012) for p in (5000, 5100, 5000, 4900)] + [make(2000, year=2012)]
    assert find_deals(listings, min_year=2015) == []


def test_thin_bucket_is_skipped_not_guessed():
    # Two cars are not a market; no deal should be invented from them.
    listings = [make(5000), make(2000)]
    assert find_deals(listings, min_sample=4, year_window=0) == []


def test_widens_to_year_window_when_bucket_thin():
    listings = [
        make(5000, year=2016),
        make(5100, year=2016),
        make(4900, year=2018),
        make(5000, year=2018),
        make(3000, year=2017),
    ]
    deals = find_deals(listings, threshold=0.20, min_sample=4, year_window=1)

    assert len(deals) == 1
    assert deals[0].listing.price == 3000
    assert "2016-2018" in deals[0].comparison
    assert deals[0].sample_size == 5


def test_models_are_compared_separately():
    listings = [make(p, model="S-Class") for p in (12000, 12500, 12000, 11800)]
    listings += [make(p, model="C-Class") for p in (4000, 4100, 4000, 3900)]
    # A C-Class at 4,000 is normal for a C-Class and must not read as a
    # bargain against S-Class prices.
    assert find_deals(listings, threshold=0.20) == []


def test_placeholder_prices_excluded():
    listings = [make(p) for p in (5000, 5100, 5000, 4900)] + [make(1)]
    deals = find_deals(listings, threshold=0.20)
    assert deals == []


def test_high_mileage_is_flagged():
    listings = [make(5000, mileage=m) for m in (80_000, 85_000, 80_000, 82_000)]
    listings.append(make(3000, mileage=250_000))

    deals = find_deals(listings, threshold=0.20)
    assert len(deals) == 1
    assert deals[0].high_mileage is True


def test_results_sorted_by_discount():
    listings = [make(p) for p in (5000, 5100, 5000, 4900)]
    listings += [make(3500, listing_id="mid"), make(2000, listing_id="best")]

    deals = find_deals(listings, threshold=0.20)
    assert [d.listing.listing_id for d in deals] == ["best", "mid"]


def test_summarise_market():
    listings = [make(p, year=2016) for p in (4000, 5000, 6000)]
    rows = summarise_market(listings)

    assert rows == [
        {"model": "E-Class", "year": 2016, "count": 3, "median": 5000.0, "min": 4000.0, "max": 6000.0}
    ]


def test_unusable_listings_ignored():
    listings = [make(p) for p in (5000, 5100, 5000, 4900)]
    listings.append(Listing("x", "Mercedes E300", price=None, year=2017, model="E-Class"))
    listings.append(Listing("y", "Mercedes", price=3000, year=None, model="E-Class"))

    deals = find_deals(listings, threshold=0.20)
    assert deals == []

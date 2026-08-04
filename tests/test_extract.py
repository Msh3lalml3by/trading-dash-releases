import json

from foursale_deals.extract import extract_listings, iter_json_blobs
from foursale_deals.models import extract_year, looks_like_mercedes, normalise_model


def _next_data_page(listings):
    payload = {"props": {"pageProps": {"data": {"listings": listings}}}}
    return (
        "<html><body><div id='__next'></div>"
        f"<script id=\"__NEXT_DATA__\" type=\"application/json\">{json.dumps(payload, ensure_ascii=False)}</script>"
        "</body></html>"
    )


def test_extracts_listings_from_next_data():
    html = _next_data_page(
        [
            {
                "id": 20539560,
                "title": "مرسيدس E300 موديل 2017 عداد 115 الف كم بانوراما",
                "price": 4350,
                "mileage": 115000,
                "slug": "/ar/listing/e-class-20539560",
            },
            {
                "id": 20765829,
                "title": "Mercedes C200 2016 full option",
                "price": {"value": 3900},
                "url": "https://www.q84sale.com/en/listing/c-class-20765829",
            },
        ]
    )

    listings = extract_listings(html)
    by_id = {x.listing_id: x for x in listings}

    assert set(by_id) == {"20539560", "20765829"}

    e300 = by_id["20539560"]
    assert e300.price == 4350
    assert e300.year == 2017
    assert e300.model == "E-Class"
    assert e300.mileage == 115000
    assert e300.url == "https://www.q84sale.com/ar/listing/e-class-20539560"

    c200 = by_id["20765829"]
    assert c200.price == 3900
    assert c200.model == "C-Class"
    assert c200.year == 2016


def test_price_strings_and_arabic_digits():
    html = _next_data_page(
        [
            {"id": 1, "title": "مرسيدس S500 2015", "price": "5,750 KD"},
            {"id": 2, "title": "مرسيدس GLC 2016", "price": "٤٢٠٠"},
        ]
    )
    prices = {x.listing_id: x.price for x in extract_listings(html)}
    assert prices == {"1": 5750.0, "2": 4200.0}


def test_ignores_non_mercedes_when_filtering():
    html = _next_data_page(
        [
            {"id": 1, "title": "Toyota Camry 2016", "price": 3000},
            {"id": 2, "title": "مرسيدس E350 2015", "price": 4000},
        ]
    )
    listings = extract_listings(html)
    assert [x.listing_id for x in listings] == ["2"]

    unfiltered = extract_listings(html, mercedes_only=False)
    assert len(unfiltered) == 2


def test_app_router_streamed_chunks():
    payload = {"listings": [{"id": 99, "title": "Mercedes E300 2018", "price": 6100}]}
    chunk = json.dumps(f"2:{json.dumps(payload, ensure_ascii=False)}", ensure_ascii=False)
    html = f"<script>self.__next_f.push([1,{chunk}])</script>"

    listings = extract_listings(html)
    assert len(listings) == 1
    assert listings[0].price == 6100
    assert listings[0].year == 2018


def test_deduplicates_preferring_richer_record():
    html = _next_data_page(
        [
            {"id": 5, "title": "Mercedes C300 2017", "price": 5000},
            {
                "id": 5,
                "title": "Mercedes C300 2017",
                "price": 5000,
                "mileage": 80000,
                "url": "/en/listing/c-class-5",
            },
        ]
    )
    listings = extract_listings(html)
    assert len(listings) == 1
    assert listings[0].mileage == 80000


def test_malformed_json_is_skipped_not_fatal():
    html = (
        '<script id="__NEXT_DATA__" type="application/json">{ broken json </script>'
        + _next_data_page([{"id": 7, "title": "Mercedes E200 2015", "price": 3500}])
    )
    listings = extract_listings(html)
    assert [x.listing_id for x in listings] == ["7"]


def test_iter_json_blobs_handles_empty_page():
    assert list(iter_json_blobs("<html><body>nothing</body></html>")) == []


class TestNormalisation:
    def test_model_families(self):
        assert normalise_model("مرسيدس E300 2017") == "E-Class"
        assert normalise_model("Mercedes GLC 250 2016") == "GLC"
        assert normalise_model("G63 AMG 2018") == "G-Class"
        assert normalise_model("CLA 250") == "CLA"
        assert normalise_model("Toyota Camry") is None

    def test_year_picks_earliest_plausible(self):
        assert extract_year("E300 2016 shape, serviced 2018") == 2016
        assert extract_year("no year here") is None
        # Phone numbers must not be mistaken for years.
        assert extract_year("call 9900 5544") is None

    def test_mercedes_detection(self):
        assert looks_like_mercedes("مرسيدس بنز")
        assert looks_like_mercedes("E300 full option")  # model code alone
        assert not looks_like_mercedes("Nissan Patrol 2016")

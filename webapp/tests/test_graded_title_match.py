import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from pricing_engine import graded_title_matches as m


def test_adjacent_grader_and_grade():
    assert m("TAG", 10, "2025 pokemon jp 764 pikachu ex tag 10 gem mint")
    assert m("TAG", 10, "tag 10 pikachu ex 764 mc star deck")
    assert m("TAG", 10, "pikachu ex tag grade 10")
    assert m("PSA", 9, "psa-9 charizard")
    assert m("PSA", 10, "psa10 charizard")


def test_raw_and_wrong_listings_rejected():
    # both words present but not a TAG 10 slab
    assert not m("TAG", 10, "pikachu ex 764/742 tag team style 10 mang raw nm")
    assert not m("TAG", 10, "pikachu ex tag 9 gem mint 10 point inspection")
    assert not m("TAG", 10, "pikachu ex psa 10")
    assert not m("ACE", 10, "pikachu ex space 10")
    assert not m("PSA", 9, "psa 9.5 charizard")
    assert not m("PSA", 10, "psa 100 charizard")


def test_pristine_sentinel():
    assert m("TAG", 10.5, "pikachu tag 10 pristine")
    assert m("CGC", 10.5, "cgc pristine 10 pikachu")
    assert m("BGS", 10.5, "bgs 10 black label")
    assert not m("TAG", 10.5, "pikachu tag 10 gem mint")


def test_graded_browse_accepts_single_exact_listing(monkeypatch):
    import asyncio
    import ebay_browse_api as b

    class It:
        def __init__(self, title, price):
            self.title, self.price_usd = title, price

    async def fake_search(query, **kw):
        return [It("2025 Pokemon JP MC-Start Deck 100 Battle Coll 764 Pikachu ex TAG 10 GEM MINT", 1899.99),
                It("Pikachu ex 764/742 raw nm tag team 10", 40.0)]

    monkeypatch.setattr(b, "search_items", fake_search)
    run = lambda **kw: asyncio.run(b.median_relevant_price(
        "Pikachu ex", "Start Deck 100", "764/742", language="japanese",
        grade_company="TAG", grade=10, **kw))
    assert run() is None                       # default needs 3
    r = run(min_samples=1)
    assert r and r["median_usd"] == 1899.99

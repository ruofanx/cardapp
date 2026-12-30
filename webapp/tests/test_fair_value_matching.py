"""Fair value must match a Japanese card by set AND number, and say why when it can't."""
import asyncio
import os
import sys
from types import SimpleNamespace

import httpx

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

import app as app_module
import tcgdex_lookup as t


def _client(cards, urls):
    class FakeClient:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, url, params=None):
            urls.append(url)
            card = cards.get(url.rsplit("/", 1)[-1])
            return httpx.Response(200 if card else 404, json=card or {},
                                  request=httpx.Request("GET", url))
    return FakeClient


def test_set_names_as_stored_in_collection():
    assert t.resolve_exact_set_id("Pokemon Japanese Terastal Festival") == "SV8a"
    assert t.resolve_exact_set_id("Pokemon Japanese Mega Dream ex") == "M2a"
    assert t.resolve_exact_set_id("VSTARユニバース") == "S12a"
    assert t.resolve_exact_set_id("Pokemon Japanese Tag Team Starter Set") is None


def test_no_name_search_fallback(monkeypatch):
    urls = []
    monkeypatch.setattr(t.httpx, "AsyncClient", _client({}, urls))
    out = asyncio.run(t.lookup_jp_card_exact("Umbreon ex", "Pokemon Japanese Terastal Festival", "217"))
    assert out is None
    assert all("/cards/SV8a-" in u for u in urls)


def test_vintage_number_hit_needs_matching_name(monkeypatch):
    cards = {"PMCG6-065": {"id": "PMCG6-065", "name": "カツラのケンタロス"},
             "neo1-072": {"id": "neo1-072", "name": "ルギア"}}
    monkeypatch.setattr(t.httpx, "AsyncClient", _client(cards, []))
    assert asyncio.run(t.lookup_jp_card_exact(
        "Sabrina's Alakazam", "Pokemon Japanese Challenge from the Darkness", "65")) is None
    assert asyncio.run(t.lookup_jp_card_exact("ルギア", "金、銀、新世界へ...", "072")).name == "ルギア"


def test_gap_reasons():
    def card(set_name, number, language="japanese"):
        return SimpleNamespace(set_name=set_name, card_number=number, language=language)
    assert "Add a set name" in app_module._fair_value_gap(card("", ""), None)
    assert "isn't recognized" in app_module._fair_value_gap(card("Unknown Set", "1"), None)
    assert "No rarity data" in app_module._fair_value_gap(
        card("Pokemon Japanese Terastal Festival", "217"), None)

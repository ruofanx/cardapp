"""Graded cards must price from that grader+grade, never raw NM sales."""
from __future__ import annotations

import asyncio
import math
import os
import sys
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import app as app_module
import ebay_browse_api
import graded_price_resolver as gpr
import pricing_model.db as pmdb
from auth import get_current_account
from pricing_engine import (
    CardIdentity,
    CardQuery,
    build_ebay_query_string,
    graded_search_phrase,
    graded_title_matches,
)
from pricing_model.features import CardFeatures

os.environ.setdefault("PRICING_MODEL_DB", "/tmp/test_graded_ebay_pm.sqlite")


def test_graded_query_includes_grader_and_grade_not_raw_exclusions():
    ident = CardIdentity(name="Charizard", set_name="Base", card_number="4", language="english")
    psa = build_ebay_query_string(CardQuery(
        card=ident, is_graded=True, grade_company="PSA", grade=10,
    ))
    assert "PSA 10" in psa
    assert "-PSA" not in psa
    assert "-CGC" not in psa

    bgs = build_ebay_query_string(CardQuery(
        card=ident, is_graded=True, grade_company="BGS", grade=9.5,
    ))
    assert "BGS 9.5" in bgs

    tag_p = build_ebay_query_string(CardQuery(
        card=ident, is_graded=True, grade_company="TAG", grade=10.5,
    ))
    assert "TAG 10 Pristine" in tag_p
    assert "10.5" not in tag_p

    ace = build_ebay_query_string(CardQuery(
        card=ident, is_graded=True, grade_company="ACE", grade=10,
    ))
    assert "ACE 10" in ace


def test_graded_search_phrase_and_title_filter():
    assert graded_search_phrase("BGS", 10.5) == "BGS 10 Black Label"
    assert graded_title_matches("ACE", 10, "ace 10 team rocket's mewtwo ex 231")
    assert not graded_title_matches("ACE", 10, "team rocket's mewtwo ex 231 near mint")
    assert not graded_title_matches("PSA", 10, "charizard psa 9")


def test_browse_graded_search_requests_graded_condition_and_aspects(monkeypatch):
    seen = []

    async def fake_search(query, **kw):
        seen.append({"query": query, "kw": kw})
        return []

    monkeypatch.setattr(ebay_browse_api, "search_items", fake_search)
    asyncio.run(ebay_browse_api.median_relevant_price(
        "Mewtwo ex", "Destined Rivals", "231",
        grade_company="ACE", grade=10, min_samples=1,
    ))
    assert seen, "graded Browse search was not called"
    first = seen[0]
    assert "ACE 10" in first["query"]
    assert first["kw"]["condition_ids"] == "2750"
    assert "Professional Grader:{ACE}" in first["kw"]["aspect_filter"]
    assert "Grade:{10}" in first["kw"]["aspect_filter"]
    # Empty aspect hit retries graded-condition only; raw category is never used.
    assert all(call["kw"].get("condition_ids") == "2750" for call in seen)


def test_browse_graded_median_ignores_raw_nm_titles(monkeypatch):
    class It:
        def __init__(self, title, price):
            self.title, self.price_usd = title, price
            self.item_url = "https://ebay.example/item"

    async def fake_search(query, **kw):
        return [
            It("Team Rocket's Mewtwo ex 231/182 Destined Rivals NM", 310.00),
            It("ACE 10 Team Rocket's Mewtwo EX 231/182 Destined Rivals", 498.76),
        ]

    monkeypatch.setattr(ebay_browse_api, "search_items", fake_search)
    result = asyncio.run(ebay_browse_api.median_relevant_price(
        "Team Rocket's Mewtwo ex", "Destined Rivals", "231",
        grade_company="ACE", grade=10, min_samples=1,
    ))
    assert result is not None
    assert result["median_usd"] == 498.76
    assert result["sample_size"] == 1


def test_resolver_does_not_return_raw_nm_as_graded_price(monkeypatch):
    async def no_pc(*_a, **_k):
        return None

    async def no_browse(*_a, **_k):
        return None

    async def no_sold(*_a, **_k):
        return None

    async def raw_nm(*_a, **_k):
        return SimpleNamespace(nm_price=43.78, baseline_label="PriceCharting Ungraded", extra_note=None)

    monkeypatch.setattr(gpr.pricecharting_lookup, "lookup_graded_price", no_pc)
    monkeypatch.setattr(gpr.ebay_browse_api, "median_relevant_price", no_browse)
    monkeypatch.setattr(gpr.ebay_lookup, "lookup_recent_n_mean", no_sold)
    monkeypatch.setattr(gpr.raw_price_resolver, "resolve_raw_price", raw_nm)

    graded = asyncio.run(gpr.resolve_graded_price(
        "Team Rocket's Mewtwo ex", "Destined Rivals", "240",
        "english", "ACE", 10,
    ))
    assert graded is not None
    assert graded.estimated is True
    assert graded.price_usd == round(43.78 * 2.60, 2)
    assert graded.price_usd != 43.78
    assert "NM" in graded.source


def test_resolver_prefers_exact_ace10_browse_over_raw(monkeypatch):
    async def no_pc(*_a, **_k):
        return None

    async def browse(*_a, **_k):
        return {
            "median_usd": 495.37,
            "sample_size": 2,
            "raw_sample_size": 8,
            "query": "Team Rocket's Mewtwo ex 231 ACE 10",
            "items": [],
            "low_usd": 455.0,
            "high_usd": 499.0,
        }

    monkeypatch.setattr(gpr.pricecharting_lookup, "lookup_graded_price", no_pc)
    monkeypatch.setattr(gpr.ebay_browse_api, "median_relevant_price", browse)

    graded = asyncio.run(gpr.resolve_graded_price(
        "Team Rocket's Mewtwo ex", "Destined Rivals", "231",
        "english", "ACE", 10,
    ))
    assert graded.price_usd == 495.37
    assert graded.estimated is False
    assert "ACE" in graded.source


@pytest.fixture
def prediction_client(monkeypatch, tmp_path):
    monkeypatch.setattr(pmdb, "DB_PATH", tmp_path / "pm.sqlite")
    if pmdb.DB_PATH.exists():
        pmdb.DB_PATH.unlink()
    pmdb.init_db()
    app_module.app.dependency_overrides[get_current_account] = lambda: {
        "id": "acct", "email": "a@b.c", "plan": "pro", "trial_ends_at": None,
    }
    monkeypatch.setattr(app_module.db, "profile_ids_for_account", lambda account_id: [1])
    yield TestClient(app_module.app)
    app_module.app.dependency_overrides.clear()


def _seed_run():
    pmdb.save_model_run(pmdb.ModelRun(
        id=None, fitted_at="",
        coefficients_raw={"intercept": math.log(6.71)},
        coefficients_psa10={"intercept": math.log(80.0)},
        lifecycle_curve={}, market_index={}, psa9_fraction=0.4,
        residual_std_raw=0.2, residual_std_psa10=0.2,
        r_squared_raw=0.7, r_squared_psa10=0.6, n_cards=500,
    ))


def test_graded_prediction_does_not_compare_against_raw_fair_value(prediction_client, monkeypatch):
    card = app_module.db.Card(
        id=9, user_id=1, name="Team Rocket's Mewtwo ex", set_name="Destined Rivals",
        card_number="231", language="english", condition="NM",
        is_graded=True, grade_company="ACE", grade=10,
        current_market_price=865.77,
    )
    monkeypatch.setattr(app_module.db, "get_card", lambda cid: card if cid == 9 else None)
    pmdb.upsert_card_features(9, CardFeatures(
        canonical_rarity="rare_holo", pull_scarcity=1.0, gem_rate=0.5,
        character_tier="C", is_trainer_art=False, language="english",
        era="sv", release_date="2025-05-30", months_since_release=12.0,
    ))
    _seed_run()

    resp = prediction_client.get("/api/cards/9/prediction")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["raw_fair_value"]["point_estimate"] == pytest.approx(6.71, abs=0.05)
    assert body["fair_value"]["basis"].startswith("graded:ACE")
    # ACE 10 fair value must sit on the graded scale, not the $6.71 raw estimate.
    assert body["fair_value"]["point_estimate"] > 20
    # Still allowed to be overvalued, but not because raw $6.71 was used.
    assert body["fair_value"]["point_estimate"] != pytest.approx(6.71, abs=0.05)


def test_rankings_use_graded_fair_value(prediction_client, monkeypatch):
    card = app_module.db.Card(
        id=9, user_id=1, name="Team Rocket's Mewtwo ex", set_name="Destined Rivals",
        card_number="231", language="english", condition="NM",
        is_graded=True, grade_company="ACE", grade=10,
        current_market_price=865.77,
    )
    monkeypatch.setattr(app_module.db, "list_cards", lambda uid: [card])
    pmdb.upsert_card_features(9, CardFeatures(
        canonical_rarity="rare_holo", pull_scarcity=1.0, gem_rate=0.5,
        character_tier="C", is_trainer_art=False, language="english",
        era="sv", release_date="2025-05-30", months_since_release=12.0,
    ))
    _seed_run()
    resp = prediction_client.get("/api/users/1/rankings")
    assert resp.status_code == 200
    row = resp.json()["rankings"][0]
    assert row["fair_value"] > 20
    assert row["fair_value_basis"].startswith("graded:ACE")

"""Scan step 1: only successful scans count, and every scan reports timings."""
import logging

import pytest
from fastapi.testclient import TestClient

import app as app_module
import ebay_browse_api
import ocr_engine
from auth import get_current_account
from ocr_engine import IdentifyResult
from pricing_engine import CardIdentity
from scan_timing import ScanTimer


@pytest.fixture
def scans(monkeypatch):
    """Client for a free account, plus the list of counted scans."""
    app_module.app.dependency_overrides[get_current_account] = lambda: {
        "id": "acct", "email": "t@example.com", "plan": "free", "trial_ends_at": None,
    }
    counted = []
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")
    monkeypatch.setattr(app_module.db, "get_scan_count", lambda *a: 0)
    monkeypatch.setattr(app_module.db, "increment_scan_count", lambda *a: counted.append(a))

    async def none(*a, **k):
        return None

    async def empty(*a, **k):
        return []
    monkeypatch.setattr(app_module.card_lookup, "lookup_card", none)
    monkeypatch.setattr(app_module.card_lookup, "search_cards", empty)
    monkeypatch.setattr(ebay_browse_api, "search_items", empty)
    yield TestClient(app_module.app), counted
    app_module.app.dependency_overrides.clear()


def _reads(monkeypatch, name):
    identity = CardIdentity(name=name, set_name="151", card_number="173/165",
                            language="english", variant=None)
    monkeypatch.setattr(ocr_engine, "identify_card", lambda *a, **k: IdentifyResult(
        identity=identity, confidence=0.9, source="llm", phash="x"))


def _scan(client):
    return client.post("/api/identify", files={"photo": ("a.jpg", b"fake", "image/jpeg")})


def test_successful_scan_counts_once(scans, monkeypatch):
    client, counted = scans
    _reads(monkeypatch, "Pikachu")
    assert _scan(client).status_code == 200
    assert len(counted) == 1


def test_failed_read_does_not_count(scans, monkeypatch):
    client, counted = scans

    def boom(*a, **k):
        raise RuntimeError("provider down")
    monkeypatch.setattr(ocr_engine, "identify_card", boom)
    assert _scan(client).status_code == 500
    assert counted == []


def test_unreadable_card_does_not_count(scans, monkeypatch):
    client, counted = scans
    _reads(monkeypatch, "")
    assert _scan(client).status_code == 502
    assert counted == []


def test_text_search_without_matches_does_not_count(scans):
    client, counted = scans
    assert client.post("/api/identify", json={"query": "zzzz"}).status_code == 200
    assert counted == []


def test_counter_failure_does_not_lose_the_result(scans, monkeypatch):
    client, _ = scans
    _reads(monkeypatch, "Pikachu")

    def boom(*a):
        raise RuntimeError("db down")
    monkeypatch.setattr(app_module.db, "increment_scan_count", boom)
    assert _scan(client).status_code == 200


def test_photo_scan_reports_each_stage(scans, monkeypatch):
    client, _ = scans
    _reads(monkeypatch, "Pikachu")
    timings = _scan(client).json()["timings_ms"]
    assert {"upload", "ai_read", "lookup", "broad_search", "ebay", "total"} <= set(timings)


def test_timer_records_failed_stage_and_logs(caplog):
    timer = ScanTimer("photo")
    with pytest.raises(ValueError):
        with timer.stage("ai_read"):
            raise ValueError
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        timings = timer.finish(results=0)
    assert "ai_read" in timings and "total" in timings
    assert "scan-timing photo ai_read=" in caplog.text


def test_benchmark_ranks_by_number_set_and_language():
    from card_lookup import CardLookupResult
    from scan_benchmark import rank_of

    def card(number, set_name, language="english"):
        return CardLookupResult(name="Umbreon", set_name=set_name, card_number=number, image_url=None,
                                image_url_large=None, rarity=None, market_price=None, tcg_id=None,
                                language=language)
    case = {"language": "english", "card_number": "059", "set_names": ["Prismatic Evolutions"]}
    right = card("59", "Prismatic Evolutions")
    assert rank_of(case, [card("59", "Other"), right]) == 2
    assert rank_of(case, [card("59", "Prismatic Evolutions", "japanese")]) is None

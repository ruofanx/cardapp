"""Regression coverage for TAG/ACE grading: matching, pricing, UI, logos."""
from __future__ import annotations

import asyncio
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import app as app_module
import db as sqlite_db
import pricecharting_lookup as pcl
import refresh_job
from auth import get_current_account, get_current_profile
from pricing_engine import (
    CardIdentity,
    CardQuery,
    build_ebay_query_string,
    is_relevant_title,
    title_looks_graded,
    title_mentions_grader,
)

WEBAPP = Path(__file__).resolve().parents[1]
FRONTEND = WEBAPP / "frontend" / "src" / "screens"
LOGO_DIRS = [
    WEBAPP / "frontend" / "public" / "grading-logos",
    WEBAPP / "static" / "dist" / "grading-logos",
]

UI_GRADES = {
    "PSA": [10, 9, 8, 7, 6, 5],
    "CGC": [10.5, 10, 9.5, 9, 8.5, 8, 7],
    "BGS": [10.5, 10, 9.5, 9, 8.5, 8],
    "TAG": [10.5, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1],
    "ACE": [10, 9, 8, 7, 6, 5, 4, 3, 2, 1],
}


def _identity(**kwargs):
    fields = dict(name="Charizard", set_name="Promo", card_number="SM230", language="english")
    fields.update(kwargs)
    return CardIdentity(**fields)


def test_tag_team_and_ace_spec_do_not_match_grader_queries():
    tag_q = CardQuery(card=_identity(), is_graded=True, grade_company="TAG", grade=10)
    ace_q = CardQuery(
        card=_identity(name="Pikachu", card_number="109"),
        is_graded=True, grade_company="ACE", grade=10,
    )
    assert is_relevant_title("ACE 10 Charizard & Braixen GX TAG TEAM SM230", tag_q) is False
    assert is_relevant_title("PSA 10 Charizard Tag Team SM230", tag_q) is False
    assert is_relevant_title("TAG 10 Charizard SM230", tag_q) is True
    assert is_relevant_title("Pikachu ACE SPEC 109 PSA 10", ace_q) is False
    assert is_relevant_title("ACE 10 Pikachu 109", ace_q) is True
    assert title_mentions_grader("space 10 Charizard", "ACE") is False


def test_raw_filter_drops_two_digit_tag_and_ace_slabs():
    assert title_looks_graded("TAG 10 Pikachu Japanese 025") is True
    assert title_looks_graded("TAG 10.5 Pikachu") is True
    assert title_looks_graded("ACE 10 Pikachu") is True
    assert title_looks_graded("ACE 9 Pikachu") is True
    assert title_looks_graded("PSA10 Pikachu") is True
    raw_q = CardQuery(card=_identity(name="Pikachu", card_number="25"), is_graded=False, condition="NM")
    assert is_relevant_title("TAG 10 Pikachu 25", raw_q) is False
    assert is_relevant_title("ACE 10 Pikachu 25", raw_q) is False
    # Card phrases stay eligible for raw pricing.
    assert title_looks_graded("Charizard Tag Team SM230") is False
    assert title_looks_graded("Pikachu ACE SPEC 25") is False
    team_q = CardQuery(card=_identity(), is_graded=False, condition="NM")
    assert is_relevant_title("Charizard Tag Team SM230", team_q) is True


def test_raw_ebay_query_excludes_tag_ace_and_sgc():
    q = CardQuery(card=_identity(name="Pikachu", set_name="Base", card_number="58"),
                  is_graded=False, condition="NM")
    text = build_ebay_query_string(q)
    for token in ("-TAG", "-ACE", "-SGC", "-PSA"):
        assert token in text


def test_ui_grades_have_pricecharting_row_or_multiplier():
    for grader, grades in UI_GRADES.items():
        for grade in grades:
            pc = pcl.GRADE_TO_PC_ROW.get((grader, float(grade)))
            mult = app_module._pick_multiplier(grader, grade, "Obsidian Flames", None)
            assert pc or (mult is not None and mult > 0), f"no price path for {grader} {grade}"


def test_detail_ui_guards_unknown_graders_and_scan_allows_pristine():
    detail = (FRONTEND / "Detail.jsx").read_text()
    scan = (FRONTEND / "Scan.jsx").read_text()
    browse = (FRONTEND / "Browse.jsx").read_text()
    assert "function gradeOptionsFor" in detail
    assert "GRADE_OPTIONS[grader].map" not in detail
    assert "gradeOptionsFor(grader).map" in detail
    assert "TAG: [10.5, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1]" in detail
    assert "ACE: [10, 9, 8, 7, 6, 5, 4, 3, 2, 1]" in detail
    assert "9.5" not in detail.split("TAG:")[1].split("ACE:")[0]
    assert "max={grader === 'TAG' || grader === 'CGC' || grader === 'BGS' ? '10.5' : '10'}" in scan
    assert "TAG: 1" in browse and "ACE: 1" in browse


def test_tag_ace_logos_exist_and_are_valid_svg():
    for directory in LOGO_DIRS:
        for name in ("tag.svg", "ace.svg"):
            path = directory / name
            assert path.is_file(), f"missing {path}"
            root = ET.parse(path).getroot()
            assert root.tag.endswith("svg")
            text = path.read_text()
            assert name[:3].upper() in text


@pytest.fixture
def api_client(tmp_path, monkeypatch):
    monkeypatch.setattr(sqlite_db, "DB_PATH", tmp_path / "cards.sqlite")
    sqlite_db.init_db()
    fake = {"id": "eval-acct", "email": "eval@example.com", "plan": "pro", "trial_ends_at": None}
    app_module.app.dependency_overrides[get_current_account] = lambda: fake
    app_module.app.dependency_overrides[get_current_profile] = lambda: {
        "id": 1, "name": "Ro", "account": fake,
    }
    monkeypatch.setattr(app_module.db, "profile_ids_for_account", lambda account_id: [1])
    client = TestClient(app_module.app)
    yield client
    app_module.app.dependency_overrides.clear()


def test_grade_company_normalized_to_uppercase_on_write(api_client):
    created = api_client.post("/api/users/1/cards", json={
        "name": "Pikachu",
        "is_graded": True,
        "grade_company": "tag",
        "grade": 10,
    })
    assert created.status_code == 200
    assert created.json()["grade_company"] == "TAG"
    card_id = created.json()["id"]
    patched = api_client.patch(f"/api/cards/{card_id}", json={"grade_company": "ace"})
    assert patched.status_code == 200
    assert patched.json()["grade_company"] == "ACE"


def test_refresh_price_tag10_uses_multiplier_when_pricecharting_misses(api_client, monkeypatch):
    async def no_pc(*_a, **_k):
        return None

    async def baseline(*_a, **_k):
        return SimpleNamespace(nm_price=100.0, baseline_label="test", extra_note=None)

    async def no_ebay(*_a, **_k):
        return None

    import graded_price_resolver as gpr
    monkeypatch.setattr(gpr.pricecharting_lookup, "lookup_graded_price", no_pc)
    monkeypatch.setattr(gpr.raw_price_resolver, "resolve_raw_price", baseline)
    monkeypatch.setattr(gpr.ebay_lookup, "lookup_recent_n_mean", no_ebay)
    monkeypatch.setattr(gpr.ebay_browse_api, "median_relevant_price", no_ebay)

    res = api_client.post("/api/refresh-price", json={
        "name": "Pikachu",
        "set_name": "Obsidian Flames",
        "is_graded": True,
        "grade_company": "TAG",
        "grade": 10,
    })
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["estimated_price"] == 300.0
    assert body["multiplier"] == 3.00


def test_refresh_price_ui_grades_do_not_400(api_client, monkeypatch):
    async def no_pc(*_a, **_k):
        return None

    async def baseline(*_a, **_k):
        return SimpleNamespace(nm_price=50.0, baseline_label="test", extra_note=None)

    async def no_ebay(*_a, **_k):
        return None

    import graded_price_resolver as gpr
    monkeypatch.setattr(gpr.pricecharting_lookup, "lookup_graded_price", no_pc)
    monkeypatch.setattr(gpr.raw_price_resolver, "resolve_raw_price", baseline)
    monkeypatch.setattr(gpr.ebay_lookup, "lookup_recent_n_mean", no_ebay)
    monkeypatch.setattr(gpr.ebay_browse_api, "median_relevant_price", no_ebay)

    for grader, grades in UI_GRADES.items():
        for grade in grades:
            res = api_client.post("/api/refresh-price", json={
                "name": "Pikachu",
                "set_name": "Obsidian Flames",
                "is_graded": True,
                "grade_company": grader,
                "grade": grade,
            })
            assert res.status_code == 200, f"{grader} {grade}: {res.status_code} {res.text}"
            assert res.json()["estimated_price"] > 0


def test_refresh_job_does_not_silently_price_unknown_grade_as_raw(monkeypatch):
    async def no_pc(*_a, **_k):
        return None

    async def baseline(*_a, **_k):
        return SimpleNamespace(nm_price=80.0, baseline_label="test", extra_note=None)

    import graded_price_resolver as gpr
    monkeypatch.setattr(gpr.pricecharting_lookup, "lookup_graded_price", no_pc)
    monkeypatch.setattr(gpr.raw_price_resolver, "resolve_raw_price", baseline)
    monkeypatch.setattr(gpr.ebay_lookup, "lookup_recent_n_mean", no_pc)
    monkeypatch.setattr(gpr.ebay_browse_api, "median_relevant_price", no_pc)

    unknown = SimpleNamespace(
        id=1, product_type="card", is_graded=True, grade_company="TAG", grade=9.5,
        name="Pikachu", set_name="Obsidian Flames", card_number="1",
        language="english", variant=None, condition="NM",
    )
    assert asyncio.run(refresh_job._price_for_card(unknown)) is None

    sgc = SimpleNamespace(
        id=2, product_type="card", is_graded=True, grade_company="SGC", grade=10,
        name="Pikachu", set_name="Obsidian Flames", card_number="1",
        language="english", variant=None, condition="NM",
    )
    price = asyncio.run(refresh_job._price_for_card(sgc))
    assert price == round(80.0 * 3.40, 2)
    assert price != 80.0

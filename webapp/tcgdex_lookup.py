"""
Japanese-card lookup via TCGdex (https://api.tcgdex.net/v2).

Pokemon TCG API (api.pokemontcg.io) is primarily English-side — it carries
JP set metadata but the images and prices come from the EN/TCGplayer side.
For Japanese cards we use TCGdex instead, which has:
  - Authentic JP card images (named with JP characters)
  - Cardmarket pricing in EUR — a reasonable proxy for the JP secondary market
  - Coverage of every modern JP-only set (Pokemon Card 151, White Flare, etc.)

Strategy in lookup_jp_card:
  1. Match the LLM's set_name to a known TCGdex set ID (small mapping table
     for the most common modern sets).
  2. Construct the card ID (set_id + localId) and direct-fetch.
  3. Falls back to TCGdex's name-search if direct lookup fails.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Optional

import httpx

log = logging.getLogger(__name__)

TCGDEX_BASE = "https://api.tcgdex.net/v2/ja"
EUR_TO_USD = 1.10   # rough; refresh occasionally

# Map common LLM-returned JP set names → TCGdex set IDs. Add to this as you
# encounter new sets. Casefold-comparison happens at lookup time.
SET_NAME_ALIASES = {
    "151":                            "SV2a",
    "pokemon card 151":               "SV2a",
    "pokemon 151":                    "SV2a",
    "scarlet & violet 151":           "SV2a",
    "sv: 151":                        "SV2a",
    "ポケモンカード151":              "SV2a",
    "white flare":                    "SV11W",
    "sv: white flare":                "SV11W",
    "sv11w white flare":              "SV11W",
    "black bolt":                     "SV11K",
    "sv: black bolt":                 "SV11K",
    "battle partners":                "SV9",
    "sv: battle partners":            "SV9",
    "terastal festival ex":           "SV8a",
    "sv: terastal festival ex":       "SV8a",
    "shiny treasure ex":              "SV4a",
    "ruler of the black flame":       "SV3",
    "raging surf":                    "SV3a",
    "ancient roar":                   "SV4K",
    "future flash":                   "SV4M",
    "wild force":                     "SV5K",
    "cyber judge":                    "SV5M",
    "mask of change":                 "SV6",
    "stellar miracle":                "SV7",
    "super electric breaker":         "SV8",
    "paradise dragona":               "SV7a",
    # SV10 — "Glory of Team Rocket" (the slab label commonly reads
    # "GLORY/RKT. GANG" or "ROCKET GANG" — handle both forms)
    "glory of team rocket":           "SV10",
    "sv: glory of team rocket":       "SV10",
    "glory of team rocket gang":      "SV10",
    "rocket gang":                    "SV10",
    "ロケット団の栄光":               "SV10",
    "crimson haze":                   "SV5a",
    "sv: crimson haze":               "SV5a",
    "クリムゾンヘイズ":               "SV5a",
    # XY-era sets (2013-2016, JP 1st Edition era)
    "wild blaze":                     "XY2",
    "ワイルドブレイズ":              "XY2",
    "flashfire":                      "XY2",   # EN name for same era
    "rising fist":                    "XY3",
    "ライジングフィスト":             "XY3",
    "phantom gate":                   "XY4",
    "ファントムゲート":               "XY4",
    "collection x":                   "XY1a",
    "コレクションx":                  "XY1a",
    "collection y":                   "XY1b",
    "コレクションy":                  "XY1b",
    # Common alt phrasings the LLM emits for already-mapped sets
    "terastal fes ex":                "SV8a",
    "battle partners ex":             "SV9",
}


@dataclass
class JpCardResult:
    name: str
    set_name: Optional[str]
    set_id: Optional[str]
    card_number: Optional[str]
    image_url: Optional[str]
    image_url_large: Optional[str]
    rarity: Optional[str]
    market_price: Optional[float]   # USD-converted from Cardmarket EUR
    market_currency: str = "USD"
    source: str = "tcgdex"
    language: str = "japanese"

    def to_dict(self):
        return {
            "name": self.name,
            "set_name": self.set_name,
            "set_id": self.set_id,
            "card_number": self.card_number,
            "image_url": self.image_url,
            "image_url_large": self.image_url_large,
            "rarity": self.rarity,
            "market_price": self.market_price,
            "market_currency": self.market_currency,
            "source": self.source,
            "language": self.language,
        }


def _resolve_set_id(set_name: Optional[str]) -> Optional[str]:
    """Map a free-text set name to a TCGdex set ID via alias table."""
    if not set_name:
        return None
    key = set_name.strip().lower()
    if key in SET_NAME_ALIASES:
        return SET_NAME_ALIASES[key]
    # Try stripping common prefixes
    cleaned = re.sub(r"^(sv|s&v|scarlet\s*&\s*violet)[:\s]+", "",
                      key, flags=re.IGNORECASE).strip()
    if cleaned in SET_NAME_ALIASES:
        return SET_NAME_ALIASES[cleaned]
    return None


# Extra set names used only for exact matching (fair value). Kept out of
# SET_NAME_ALIASES so the price and scan paths behave as before -- vintage
# sets there would return the wrong card by number.
EXACT_SET_ALIASES = {
    "terastal festival":            "SV8a",
    "mega dream ex":                "M2a",
    "storm emeralda":               "M6",
    "vmax climax":                  "S8b",
    "vstar universe":               "S12a",
    "vstarユニバース":               "S12a",
    "challenge from the darkness":  "PMCG6",
    "闇からの挑戦":                   "PMCG6",
    "gold, silver, new world":      "neo1",
    "金、銀、新世界へ...":             "neo1",
}

# Vintage Japanese cards print the Pokedex number, not the set position
# (PMCG6-065 is Blaine's Tauros, not the card numbered 65), so a set+number
# hit there also has to match by name.
_DEX_NUMBERED_SET_PREFIXES = ("PMCG", "neo")


def resolve_exact_set_id(set_name: Optional[str]) -> Optional[str]:
    """Like _resolve_set_id, also accepting 'Pokemon Japanese <set>' names."""
    if not set_name:
        return None
    key = re.sub(r"^pokemon\s+japanese\s+", "", set_name.strip().lower())
    return EXACT_SET_ALIASES.get(key) or _resolve_set_id(key)


async def lookup_jp_card_exact(name: str, set_name: Optional[str],
                               card_number: Optional[str]) -> Optional[JpCardResult]:
    """The card with this set AND number, or None. Never falls back to a name
    search: another print of the same Pokemon has a different rarity."""
    set_id = resolve_exact_set_id(set_name)
    local_id = _normalize_local_id(card_number)
    if not set_id or not local_id:
        return None

    async with httpx.AsyncClient(timeout=10.0) as client:
        for lid in dict.fromkeys([local_id, local_id.zfill(3), local_id.lstrip("0") or local_id]):
            try:
                r = await client.get(f"{TCGDEX_BASE}/cards/{set_id}-{lid}")
                if r.status_code != 200 or not r.json().get("id"):
                    continue
            except httpx.HTTPError as e:
                log.warning("tcgdex exact lookup failed for %s-%s: %s", set_id, lid, e)
                continue
            result = _to_result(r.json())
            if set_id.startswith(_DEX_NUMBERED_SET_PREFIXES) and result.name != name.strip():
                return None
            return result
    return None


def _normalize_local_id(num: Optional[str]) -> Optional[str]:
    """TCGdex stores localId as the printed number, often zero-padded.
    For card '171/165' we want '171'. For '025/165' we want '025' (TCGdex
    keeps the leading zeros for some old promo-style numbers; for modern
    cards it's typically un-padded). Try both forms in the caller."""
    if not num:
        return None
    return num.split("/")[0].strip()


def _extract_market_usd(card: dict) -> Optional[float]:
    """Cardmarket pricing object → best representative USD value.

    Pricing keys (when present):
      avg, low, trend, avg1, avg7, avg30  (non-holo)
      avg-holo, low-holo, trend-holo, avg1-holo, avg7-holo, avg30-holo

    For holo/IR/SAR cards, the holo variant is the actual market value.
    Prefer avg-holo > trend-holo > avg30-holo > avg.
    """
    pricing = (card.get("pricing") or {}).get("cardmarket") or {}
    if not pricing:
        return None

    keys_priority = ["avg-holo", "trend-holo", "avg30-holo", "avg7-holo",
                     "avg", "trend", "avg30", "avg7"]
    for k in keys_priority:
        v = pricing.get(k)
        if v and v > 0:
            return round(float(v) * EUR_TO_USD, 2)
    return None


def _to_result(card: dict) -> JpCardResult:
    set_obj = card.get("set") or {}
    set_id = set_obj.get("id")
    local_id = card.get("localId")
    image_base = card.get("image")  # e.g. https://assets.tcgdex.net/ja/SV/SV2a/171
    image_small = f"{image_base}/low.webp" if image_base else None
    image_large = f"{image_base}/high.webp" if image_base else None
    return JpCardResult(
        name=card.get("name") or "",
        set_name=set_obj.get("name"),
        set_id=set_id,
        card_number=local_id,
        image_url=image_small,
        image_url_large=image_large,
        rarity=card.get("rarity"),
        market_price=_extract_market_usd(card),
    )


def pick_name_search_hit(items: list[dict]) -> dict:
    """Choose one TCGdex name-search row. SV sets beat older sets; within a
    group the highest id (most recent lexical set id) wins."""
    def rank(card: dict) -> tuple:
        cid = card.get("id") or ""
        modern = 0 if cid.upper().startswith("SV") else 1
        return (modern, cid)

    ordered = sorted(items, key=rank)
    # Among the best group (modern==0 if any SV exists), take the highest id.
    best_group = rank(ordered[0])[0]
    group = [c for c in ordered if rank(c)[0] == best_group]
    group.sort(key=lambda c: c.get("id") or "", reverse=True)
    return group[0]


async def lookup_jp_card(name: str, set_name: Optional[str] = None,
                          card_number: Optional[str] = None) -> Optional[JpCardResult]:
    """Best-effort lookup against TCGdex for a Japanese card.

    Returns None if neither the alias-mapped set ID nor any name-search
    fallback yielded a confident match.
    """
    set_id = _resolve_set_id(set_name)
    local_id = _normalize_local_id(card_number)

    async with httpx.AsyncClient(timeout=10.0) as client:
        # 1. Direct lookup if we have both set_id and number
        if set_id and local_id:
            for candidate_id in [f"{set_id}-{local_id}", f"{set_id}-{local_id.lstrip('0') or local_id}"]:
                try:
                    r = await client.get(f"{TCGDEX_BASE}/cards/{candidate_id}")
                    if r.status_code == 200:
                        data = r.json()
                        if data.get("id"):
                            return _to_result(data)
                except httpx.HTTPError as e:
                    log.warning("tcgdex direct lookup failed for %s: %s", candidate_id, e)

        # 2. Fallback: name search (limited coverage on older cards)
        try:
            r = await client.get(f"{TCGDEX_BASE}/cards", params={"name": name.strip()})
            if r.status_code == 200:
                items = r.json()
                if isinstance(items, list) and items:
                    # Prefer a modern SV card, and among those the highest set id.
                    # reverse=True on (0 if SV else 1, id) put the oldest non-SV
                    # card first, so a name search cached the wrong rarity.
                    picked = pick_name_search_hit(items)
                    # Fetch detail for the top candidate (search results are summary-only)
                    detail_r = await client.get(f"{TCGDEX_BASE}/cards/{picked['id']}")
                    if detail_r.status_code == 200:
                        return _to_result(detail_r.json())
        except httpx.HTTPError as e:
            log.warning("tcgdex name search failed: %s", e)

    return None


async def search_jp_candidates(name: str, limit: int = 15) -> list[JpCardResult]:
    """Search TCGdex JP by name, return up to `limit` full results.

    Used by the backend /api/cards/search/jp route so JP widening results
    pass through _attach_live_prices instead of being fetched client-side.
    """
    import asyncio

    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            r = await client.get(f"{TCGDEX_BASE}/cards",
                                  params={"name": name.strip()})
            if r.status_code != 200:
                return []
            items = r.json()
            if not isinstance(items, list) or not items:
                return []

            detail_tasks = [
                client.get(f"{TCGDEX_BASE}/cards/{thin['id']}")
                for thin in items[:limit]
                if thin.get("id")
            ]
            responses = await asyncio.gather(*detail_tasks, return_exceptions=True)
            results = []
            for resp in responses:
                if isinstance(resp, Exception):
                    continue
                if resp.status_code == 200:
                    data = resp.json()
                    if data.get("name"):
                        results.append(_to_result(data))
            return results
        except httpx.HTTPError as e:
            log.warning("tcgdex jp search_jp_candidates failed for %r: %s", name, e)
            return []

"""Graded-card market price: exact grader + grade comps only.

Order:
  1. PriceCharting row for this grader/grade
  2. eBay Browse active listings filtered to Graded + this grader/grade
  3. eBay sold listings whose titles match this grader/grade
  4. Raw NM baseline × grade multiplier, labeled as an estimate

Raw / ungraded sales are never returned as the graded price.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Optional

import ebay_browse_api
import ebay_lookup
import pricecharting_lookup
import raw_price_resolver

log = logging.getLogger(__name__)


@dataclass
class GradedPriceResult:
    price_usd: float
    source: str
    note: Optional[str] = None
    pricecharting_url: Optional[str] = None
    ebay_sold_url: Optional[str] = None
    sales: list = field(default_factory=list)
    sample_size: int = 0
    query: Optional[str] = None
    multiplier: Optional[float] = None
    nm_baseline_usd: Optional[float] = None
    estimated: bool = False


async def resolve_graded_price(
    name: str,
    set_name: str,
    card_number: str,
    language: str,
    grade_company: str,
    grade: float,
    variant: Optional[str] = None,
    *,
    allow_multiplier: bool = True,
) -> Optional[GradedPriceResult]:
    company = (grade_company or "").strip().upper()
    grade_f = float(grade)

    try:
        pc = await pricecharting_lookup.lookup_graded_price(
            name, set_name or "", card_number or "",
            language, company, grade_f, variant=variant,
        )
    except Exception as e:
        log.warning("PriceCharting graded lookup error: %s", e)
        pc = None
    if pc and pc.price_usd is not None:
        cached = "cached" if pc.cached else "live"
        return GradedPriceResult(
            price_usd=round(float(pc.price_usd), 2),
            source=f"{company} {grade_f:g} from PriceCharting ({pc.grade_label}, {cached})",
            note=("Live graded market price for this grader and grade. "
                  "Raw / ungraded sales are not used."),
            pricecharting_url=pc.url,
        )

    try:
        browse = await ebay_browse_api.median_relevant_price(
            name, set_name, card_number,
            language=language or "english",
            grade_company=company,
            grade=grade_f,
            variant=variant,
            min_samples=1,
        )
    except Exception as e:
        log.warning("eBay Browse graded lookup failed: %s", e)
        browse = None
    if browse and browse.get("median_usd"):
        n = int(browse.get("sample_size") or 0)
        label = f"{company} {grade_f:g}"
        return GradedPriceResult(
            price_usd=round(float(browse["median_usd"]), 2),
            source=(f"{label} eBay Browse median (graded active listings, "
                    f"n={n} of {browse.get('raw_sample_size')})"),
            note=(f"Median of {n} active {label} listings "
                  f"(query: {browse.get('query')!r}). Active listings, not "
                  f"completed sales."
                  + (" Low confidence: fewer than 3 exact matches." if n < 3 else "")),
            sales=[{
                "title": getattr(it, "title", None) or (it.get("title") if isinstance(it, dict) else None),
                "price": getattr(it, "price_usd", None) if not isinstance(it, dict) else it.get("price_usd"),
                "url": getattr(it, "item_url", None) if not isinstance(it, dict) else it.get("item_url"),
            } for it in (browse.get("items") or [])],
            sample_size=n,
            query=browse.get("query"),
        )

    try:
        sold = await ebay_lookup.lookup_recent_n_mean(
            name=name,
            set_name=set_name or "",
            card_number=card_number or "",
            language=language or "english",
            condition="NM",
            is_graded=True,
            grade_company=company,
            grade=grade_f,
            variant=variant,
            n=5,
            period_days=90,
        )
    except Exception as e:
        log.warning("eBay sold graded lookup failed: %s", e)
        sold = None
    if sold and sold.sample_size >= 1 and sold.mean_usd:
        return GradedPriceResult(
            price_usd=round(float(sold.mean_usd), 2),
            source=(f"eBay sold mean · {company} {grade_f:g} · "
                    f"n={sold.sample_size}"),
            note=(f"Mean of {sold.sample_size} recent eBay sold listings "
                  f"matched to {company} {grade_f:g}."),
            ebay_sold_url=sold.sold_url,
            sales=sold.sales or [],
            sample_size=sold.sample_size,
        )

    if not allow_multiplier:
        return None

    raw = await raw_price_resolver.resolve_raw_price(
        name, set_name or "", card_number or "",
        language=language or "english", variant=variant,
    )
    if raw.nm_price is None:
        return None
    from app import _pick_multiplier, _is_vintage_card
    mult = _pick_multiplier(company, grade_f, set_name, variant)
    if mult is None:
        return None
    era = "vintage" if _is_vintage_card(set_name, variant) else "modern"
    price = round(float(raw.nm_price) * mult, 2)
    return GradedPriceResult(
        price_usd=price,
        source=(f"{company} {grade_f:g} estimate ({mult:.2f}× NM "
                f"${raw.nm_price:.2f} from {raw.baseline_label}, {era} multiplier)"),
        note=("No exact graded comps found. Estimate uses the raw NM baseline "
              "times the grade multiplier; the NM price itself is not the graded price."),
        multiplier=mult,
        nm_baseline_usd=raw.nm_price,
        estimated=True,
    )

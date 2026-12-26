"""
Daily price refresh job.

At 7:00 AM Central Time, walks every card in every collection and refreshes
its current_market_price by re-running the same logic /api/refresh-price uses
(PriceCharting for graded; raw_price_resolver's catalogue baseline +
PriceCharting sold-comp blend for raw). Updates last_priced_at on success.

Also registers a weekly job (Sunday 6am CT) that refreshes price_history from
PriceCharting's chart data via price_history_refresh.refresh_all().

The scheduler runs in-process via APScheduler — fine for a personal/family
deployment where uvicorn stays up. If the server is down at 7am, it'll just
miss that day; next start triggers `_run_now_if_overdue` so a long-down server
catches up on its first boot of the day.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

try:
    import db_postgres as db
except Exception:
    import db  # local SQLite fallback, same as app.py
import pricecharting_lookup
import raw_price_resolver
import price_history_refresh
import pricing_model.jobs as pricing_model_jobs

log = logging.getLogger(__name__)

# 7am Central. APScheduler accepts pytz/zoneinfo identifiers.
DAILY_HOUR_LOCAL = 7
DAILY_TIMEZONE = "America/Chicago"

# Per-card delay so we don't hammer Pokemon TCG API / PriceCharting.
PER_CARD_SLEEP_SEC = 1.5


async def refresh_all_cards() -> dict:
    """Iterate every card across every user, update current_market_price.

    Returns a small summary dict that callers can log / surface in /api/health.
    """
    started = time.perf_counter()
    updated = 0
    skipped = 0
    failures = 0

    users = db.list_users()
    log.info("Daily price refresh: %d user(s)", len(users))

    for user in users:
        cards = db.list_cards(user.id)
        for card in cards:
            try:
                price = await _price_for_card(card)
                if price is not None:
                    db.update_market_price(card.id, price)
                    updated += 1
                else:
                    skipped += 1
            except Exception as e:
                log.warning("refresh failed for card %s (%s): %s",
                            card.id, card.name, e)
                failures += 1
            await asyncio.sleep(PER_CARD_SLEEP_SEC)

    elapsed = time.perf_counter() - started
    summary = {
        "updated": updated, "skipped": skipped, "failures": failures,
        "elapsed_sec": round(elapsed, 1),
        "ran_at": datetime.now(timezone.utc).isoformat(),
    }
    log.info("Daily price refresh done: %s", summary)
    mark_job_ran("daily_price_refresh")
    return summary


async def _price_for_card(card: db.Card) -> float | None:
    """Same routing as /api/refresh-price, simplified for batch use."""
    # Sealed products (ETB, booster pack/box, ...) have their own pricing path
    # in app._refresh_sealed_price; pricing them as single cards yields junk.
    if getattr(card, "product_type", "card") != "card":
        return None

    # Graded → PriceCharting first
    if card.is_graded and card.grade_company and card.grade is not None:
        try:
            pc = await pricecharting_lookup.lookup_graded_price(
                card.name, card.set_name or "", card.card_number or "",
                card.language, card.grade_company, float(card.grade),
                variant=card.variant,
            )
            if pc and pc.price_usd is not None:
                return float(pc.price_usd)
        except Exception as e:
            log.warning("PriceCharting failed for card %s: %s", card.id, e)
        # Fall through to multiplier estimate

    # Baseline + PriceCharting sold-comp blend — same as /api/refresh-price.
    result = await raw_price_resolver.resolve_raw_price(
        card.name, card.set_name or "", card.card_number or "",
        language=card.language, variant=card.variant,
    )
    if result.nm_price is None:
        return None
    nm_price = result.nm_price

    if card.is_graded and card.grade_company and card.grade is not None:
        from app import _pick_multiplier
        mult = _pick_multiplier(
            card.grade_company, float(card.grade),
            card.set_name, card.variant,
        )
        if mult is None:
            log.warning(
                "no graded multiplier for card %s (%s %s); leaving price unchanged",
                card.id, card.grade_company, card.grade,
            )
            return None
        return round(nm_price * mult, 2)

    # Raw — apply condition factor
    from app import RAW_CONDITION_MULTIPLIERS
    mult = RAW_CONDITION_MULTIPLIERS.get((card.condition or "NM").upper(), 1.0)
    return round(nm_price * mult, 2)


# ---------------------------------------------------------------------------
# Scheduler boot
# ---------------------------------------------------------------------------

_scheduler: AsyncIOScheduler | None = None


def start_scheduler():
    """Boot the AsyncIOScheduler. Idempotent — safe to call multiple times."""
    global _scheduler
    if _scheduler is not None:
        return _scheduler
    _scheduler = AsyncIOScheduler()
    _scheduler.add_job(
        refresh_all_cards,
        CronTrigger(hour=DAILY_HOUR_LOCAL, minute=0, timezone=DAILY_TIMEZONE),
        id="daily_price_refresh",
        name="Daily price refresh (7am CT)",
        replace_existing=True,
        misfire_grace_time=60 * 60,   # 1 hour grace after server downtime
    )
    _scheduler.add_job(
        price_history_refresh.refresh_all,
        CronTrigger(day_of_week="sun", hour=6, minute=0, timezone=DAILY_TIMEZONE),
        kwargs={"min_days": 70},
        id="weekly_price_history_refresh",
        name="Weekly price-history refresh (Sun 6am CT)",
        replace_existing=True,
        misfire_grace_time=6 * 60 * 60,   # 6 hour grace
    )
    _scheduler.add_job(
        pricing_model_jobs.monthly_refit,
        CronTrigger(day="1", hour=5, minute=0, timezone=DAILY_TIMEZONE),
        id="monthly_pricing_model_refit",
        name="Monthly pricing-model corpus refresh + refit (1st @ 5am CT)",
        replace_existing=True,
        misfire_grace_time=24 * 60 * 60,   # 1 day grace
    )
    _scheduler.start()
    _schedule_catch_up()
    log.info("Scheduler started: daily price refresh @ %02d:00 %s, "
             "weekly price-history refresh Sun 06:00 %s, "
             "monthly pricing-model refit 1st @ 05:00 %s",
             DAILY_HOUR_LOCAL, DAILY_TIMEZONE, DAILY_TIMEZONE, DAILY_TIMEZONE)
    return _scheduler


def _job_db():
    """Persistent last-run timestamps live in Postgres. Local SQLite reloads
    would otherwise treat every process start as a missed day."""
    if not os.environ.get("DATABASE_URL"):
        return None
    import db_postgres
    return db_postgres


def _ensure_job_table(pg) -> None:
    with pg.connect() as conn:
        cur = conn.cursor()
        cur.execute(
            """CREATE TABLE IF NOT EXISTS job_runs (
                job_id TEXT PRIMARY KEY,
                ran_at TIMESTAMPTZ NOT NULL
            )"""
        )


def mark_job_ran(job_id: str) -> None:
    pg = _job_db()
    if pg is None:
        return
    try:
        _ensure_job_table(pg)
        with pg.connect() as conn:
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO job_runs (job_id, ran_at) VALUES (%s, NOW()) "
                "ON CONFLICT (job_id) DO UPDATE SET ran_at = EXCLUDED.ran_at",
                (job_id,),
            )
    except Exception as e:
        log.warning("could not record job run %s: %s", job_id, e)


def last_job_run(job_id: str) -> datetime | None:
    pg = _job_db()
    if pg is None:
        return None
    try:
        _ensure_job_table(pg)
        with pg.connect() as conn:
            cur = conn.cursor()
            cur.execute("SELECT ran_at FROM job_runs WHERE job_id = %s", (job_id,))
            row = cur.fetchone()
    except Exception as e:
        log.warning("could not read job run %s: %s", job_id, e)
        return None
    if not row or row["ran_at"] is None:
        return None
    ran = row["ran_at"]
    return ran if ran.tzinfo else ran.replace(tzinfo=timezone.utc)


def _last_daily_slot(now: datetime, hour: int) -> datetime:
    slot = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    if slot > now:
        slot -= timedelta(days=1)
    return slot


def _last_weekly_slot(now: datetime, hour: int, weekday: int) -> datetime:
    delta = (now.weekday() - weekday) % 7
    slot = (now - timedelta(days=delta)).replace(hour=hour, minute=0, second=0, microsecond=0)
    if slot > now:
        slot -= timedelta(days=7)
    return slot


def _last_monthly_slot(now: datetime, hour: int, day: int) -> datetime:
    slot = now.replace(day=day, hour=hour, minute=0, second=0, microsecond=0)
    if slot > now:
        # previous month
        first = now.replace(day=1, hour=hour, minute=0, second=0, microsecond=0)
        slot = (first - timedelta(days=1)).replace(day=day, hour=hour, minute=0, second=0, microsecond=0)
    return slot


def job_is_overdue(job_id: str, slot: datetime) -> bool:
    ran = last_job_run(job_id)
    if ran is None:
        return True
    return ran.astimezone(slot.tzinfo) < slot


async def _catch_up() -> None:
    """Run a scheduled job if this process was down when it was due.

    APScheduler's misfire window only covers a scheduler that was already
    running. A Railway restart computes the next cron as the following day
    and would otherwise skip the one that was missed.
    """
    now = datetime.now(ZoneInfo(DAILY_TIMEZONE))
    plan = (
        ("daily_price_refresh", _last_daily_slot(now, DAILY_HOUR_LOCAL), refresh_all_cards, {}),
        ("weekly_price_history_refresh", _last_weekly_slot(now, 6, 6),
         price_history_refresh.refresh_all, {"min_days": 70}),
        ("monthly_pricing_model_refit", _last_monthly_slot(now, 5, 1),
         pricing_model_jobs.monthly_refit, {}),
    )
    for job_id, slot, func, kwargs in plan:
        if not job_is_overdue(job_id, slot):
            continue
        log.info("Catch-up: %s was due at %s", job_id, slot.isoformat())
        try:
            await func(**kwargs)
        except Exception as e:
            log.warning("Catch-up %s failed: %s", job_id, e)


def _schedule_catch_up() -> None:
    if _job_db() is None:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        log.info("No running loop; skipped scheduler catch-up")
        return
    loop.create_task(_catch_up())


def shutdown_scheduler():
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None

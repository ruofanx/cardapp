"""Measure how fast and how accurately the scanner finds cards.

Run from webapp/. Calls the real card services, so results vary with them.

    python3 scan_benchmark.py                      # the 30 typed searches
    python3 scan_benchmark.py --photos a.heic ...  # time photo reads as well

Typed searches cover the server's /api/cards/search only. The app also runs
its own Japanese/Chinese searches in the browser, which aren't measured here.
Photo reads use your GOOGLE_API_KEY / ANTHROPIC_API_KEY quota and bypass the
saved-answer cache. Nothing is written to the app's database.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import tempfile
import time
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

CASES = Path(__file__).parent / "tests" / "fixtures" / "scan_cases.json"


def _number(value: Optional[str]) -> str:
    return (value or "").split("/")[0].strip().lower().lstrip("0")


def rank_of(case: dict, results: list) -> Optional[int]:
    """1-based position of the expected card, or None when it's absent."""
    sets = {s.lower() for s in case["set_names"]}
    for i, r in enumerate(results, 1):
        if (r.language == case["language"]
                and _number(r.card_number) == _number(case["card_number"])
                and (r.set_name or "").lower() in sets):
            return i
    return None


async def run_typed(cases: list[dict]) -> None:
    import card_lookup

    rows = []
    for case in cases:
        t0 = time.perf_counter()
        results = await card_lookup.search_cards(case["query"], limit=20)
        secs = time.perf_counter() - t0
        rank = rank_of(case, results)
        rows.append((secs, rank))
        print(f"{secs:5.2f}s  rank={rank or '-':<3} results={len(results):<3} "
              f"[{case['kind']}] {case['query']}", flush=True)
    times = sorted(s for s, _ in rows)
    n = len(rows)
    print(f"\nTyped: {n} searches, median {statistics.median(times):.2f}s, slowest {times[-1]:.2f}s")
    print(f"  first: {sum(r == 1 for _, r in rows)}/{n}   "
          f"top 6: {sum(bool(r and r <= 6) for _, r in rows)}/{n}   "
          f"missing: {sum(r is None for _, r in rows)}/{n}")


def run_photos(paths: list[str]) -> None:
    import ocr_engine

    with tempfile.TemporaryDirectory() as tmp:
        for i, path in enumerate(paths):
            cache = ocr_engine.IdentifyCache(Path(tmp) / f"{i}.sqlite")
            t0 = time.perf_counter()
            try:
                found = ocr_engine.identify_card(path, cache=cache).identity
                label = f"{found.name} · {found.card_number} · {found.set_name} · {found.language}"
            except Exception as e:
                label = f"failed: {type(e).__name__}"
            size = Path(path).stat().st_size / 1e6
            print(f"{time.perf_counter() - t0:5.2f}s  {size:.1f}MB  {Path(path).name}: {label}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--photos", nargs="+", metavar="FILE", help="time the AI read of these photos instead")
    args = ap.parse_args()
    load_dotenv(Path(__file__).parent.parent / ".env")
    if args.photos:
        run_photos(args.photos)
    else:
        asyncio.run(run_typed(json.loads(CASES.read_text(encoding="utf-8"))))


if __name__ == "__main__":
    main()

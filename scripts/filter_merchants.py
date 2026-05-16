#!/usr/bin/env python3
"""
filter_merchants.py

Reads hk_merchants_full.json and produces two cleaned outputs:

  hk_merchants_deduped.json   — full list with noise removed and chain variants merged
  hk_merchants_popular.json   — top N chains per category (default N=100), sorted by
                                 location count (most locations = most popular)
  hk_merchants_popular.csv    — same as CSV

What "deduplication" means here:
  - Remove noise entries (NO RECORD, unnamed, generic labels)
  - Merge name variants of the same chain (McDonald's / McDonald's Restaurant)
    by normalising the name before grouping
  - Within each (normalised_name, address) pair keep one record
"""

import csv
import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

BASE_DIR   = Path(__file__).parent.parent
PROCESSED  = BASE_DIR / "data" / "processed"

INPUT_FILE  = PROCESSED / "hk_merchants_full.json"
DEDUPED_OUT = PROCESSED / "hk_merchants_deduped.json"
POP_JSON    = PROCESSED / "hk_merchants_popular.json"
POP_CSV     = PROCESSED / "hk_merchants_popular.csv"

TOP_N = 100   # max entries per category in the popular file

# ── Known-chain category overrides ────────────────────────────────────────────
# FEHD licence type is not always a reliable indicator of the consumer-facing
# category (e.g. McDonald's holds a General Restaurant Licence → casual_dining,
# but it's fast food). We override here by normalised name key.
CATEGORY_OVERRIDES: dict[str, str] = {
    # Fast food international
    "mcdonalds":        "fast_food_international",
    "kfc":              "fast_food_international",
    "burgerking":       "fast_food_international",
    "pizzahut":         "fast_food_international",
    "subway":           "fast_food_international",
    "jollibee":         "fast_food_international",
    "popeyes":          "fast_food_international",
    "tacobell":         "fast_food_international",
    # Coffee
    "starbucks":        "coffee_tea",
    "starbuckscoffee":  "coffee_tea",
    "pacificcoffee":    "coffee_tea",
    "luckincoffee":     "coffee_tea",
    "mccafe":           "coffee_tea",
    "gregscoffee":      "coffee_tea",
    "timhortons":       "coffee_tea",
    "% arabica":        "coffee_tea",
    "arabica":          "coffee_tea",
    "bluetokaicoffee":  "coffee_tea",
    "% arabica":        "coffee_tea",
    # Local fast food
    "cafedecoral":      "fast_food_local",
    "fairwood":         "fast_food_local",
    "maximsmx":         "fast_food_local",
    "yoshinoya":        "fast_food_local",
    "ajisen":           "fast_food_local",
    # Supermarkets
    "parknshop":        "supermarket",
    "parkn shop":       "supermarket",
    "wellcome":         "supermarket",
    "citysuper":        "supermarket",
    "aeon":             "supermarket",
    "taste":            "supermarket",
    "marketplace":      "supermarket",
    "threesixty":       "supermarket",
    "kaibofoods":       "supermarket",
    "dondondonki":      "specialty_other",
    # Convenience
    "7eleven":          "convenience_store",
    "circlek":          "convenience_store",
    "vango":            "convenience_store",
    "759store":         "convenience_store",
    "bestmart360":      "convenience_store",
}

# ── Categories we care about for receipt training ─────────────────────────────
# (everything else still passes through to deduped, just excluded from popular)
RECEIPT_CATEGORIES = {
    "casual_dining",
    "fast_food_local",
    "fast_food_international",
    "coffee_tea",
    "dessert_bubble_tea",
    "supermarket",
    "convenience_store",
    "bakery",
    "pharmacy_health_beauty",
    "clothing_fashion",
    "electronics",
    "department_store",
    "jewelry",
    "bookstore",
    "sporting_goods",
    "furniture_home",
    "specialty_food_shop",
    "specialty_other",
}

# ── Noise patterns — entries to discard entirely ───────────────────────────────
NOISE_PATTERNS = re.compile(
    r"^("
    r"no record"
    r"|no record found"
    r"|\(no record\)"
    r"|\(no record found\)"
    r"|n/a"
    r"|nil"
    r"|none"
    r"|unknown"
    r"|unnamed"
    r"|not available"
    r"|---+"
    r"|\s*"
    r")$",
    re.IGNORECASE,
)

# ── Suffixes to strip when building the normalisation key ─────────────────────
# These help merge "McDonald's" with "McDonald's Restaurant" etc.
STRIP_SUFFIXES = re.compile(
    r"\b("
    r"restaurant|restaurants|eatery"
    r"|fast food|fast-food"
    r"|food store|food shop|food court"
    r"|supermarket|superstore|super store"
    r"|convenience store"
    r"|bakery|cake shop|pastry"
    r"|coffee|cafe|café"
    r"|pharmacy|chemist|drugstore"
    r"|company|co\b|limited|ltd\b"
    r"|hong kong|hk\b"
    r"|the dairy farm"
    r")\b",
    re.IGNORECASE,
)

# ── Corporate / B2B names that are not consumer-facing stores ─────────────────
# These would never appear on a receipt as a merchant name.
CORPORATE_PATTERNS = re.compile(
    r"\b(holdings|enterprises|international|industries|group|corporation|corp)\b",
    re.IGNORECASE,
)


def normalise_key(name: str) -> str:
    """Return a stable, lowercase, punctuation-and-space-stripped key for grouping variants.

    Strips punctuation, spaces, apostrophes, and common suffixes so that
    'PARK'N SHOP', 'PARKnSHOP', 'PARKNSHOP' all collapse to the same key,
    and '7-ELEVEN' / '7 Eleven' / '7-11' remain distinct only where genuinely different.
    """
    key = name.strip()
    key = unicodedata.normalize("NFKC", key)                    # ＇ → '  etc.
    key = STRIP_SUFFIXES.sub("", key)                           # remove generic suffixes
    key = re.sub(r"[''`]", "", key)                             # drop apostrophes (PARK'N → PARKN)
    key = re.sub(r"[^\w一-鿿]", "", key)              # drop ALL non-alphanumeric (spaces, hyphens, dots)
    key = key.lower()
    return key


def is_noise(name: str) -> bool:
    if not name or not name.strip():
        return True
    if NOISE_PATTERNS.match(name.strip()):
        return True
    # Discard if name is just digits or a single character
    clean = re.sub(r"\s+", "", name)
    if len(clean) <= 1:
        return True
    if clean.isdigit():
        return True
    return False


def is_corporate(name: str) -> bool:
    """Filter out entries that are clearly corporate entities, not retail stores."""
    return bool(CORPORATE_PATTERNS.search(name))


def best_name(variants: list[str]) -> str:
    """Pick the cleanest/shortest non-generic variant as the canonical name."""
    # Prefer shorter names (less likely to include generic suffixes)
    # but not so short they're meaningless
    candidates = sorted(set(variants), key=lambda n: (len(n), n))
    for c in candidates:
        stripped = STRIP_SUFFIXES.sub("", c).strip()
        if len(stripped) >= 2:
            return c
    return candidates[0]


# ── Main ───────────────────────────────────────────────────────────────────────

def main() -> None:
    print("=" * 60)
    print("  ReTouch-training: Merchant Filter")
    print("=" * 60)

    raw = json.loads(INPUT_FILE.read_text(encoding="utf-8"))
    merchants: list[dict] = raw["merchants"]
    print(f"\nInput:  {len(merchants):,} merchants")

    # ── Step 1: remove noise & corporate entries ──────────────────
    clean: list[dict] = []
    dropped_noise    = 0
    dropped_corp     = 0
    dropped_category = 0

    for m in merchants:
        name = m.get("name_en", "") or m.get("name_zh", "")
        if is_noise(name):
            dropped_noise += 1
            continue
        if is_corporate(name):
            dropped_corp += 1
            continue
        # Drop categories we don't care about for receipt training
        if m.get("category") not in RECEIPT_CATEGORIES:
            dropped_category += 1
            continue
        clean.append(m)

    print(f"\n  Dropped {dropped_noise:,} noise entries (NO RECORD etc.)")
    print(f"  Dropped {dropped_corp:,} corporate/B2B entries")
    print(f"  Dropped {dropped_category:,} non-receipt categories")
    print(f"  Remaining: {len(clean):,}")

    # ── Step 2: deduplicate by (normalised_name, address) ─────────
    seen: set[tuple] = set()
    deduped: list[dict] = []
    for m in clean:
        name = m.get("name_en", "") or m.get("name_zh", "")
        key  = (normalise_key(name), m.get("address", "")[:50].lower().strip())
        if key not in seen:
            seen.add(key)
            deduped.append(m)

    print(f"  After dedup (same name+address): {len(deduped):,}")

    # ── Step 3: save full deduped file ────────────────────────────
    DEDUPED_OUT.write_text(
        json.dumps({"total": len(deduped), "merchants": deduped},
                   ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"\n  Saved → {DEDUPED_OUT.name}")

    # ── Step 4: build popular file ────────────────────────────────
    # Group by (category, normalised_name) and count unique locations
    # Then pick the top N per category by location count.

    # group: (category, norm_key) → list of records
    # Apply category overrides for well-known chains before grouping.
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for m in deduped:
        name     = m.get("name_en", "") or m.get("name_zh", "")
        norm     = normalise_key(name)
        category = CATEGORY_OVERRIDES.get(norm, m["category"])
        key      = (category, norm)
        groups[key].append({**m, "category": category})

    # Build chain-level summary rows
    chain_rows: list[dict] = []
    for (category, norm_key), records in groups.items():
        if not norm_key:
            continue

        en_names = [r["name_en"] for r in records if r.get("name_en")]
        zh_names = [r["name_zh"] for r in records if r.get("name_zh")]
        districts = sorted({r["district"] for r in records if r.get("district")})

        chain_rows.append({
            "name_en":        best_name(en_names) if en_names else "",
            "name_zh":        best_name(zh_names) if zh_names else "",
            "category":       category,
            "location_count": len(records),
            "districts":      ", ".join(districts[:8]),  # cap for readability
            "sample_address": records[0].get("address", ""),
            "source":         records[0].get("source", ""),
        })

    # Sort within each category by location count (most popular first)
    by_category: dict[str, list[dict]] = defaultdict(list)
    for row in chain_rows:
        by_category[row["category"]].append(row)

    popular: list[dict] = []
    print(f"\n  Top {TOP_N} per category:")
    print(f"  {'Category':<30} {'Unique chains':>14} {'→ kept':>8}")
    print(f"  {'-'*30} {'-'*14} {'-'*8}")

    for cat in sorted(by_category):
        chains = sorted(by_category[cat], key=lambda r: r["location_count"], reverse=True)
        kept   = chains[:TOP_N]
        popular.extend(kept)
        print(f"  {cat:<30} {len(chains):>14,} {len(kept):>8,}")

    # ── Step 5: save popular files ────────────────────────────────
    POP_JSON.write_text(
        json.dumps({"total": len(popular), "merchants": popular},
                   ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    fields = ["name_en", "name_zh", "category", "location_count",
              "districts", "sample_address", "source"]
    with open(POP_CSV, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(popular)

    print(f"\n  Saved → {POP_JSON.name}  ({len(popular):,} unique chains)")
    print(f"  Saved → {POP_CSV.name}")
    print("\nDone.")


if __name__ == "__main__":
    main()

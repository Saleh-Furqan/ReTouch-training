#!/usr/bin/env python3
"""
fetch_receipt_images.py

Downloads receipt images for each top HK merchant via Bing Image Search.
No API key required.

Output: research/receipt_images/{category}/{merchant_slug}/001.jpg ...
        (tracked in git — not in gitignored data/raw/)

Usage:
  python scripts/fetch_receipt_images.py                    # all categories
  python scripts/fetch_receipt_images.py --category coffee_tea
  python scripts/fetch_receipt_images.py --merchant starbucks
"""

import argparse
import json
import re
import time
from pathlib import Path

from icrawler.builtin import BingImageCrawler

BASE_DIR = Path(__file__).parent.parent
POPULAR  = BASE_DIR / "data" / "processed" / "hk_merchants_popular.json"
OUT_DIR  = BASE_DIR / "research" / "receipt_images"

TOP_N_PER_CATEGORY  = 3
IMAGES_PER_MERCHANT = 10

PRIORITY_CATEGORIES = [
    "fast_food_international",
    "fast_food_local",
    "coffee_tea",
    "casual_dining",
    "supermarket",
    "convenience_store",
    "bakery",
    "pharmacy_health_beauty",
    "clothing_fashion",
    "electronics",
    "department_store",
    "dessert_bubble_tea",
    "sporting_goods",
    "jewelry",
    "bookstore",
]

ZH_SUPPLEMENT: dict[str, str] = {
    "MCDONALD'S":   "麥當勞",
    "KFC":          "肯德基",
    "PIZZA HUT":    "必勝客",
    "JOLLIBEE":     "快樂蜂",
    "SUBWAY":       "賽百味",
    "Fairwood":     "大快活",
    "YOSHINOYA":    "吉野家",
    "Starbucks":    "星巴克",
    "Pacific Coffee": "太平洋咖啡",
    "Luckin Coffee":  "瑞幸咖啡",
    "CAFE DE CORAL":  "大家樂",
    "GENKI SUSHI":  "元氣壽司",
    "WELLCOME":     "惠康",
    "PARKNSHOP":    "百佳",
    "7 Eleven":     "7仔",
    "Circle K":     "OK便利店",
    "759 Store":    "759阿信屋",
    "Best Mart 360": "佐鄰佐里",
    "Mannings":     "萬寧",
    "Watsons":      "屈臣氏",
    "Sasa":         "莎莎",
    "UNIQLO":       "優衣庫",
    "MUJI":         "無印良品",
    "Baleno":       "班尼路",
    "Häagen-Dazs":  "哈根達斯",
    "Arome Bakery": "香港麵包",
    "Saint Honore Cake Shop": "聖安娜餅屋",
    "Maxim's Cakes": "美心西餅",
    "Decathlon":    "迪卡儂",
    "Fortress":     "豐澤",
    "Chow Tai Fook": "周大福",
    "Chow Sang Sang": "周生生",
    "Lane Crawford": "連卡佛",
}


def clean_zh(name_zh: str) -> str:
    if not name_zh:
        return ""
    stripped = name_zh.strip("-— \t")
    if len(stripped) < 2:
        return ""
    return name_zh


def slugify(name: str) -> str:
    return re.sub(r"[^\w]+", "_", name.lower()).strip("_")


def build_query(name_en: str, name_zh: str) -> str:
    zh = clean_zh(name_zh) or ZH_SUPPLEMENT.get(name_en, "")
    parts = [name_en] if name_en else []
    if zh:
        parts.append(zh)
    parts += ["Hong Kong", "receipt", "收據"]
    return " ".join(parts)


def fetch(name_en: str, name_zh: str, out_dir: Path, n: int) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)

    existing = list(out_dir.glob("*.*"))
    if len(existing) >= n:
        print(f"    [skip] {len(existing)} images already downloaded")
        return len(existing)

    query = build_query(name_en, name_zh)
    print(f"    query: {query!r}")

    try:
        crawler = BingImageCrawler(
            storage={"root_dir": str(out_dir)},
            log_level=50,           # suppress icrawler's own logging
        )
        crawler.crawl(keyword=query, max_num=n, min_size=(100, 100))
    except Exception as e:
        print(f"    ERROR: {e}")
        return 0

    saved = len(list(out_dir.glob("*.*")))
    return saved


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--category", help="Only this category")
    parser.add_argument("--merchant", help="Slug substring filter")
    parser.add_argument("--top-n",  type=int, default=TOP_N_PER_CATEGORY)
    parser.add_argument("--images", type=int, default=IMAGES_PER_MERCHANT)
    args = parser.parse_args()

    merchants = json.loads(POPULAR.read_text(encoding="utf-8"))["merchants"]

    by_cat: dict[str, list[dict]] = {}
    for m in merchants:
        cat = m["category"]
        if cat not in PRIORITY_CATEGORIES:
            continue
        if args.category and cat != args.category:
            continue
        by_cat.setdefault(cat, [])
        if len(by_cat[cat]) < args.top_n:
            by_cat[cat].append(m)

    targets = [
        (cat, m)
        for cat in PRIORITY_CATEGORIES
        for m in by_cat.get(cat, [])
    ]
    if args.merchant:
        targets = [(c, m) for c, m in targets
                   if args.merchant.lower() in slugify(m.get("name_en", "") or m.get("name_zh", ""))]

    print("=" * 60)
    print(f"  Fetching receipt images — {len(targets)} merchants")
    print(f"  Output: {OUT_DIR.relative_to(BASE_DIR)}/")
    print("=" * 60)

    total = 0
    for i, (cat, m) in enumerate(targets, 1):
        name_en = m.get("name_en", "") or ""
        name_zh = m.get("name_zh", "") or ZH_SUPPLEMENT.get(name_en, "")
        slug    = slugify(name_en or name_zh)
        out_dir = OUT_DIR / cat / slug

        label = name_en or name_zh
        if name_zh and name_en and clean_zh(name_zh):
            label = f"{name_en} ({name_zh})"

        print(f"\n[{i}/{len(targets)}] {cat} / {label}")
        saved = fetch(name_en, name_zh, out_dir, n=args.images)
        total += saved
        print(f"    {saved} images → {out_dir.relative_to(BASE_DIR)}")
        time.sleep(1)

    print(f"\nDone. {total} total images in {OUT_DIR.relative_to(BASE_DIR)}/")


if __name__ == "__main__":
    main()

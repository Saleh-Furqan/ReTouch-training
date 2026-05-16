#!/usr/bin/env python3
"""
fetch_merchants.py

Downloads all HK merchant data from two free sources:
  1. FEHD government XML files  — every licensed food/restaurant business in HK
  2. OpenStreetMap Overpass API — all tagged shops (clothing, electronics, pharmacy, etc.)

Outputs:
  data/raw/              raw downloaded files (cached — re-run won't re-download)
  data/processed/hk_merchants_full.json
  data/processed/hk_merchants_full.csv
"""

import csv
import json
import time
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

import requests

# ── Paths ──────────────────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).parent.parent
RAW_DIR = BASE_DIR / "data" / "raw"
PROCESSED_DIR = BASE_DIR / "data" / "processed"
RAW_DIR.mkdir(parents=True, exist_ok=True)
PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

# ── FEHD source URLs ───────────────────────────────────────────────────────────
FEHD_SOURCES = {
    "restaurants": (
        "https://www.fehd.gov.hk/english/licensing/license/text/LP_Restaurants_EN.XML",
        "https://www.fehd.gov.hk/tc_chi/licensing/license/text/LP_Restaurants_TC.XML",
    ),
    "other_food": (
        "https://www.fehd.gov.hk/english/licensing/license/text/LP_OtherFood_EN.XML",
        "https://www.fehd.gov.hk/tc_chi/licensing/license/text/LP_OtherFood_TC.XML",
    ),
    "permits": (
        "https://www.fehd.gov.hk/english/licensing/license/text/LP_Permits_EN.XML",
        "https://www.fehd.gov.hk/tc_chi/licensing/license/text/LP_Permits_TC.XML",
    ),
}

# ── FEHD licence/permit type → receipt category ───────────────────────────────
FEHD_TYPE_TO_CATEGORY = {
    # Restaurant licences
    "RL": "casual_dining",         # General Restaurant Licence
    "RR": "fast_food_local",       # Light Refreshment Restaurant (cha chaan teng, fast food)
    "MR": "casual_dining",         # Marine Restaurant
    # Other food licences
    "BL": "bakery",                # Bakery Licence
    "FP": "supermarket",           # Fresh Provision Shop Licence
    "CS": "specialty_food_shop",   # Composite Food Shop Licence
    "FC": "food_factory",          # Food Factory Licence (usually B2B)
    "CC": "canteen",               # Factory Canteen Licence
    "CR": "cold_store",            # Cold Store Licence
    "FF": "frozen_confection",     # Frozen Confection Factory Licence
    "MF": "food_factory",          # Milk Factory Licence
    "SM": "specialty_food_shop",   # Siu Mei & Lo Mei Shop (BBQ meat shops)
    # Permits — IB covers most convenience stores and supermarkets
    "IB": "convenience_store",     # Non-Bottled Drinks Permit
    "IC": "specialty_food_shop",   # Cut Fruit Permit
    "SF": "specialty_food_shop",   # Fish and/or Shellfish Permit
    "IW": "frozen_confection",     # Frozen Confections Permit
    "LF": "specialty_food_shop",   # Leung Fan Permit
    "IM": "specialty_food_shop",   # Milk Permit
    "OR": "casual_dining",         # Oyster to be Eaten Raw Permit
    "VM": "vending_machine",       # Vending Machine Permit
    "SS": "casual_dining",         # Sushi and/or Sashimi Permit
    "CH": "specialty_food_shop",   # Chinese Herb Tea Permit
}

# ── FEHD district codes → names ───────────────────────────────────────────────
FEHD_DISTRICTS = {
    "01": "Central & Western", "02": "Wan Chai",      "03": "Eastern",
    "04": "Southern",          "05": "Yau Tsim Mong", "06": "Sham Shui Po",
    "07": "Kowloon City",      "08": "Wong Tai Sin",  "09": "Kwun Tong",
    "10": "Kwai Tsing",        "11": "Tsuen Wan",     "12": "Tuen Mun",
    "13": "Yuen Long",         "14": "North",         "15": "Tai Po",
    "16": "Sha Tin",           "17": "Sai Kung",      "18": "Islands",
}

# ── OSM tag → receipt category ────────────────────────────────────────────────
OSM_SHOP_TO_CATEGORY = {
    "supermarket": "supermarket",       "convenience": "convenience_store",
    "department_store": "department_store", "mall": "department_store",
    "clothes": "clothing_fashion",      "shoes": "clothing_fashion",
    "fashion": "clothing_fashion",      "tailor": "clothing_fashion",
    "electronics": "electronics",       "mobile_phone": "electronics",
    "computer": "electronics",          "hifi": "electronics",
    "bakery": "bakery",                 "pastry": "bakery",
    "confectionery": "bakery",          "chocolate": "bakery",
    "jewelry": "jewelry",               "jewellery": "jewelry",
    "watches": "jewelry",               "goldsmith": "jewelry",
    "books": "bookstore",               "stationery": "bookstore",
    "newsagent": "bookstore",
    "sports": "sporting_goods",         "outdoor": "sporting_goods",
    "furniture": "furniture_home",      "hardware": "furniture_home",
    "houseware": "furniture_home",      "kitchen": "furniture_home",
    "pharmacy": "pharmacy_health_beauty", "chemist": "pharmacy_health_beauty",
    "cosmetics": "pharmacy_health_beauty", "beauty": "pharmacy_health_beauty",
    "optician": "specialty_other",      "wine": "specialty_other",
    "alcohol": "specialty_other",       "pet": "specialty_other",
    "toys": "specialty_other",          "gift": "specialty_other",
    "florist": "specialty_other",       "art": "specialty_other",
    "variety_store": "specialty_other", "general": "specialty_other",
    "travel_agency": "specialty_other", "laundry": "specialty_other",
    "dry_cleaning": "specialty_other",
}

OSM_AMENITY_TO_CATEGORY = {
    "restaurant": "casual_dining",      "fast_food": "fast_food_local",
    "cafe": "coffee_tea",               "bar": "casual_dining",
    "pub": "casual_dining",             "food_court": "fast_food_local",
    "ice_cream": "dessert_bubble_tea",  "pharmacy": "pharmacy_health_beauty",
}

# HK bounding box (lat_min, lon_min, lat_max, lon_max)
HK_BBOX = "22.15,113.83,22.56,114.44"


# ── Helpers ────────────────────────────────────────────────────────────────────

def download(url: str, dest: Path, label: str) -> bool:
    if dest.exists():
        print(f"  [cache] {dest.name}")
        return True
    print(f"  [fetch] {label} ...", end=" ", flush=True)
    try:
        r = requests.get(url, timeout=60, headers={"User-Agent": "ReTouch-training/1.0"})
        r.raise_for_status()
        dest.write_bytes(r.content)
        print(f"{len(r.content):,} bytes")
        return True
    except Exception as e:
        print(f"FAILED ({e})")
        return False


# ── 1. FEHD parsing ────────────────────────────────────────────────────────────

def parse_fehd_xml(en_path: Path, zh_path: Path, source_key: str) -> list[dict]:
    # Build licno → chinese name lookup from the TC (Traditional Chinese) file
    zh_names: dict[str, str] = {}
    if zh_path.exists():
        try:
            zh_tree = ET.parse(zh_path)
            for lp in zh_tree.getroot().findall(".//LP"):
                licno = lp.findtext("LICNO", "").strip()
                name = lp.findtext("SS", "").strip()
                if licno and name:
                    zh_names[licno] = name
        except ET.ParseError:
            pass  # Chinese file is optional

    records: list[dict] = []
    try:
        en_tree = ET.parse(en_path)
    except ET.ParseError as e:
        print(f"  XML error in {en_path.name}: {e}")
        return records

    for lp in en_tree.getroot().findall(".//LP"):
        type_code = lp.findtext("TYPE", "").strip()
        dist_code = lp.findtext("DIST", "").strip()
        licno     = lp.findtext("LICNO", "").strip()
        name_en   = lp.findtext("SS", "").strip()
        address   = lp.findtext("ADR", "").strip()
        expdate   = lp.findtext("EXPDATE", "").strip()

        if not name_en:
            continue

        records.append({
            "name_en":      name_en,
            "name_zh":      zh_names.get(licno, ""),
            "category":     FEHD_TYPE_TO_CATEGORY.get(type_code, "other"),
            "district":     FEHD_DISTRICTS.get(dist_code, dist_code),
            "address":      address,
            "licence_type": type_code,
            "expiry_date":  expdate,
            "source":       f"fehd_{source_key}",
            "lat":          None,
            "lon":          None,
        })

    return records


# ── 2. OSM fetching ────────────────────────────────────────────────────────────

def fetch_osm(query_name: str, overpass_query: str) -> list[dict]:
    cache = RAW_DIR / f"osm_{query_name}.json"
    if cache.exists():
        print(f"  [cache] osm_{query_name}.json")
        return json.loads(cache.read_text(encoding="utf-8")).get("elements", [])

    print(f"  [fetch] OSM {query_name} (30-90s) ...", end=" ", flush=True)
    try:
        r = requests.post(
            "https://overpass-api.de/api/interpreter",
            data={"data": overpass_query},
            timeout=200,
            headers={"User-Agent": "ReTouch-training/1.0"},
        )
        r.raise_for_status()
        data = r.json()
        cache.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        elements = data.get("elements", [])
        print(f"{len(elements):,} elements")
        time.sleep(3)  # be polite to the public Overpass API
        return elements
    except Exception as e:
        print(f"FAILED ({e})")
        return []


def parse_osm_elements(elements: list[dict]) -> list[dict]:
    records: list[dict] = []
    for el in elements:
        tags = el.get("tags", {})

        name_en = (
            tags.get("name:en")
            or tags.get("brand:en")
            or tags.get("operator:en")
            or tags.get("name")
            or ""
        ).strip()
        name_zh = (
            tags.get("name:zh-Hant")
            or tags.get("name:zh")
            or tags.get("brand:zh-Hant")
            or tags.get("brand:zh")
            or ""
        ).strip()

        if not name_en and not name_zh:
            continue

        shop_type    = tags.get("shop", "")
        amenity_type = tags.get("amenity", "")

        if shop_type:
            category = OSM_SHOP_TO_CATEGORY.get(shop_type, "specialty_other")
        elif amenity_type:
            category = OSM_AMENITY_TO_CATEGORY.get(amenity_type, "other")
        else:
            continue

        address = " ".join(filter(None, [
            tags.get("addr:housenumber", ""),
            tags.get("addr:street", ""),
            tags.get("addr:city", ""),
        ])).strip()

        records.append({
            "name_en":      name_en,
            "name_zh":      name_zh,
            "category":     category,
            "district":     tags.get("addr:district", ""),
            "address":      address,
            "licence_type": shop_type or amenity_type,
            "expiry_date":  "",
            "source":       "osm",
            "lat":          el.get("lat"),
            "lon":          el.get("lon"),
        })

    return records


# ── 3. Deduplication ───────────────────────────────────────────────────────────

def deduplicate(merchants: list[dict]) -> list[dict]:
    seen: set[tuple] = set()
    unique: list[dict] = []
    for m in merchants:
        # Key: normalised name + first 40 chars of address
        key = (
            (m["name_en"] or m["name_zh"]).lower().strip(),
            m.get("address", "")[:40].lower().strip(),
        )
        if key[0] and key not in seen:
            seen.add(key)
            unique.append(m)
    return unique


# ── 4. Output ──────────────────────────────────────────────────────────────────

def save(merchants: list[dict]) -> None:
    json_path = PROCESSED_DIR / "hk_merchants_full.json"
    json_path.write_text(
        json.dumps({"total": len(merchants), "merchants": merchants},
                   ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    csv_path = PROCESSED_DIR / "hk_merchants_full.csv"
    fields = ["name_en", "name_zh", "category", "district",
              "address", "licence_type", "expiry_date", "source", "lat", "lon"]
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(merchants)

    print(f"\n  Saved → {json_path.name}  ({len(merchants):,} merchants)")
    print(f"  Saved → {csv_path.name}")


# ── Main ───────────────────────────────────────────────────────────────────────

def main() -> None:
    print("=" * 60)
    print("  ReTouch-training: HK Merchant Fetcher")
    print("=" * 60)

    all_merchants: list[dict] = []

    # ── FEHD ──────────────────────────────────────────────────────
    print("\n[1/3] FEHD government licence XMLs")
    for key, (en_url, zh_url) in FEHD_SOURCES.items():
        en_dest = RAW_DIR / f"fehd_{key}_en.xml"
        zh_dest = RAW_DIR / f"fehd_{key}_zh.xml"
        download(en_url, en_dest, f"FEHD {key} (EN)")
        download(zh_url, zh_dest, f"FEHD {key} (ZH)")
        if en_dest.exists():
            records = parse_fehd_xml(en_dest, zh_dest, key)
            print(f"  Parsed {len(records):,} records  [{key}]")
            all_merchants.extend(records)

    # ── OSM ───────────────────────────────────────────────────────
    print("\n[2/3] OpenStreetMap via Overpass API")

    osm_shops = fetch_osm("shops", f"""
        [out:json][timeout:180];
        node["shop"]({HK_BBOX});
        out body;
    """)

    osm_amenities = fetch_osm("amenities", f"""
        [out:json][timeout:180];
        node["amenity"~"^(restaurant|fast_food|cafe|bar|pub|food_court|ice_cream|pharmacy)$"]({HK_BBOX});
        out body;
    """)

    osm_merchants = parse_osm_elements(osm_shops + osm_amenities)
    print(f"  Parsed {len(osm_merchants):,} OSM merchants")
    all_merchants.extend(osm_merchants)

    # ── Merge & deduplicate ───────────────────────────────────────
    print(f"\n[3/3] Merging & deduplicating")
    print(f"  Total before dedup: {len(all_merchants):,}")
    unique = deduplicate(all_merchants)
    print(f"  Total after dedup:  {len(unique):,}")

    cats = Counter(m["category"] for m in unique)
    print("\n  By category:")
    for cat, count in cats.most_common():
        print(f"    {cat:<30} {count:>5,}")

    save(unique)
    print("\nDone.")


if __name__ == "__main__":
    main()

# ReTouch Training Data

Training dataset and tooling for ReTouch — a receipt scanning and digitisation app for Hong Kong merchants.

## Structure

```
research/          Reference images and merchant metadata
  receipt_images/  ~92 genuine receipt photos across 40 HK merchants
  hk-merchants.json
  receipt_image_links.json

scripts/           Data collection scripts
  fetch_merchants.py        Download HK merchant data (FEHD + OpenStreetMap)
  filter_merchants.py       Deduplicate and filter to top merchants per category
  fetch_receipt_images.py   Download receipt images via DuckDuckGo

docs/
  receipt-printer-stream-research.md   Notes on thermal printer stream formats

templates/
  receipts/mcdonald_s/     HTML receipt template + Pillow renderer
```

## Merchant Categories

Supermarkets, fast food (local + international), coffee & tea, convenience stores, pharmacies, bookstores, clothing, electronics, jewelry, department stores, sporting goods, desserts.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r scripts/requirements.txt
```

## Scripts

```bash
# Fetch merchant list
python3 scripts/fetch_merchants.py

# Filter to top merchants
python3 scripts/filter_merchants.py

# Download receipt images
python3 scripts/fetch_receipt_images.py
```

> `data/` is gitignored — regenerate with the scripts above.

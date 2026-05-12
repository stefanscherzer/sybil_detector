# Enjin Matrixchain Sybil Detector

Detects sybil wallets — accounts likely controlled by the same person — in an [Enjin Matrixchain](https://enjin.io/) NFT collection. It fetches all holders of a collection via the [Subscan API](https://pro.subscan.io/), enriches each wallet with funder history and on-chain activity, and scores every wallet across 6 heuristic signals.

Outputs an interactive HTML report and a D3.js force-directed network map so you can visually explore clusters.

---

## Features

- **Funder graph analysis** — traces each wallet's true first funding source and clusters wallets that share the same operator
- **Time-window clustering** — detects wallets funded by the same operator within a 1-hour window
- **Collector detection** — identifies "harvest" wallets that received NFTs from many distinct holder wallets
- **Wallet age signal** — flags wallets created suspiciously close to the collection's median claim date
- **Low-activity signal** — flags dormant wallets (few outgoing transactions and few received transfers)
- **MultiToken diversity signal** — flags wallets holding very few NFTs across all collections
- **Funder classification** — automatically classifies each funder as `EXCHANGE`, `DISTRIBUTOR`, or `OPERATOR` to reduce false positives from exchange-funded wallets
- **Dynamic owner detection** — looks up the collection creator on-chain; never scores the owner as sybil
- **Interactive reports** — searchable/filterable HTML table + D3.js network/bubble map with click-to-copy addresses and Subscan links

---

## Scoring model

| Signal | Max pts | Condition |
|---|---|---|
| 1. Shared funder (weighted by funder class) | 50 | `int(min(50, 15 × wallet_count) × weight)` |
| 2. Time-window clustering | 25 | ≥3 wallets funded by same OPERATOR within 1 hour |
| 3. Collector cluster | 35 | ≥3 distinct wallets all sent NFTs to same destination |
| 4. Wallet age at claim | 15 | true first tx 1–29 days before median claim timestamp |
| 5. Combined low activity | 10 | nonce < 3 AND total received < 10 |
| 6. Very few multiTokens | 10 | total multitoken count across all collections ≤ 5 |

**Risk thresholds:** ≥60 🔴 HIGH · ≥35 🟡 MEDIUM · ≥15 🟠 LOW · <15 🟢 CLEAN

Funder class weights: `EXCHANGE=0.0` · `DISTRIBUTOR=0.3` · `OPERATOR=1.0`

---

## Requirements

- Python 3.10+
- A [Subscan Pro API key](https://pro.subscan.io/) — required for reasonable rate limits

---

## Setup

```bash
git clone <repo-url>
cd sybil_detector

python3 -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate

pip install requests pandas tqdm python-dotenv
```

Create a `.env` file:

```
SUBSCAN_API_KEY=your_key_here
```

Set the target collection in `config.py`:

```python
COLLECTION_ID = "4063"   # change to your collection
```

---

## Usage

```bash
# First run — fetches all wallet data from Subscan (slow, ~0.3s per wallet)
python sybil_detector.py

# Subsequent runs — reuses cached wallet data
python sybil_detector.py

# Force re-fetch all wallet data
python sybil_detector.py --refresh
```

Progress is printed to the terminal. When done, open the reports in `reports/`.

---

## Outputs

Each run writes versioned files into `reports/` using a `YYYYMMDD_HHMMSS` suffix:

| File | Contents |
|---|---|
| `sybil_report_<version>.csv` | All holders with full scoring data |
| `sybil_groups_<version>.csv` | Shared-funder clusters (≥2 wallets) |
| `sybil_report_<version>.html` | Interactive report with search/filter |
| `sybil_network_<version>.html` | D3.js force-directed network/bubble map |

`wallet_cache.json` stores enriched wallet data between runs. Delete it (or use `--refresh`) to re-fetch everything.

---

## Network map guide

The network map is a D3.js force-directed graph. Each node type:

| Node | Colour | Meaning |
|---|---|---|
| Holder | Red/yellow/orange/green by risk | A wallet in the collection |
| Funder hub | Blue | An `OPERATOR`-classified funder with ≥2 connected holders |
| Collector | Orange | A destination wallet that received NFTs from ≥3 distinct holders |
| Owner | Purple | The collection creator |

Edges connect: funder → holder wallets, and holder wallets → collector.

**Unconnected dots** are normal — wallets whose funder was classified as `EXCHANGE` or `DISTRIBUTOR` do not get a hub node because they are not suspicious. Only `OPERATOR`-classified funders (small-volume, low-diversity senders) appear as hub nodes.

Interactions: click any node to open it on Subscan · hover for full address · click address in tooltip to copy.

---

## Module layout

| Module | Responsibility |
|---|---|
| `config.py` | Constants and thresholds |
| `api.py` | Subscan HTTP calls, cache I/O, all `fetch_*` functions |
| `scoring.py` | Funder classification, cluster detection, sybil scoring |
| `report.py` | HTML report and network map generation |
| `sybil_detector.py` | `main()` orchestrator |

---

## Tests

```bash
source venv/bin/activate
pytest tests/ -v
```

33 tests covering scoring logic, funder classification, cluster detection, and API response parsing.

---

## Limitations and known caveats

- **Cache is not collection-scoped** — if you change `COLLECTION_ID`, delete `wallet_cache.json` first
- **Owner detection covers recent collections only** — `CollectionCreated` event history on Subscan covers collections ~4427 and newer. Older collections fall back to the top holder by balance as a heuristic
- **Heuristic scoring** — this is not ML-based; the signals and thresholds were tuned for Enjin Matrixchain drop collections. Adjust thresholds in `config.py` for other contexts
- **`nonce` = total extrinsics** — the activity signal uses `count_extrinsic` from the Subscan search endpoint, which counts all extrinsic types, not just token transfers
- **COLLECTION_ID is hardcoded** — multi-collection scanning requires changing `config.py`; a CLI argument would be a clean improvement

---

## Contributing

Pull requests welcome. For significant changes, open an issue first to discuss the approach.

If you improve the scoring model or adapt this for other Substrate-based chains, consider sharing your results back with the community.

---

## License

MIT

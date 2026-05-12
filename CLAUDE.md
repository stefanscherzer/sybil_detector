# Sybil Detector — Claude Session Context

## What this project does

Detects sybil wallets (accounts likely controlled by the same person) in an Enjin Matrixchain NFT collection. Fetches all holders of a collection via the Subscan API, enriches each wallet with funder history and activity data, classifies funders, and scores each wallet across 6 signals.

## Setup

```bash
python3 -m venv venv
source venv/bin/activate
pip install requests pandas tqdm python-dotenv
cp .env.example .env   # then fill in your API key
python sybil_detector.py           # uses cache if available
python sybil_detector.py --refresh # re-fetches all wallet data
```

`.env` must contain:
```
SUBSCAN_API_KEY=your_key_here
```

Get an API key at https://pro.subscan.io/ — required for reasonable rate limits.

## Outputs

Each run writes versioned files into `reports/` using a `YYYYMMDD_HHMMSS` suffix:

| File | Contents |
|---|---|
| `reports/sybil_report_<version>.csv` | All holders with full scoring data (incl. collector_address) |
| `reports/sybil_groups_<version>.csv` | Shared-funder clusters (≥2 wallets) |
| `reports/sybil_report_<version>.html` | Interactive HTML report with search/filter |
| `reports/sybil_network_<version>.html` | D3.js force-directed network/bubble map |
| `wallet_cache.json` | Persisted wallet data — delete or use `--refresh` to invalidate |

## Module layout

| Module | Responsibility |
|---|---|
| `config.py` | All constants and thresholds |
| `api.py` | HTTP calls, cache I/O, all `fetch_*` functions |
| `scoring.py` | `classify_funder`, `find_cluster_windows`, `find_collector_clusters`, `score_sybil_risk_v2` |
| `report.py` | `generate_html_report`, `generate_network_map` |
| `sybil_detector.py` | `main()` orchestrator only |
| `tests/` | pytest suite — run with `pytest tests/ -v` |

## Architecture

### Data collection pipeline

1. **`fetch_all_holders(collection_id)`** — paginates `/api/scan/multiTokens/holders` to get all holders. Response has `holder.address` and `balance` (not top-level `address`/`token_count`).

2. **`fetch_true_first_funder(address)`** — gets the oldest-ever inbound transfer by paginating to the last page (API returns newest-first). Uses 2 API calls: first with `row=1` to get total count, then fetches last page. Skips wallets with `last_page >= API_PAGE_LIMIT (20)` — those are high-activity wallets, clearly not sybil.

3. **`fetch_account_info(address)`** — calls `/api/v2/scan/search` with `{"key": address}`. Response is nested under `data.account` (not `data` directly — this was a bug we fixed). Returns `nonce` (outgoing tx count) and `account_display`.

4. **`fetch_multitoken_count(address)`** — calls `/api/scan/multiTokens/account/balances` with `row=1` to cheaply get the total count of multiTokens held across ALL collections. This is the correct endpoint for Enjin multiTokens — `nft_amount` from the search endpoint is EVM NFTs only and is always 0 on Matrixchain.

5. **`fetch_funder_sent_count(address)`** — calls `/api/v2/scan/transfers` with `direction=sent, row=1` to get funder's total sent volume (used for funder classification).

6. **`fetch_collection_owner(collection_id)`** — queries `CollectionCreated` events via `/api/v2/scan/events` + `/api/scan/extrinsic` to find the creator address. Caps at 15 extrinsic fetches. Returns `None` for old collections outside the event history window (caller falls back to top holder by balance as heuristic). Collection 4063 is outside the history window — the fallback fires.

7. **`fetch_outbound_nft_transfers(address, collection_id)`** — returns destination addresses for outbound multiToken transfers in the given collection. Used to detect "collector" wallets (sybil farms that consolidate NFTs back to a single wallet).

### Funder classification (`classify_funder`)

Each unique funder is classified as EXCHANGE / DISTRIBUTOR / OPERATOR:

1. **Diversity check (free):** Compute stddev of recipient nonces. If stddev ≥ `DIVERSITY_STDDEV_MIN (5.0)` → EXCHANGE (diverse users = not a farm operator).
2. **Volume check (1 API call, only if ambiguous):** Fetch funder's sent transfer count.
   - ≥ 500 sent → EXCHANGE
   - ≥ 50 sent → DISTRIBUTOR
   - < 50 sent → OPERATOR

Funder class weight applied to Signal 1: EXCHANGE=0.0, DISTRIBUTOR=0.3, OPERATOR=1.0.

### Scoring model (`score_sybil_risk_v2`)

| Signal | Max pts | Condition |
|---|---|---|
| 1. Shared funder (weighted by class) | 50 | `int(min(50, 15 × wallet_count) × weight)` |
| 2. Time-window clustering | 25 | ≥3 wallets funded by same OPERATOR within 1h |
| 3. Collector cluster | 35 | ≥3 DISTINCT wallets all sent NFTs to same destination |
| 4. Wallet age at claim | 15 | true first tx 1–29 days before median claim timestamp |
| 5. Combined low activity | 10 | nonce < 3 AND total_received < 10 (BOTH required) |
| 6. Very few multiTokens | 10 | total multitoken count across all collections ≤ 5 |

Thresholds: ≥60 🔴 HIGH, ≥35 🟡 MEDIUM, ≥15 🟠 LOW, <15 🟢 CLEAN.

Collection owner is always labeled `👑 OWNER` with score=0 — never scored by sybil signals.

Claim timestamp = median of all `funded_at` timestamps across the collection.

### Network map (`generate_network_map`)

D3.js force-directed graph, self-contained HTML. Nodes:
- **Holder** — sized by risk score, coloured by risk label
- **Funder hub** — only shown for OPERATOR-classified funders (EXCHANGE/DISTRIBUTOR excluded as not suspicious)
- **Collector** — destination wallets that received NFTs from ≥3 distinct holders
- **Owner** — purple, 26px, always present

Edges connect: funder → holder wallets, holder wallets → collector. Unconnected dots are wallets with no OPERATOR funder and no collector link — expected and correct.

Node interactions: click opens Subscan, tooltip shows full address with click-to-copy.

### Wallet cache

`wallet_cache.json` keyed by address. Cache entries include all enriched fields including `outbound_collectors`. On cache hit, `token_count` is refreshed from the live holders fetch (it's live data). Cache is NOT collection-scoped — if `COLLECTION_ID` changes, delete the cache.

## API endpoints used

| Endpoint | Purpose |
|---|---|
| `POST /api/scan/multiTokens/holders` | All holders of a collection |
| `POST /api/v2/scan/transfers` | Transfer history (direction: received/sent) |
| `POST /api/v2/scan/search` | Account info (nonce, etc.) — result under `data.account` |
| `POST /api/scan/multiTokens/account/balances` | Total multiTokens held across all collections |
| `POST /api/v2/scan/events` | Event log (used for CollectionCreated owner lookup) |
| `POST /api/scan/extrinsic` | Extrinsic detail (used to extract owner from CollectionCreated params) |

API base: `https://matrix.api.subscan.io`
Auth header: `x-api-key`

**Known API quirks:**
- `GET /api/scan/multiTokens/holders` response: address is at `holder.address`, not top-level
- `/api/v2/scan/search` response: all fields under `data.account`, not `data`
- Transfers are newest-first — must paginate to last page for oldest
- Error 10012 = paging limit exceeded (page ≥ 20) — use `API_PAGE_LIMIT = 20` guard
- `nft_amount` in search response = EVM NFTs only, always 0 for multiToken holders
- `CollectionCreated` event history only covers recent collections (~4427+); older ones return `None`

## Current results (collection 4063, 173 holders)

- 🔴 HIGH: 0
- 🟡 MEDIUM: 0
- 🟠 LOW: 92
- 🟢 CLEAN: 81
- 👑 OWNER: 1
- Shared funder clusters: 13

**No real bad actors detected.** The largest cluster (84 wallets, funder `efUom5W…`) is classified EXCHANGE. LOW-risk wallets are mostly flagged for wallet age (created on 2023-09-13, the same day as the mass claim event — 12 days before median claim timestamp).

## Known owner wallet

`efQkMgNo…deAyqP` — my wallet. Should score CLEAN. Holds 2102 multiTokens across many collections, 82 outgoing txs, 2256 received. Was falsely flagged MEDIUM in original version due to exchange funder — fixed by funder classification.

## Design docs

- Spec: `docs/superpowers/specs/2026-05-07-scoring-redesign.md`
- Plan: `docs/superpowers/plans/2026-05-07-scoring-redesign.md`

## Known bugs fixed

- **Collector deduplication** — `find_collector_clusters` was using `list.append()`, allowing one wallet sending multiple NFTs to the same collector to count multiple times. Fixed to use `set.add()` so only distinct sender wallets are counted.
- **High-volume funder skipped wallets** — when `funder_skipped=True`, funder class was incorrectly defaulting to OPERATOR (weight 1.0). Fixed: defaults to EXCHANGE (weight 0.0) since high-volume = not suspicious.
- **`fetch_account_info` response nesting** — response was at `data.account`, not `data` directly.

## Potential next improvements

- `COLLECTION_ID` is hardcoded in `config.py` — could be a CLI argument to support scanning multiple collections without code changes
- Cache is not collection-scoped — switching collections requires manual cache deletion
- Cache has no TTL — `nonce` and `total_nft_count` grow over time; stale cache can under-score active wallets
- Cache is not atomic on write — a crash mid-write corrupts it (corruption is caught gracefully on next load)
- The `nonce` field from `/api/v2/scan/search` is `count_extrinsic` (total extrinsics, not just outgoing transfers) — may be slightly broader than pure "outgoing tx count" but good enough as an activity signal
- Network map currently only shows OPERATOR funder connections; optionally DISTRIBUTOR edges could be shown with a lighter style
- No ML-based scoring — currently pure heuristic; a labeled dataset could train a LightGBM model as described in `enjin_sybil_detection_prompt.md`

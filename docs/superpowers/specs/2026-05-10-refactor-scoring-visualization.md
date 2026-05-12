# Sybil Detector — Refactor, Scoring Improvements & Visualization

**Date:** 2026-05-10  
**Status:** Approved

---

## Overview

Three sequential sub-projects:

1. **Refactor** — split monolithic `sybil_detector.py` into flat modules
2. **Scoring improvements** — new collector-cluster signal, validate against 16 known sybil wallets
3. **Visualization** — D3.js network/bubble map as a standalone HTML file

---

## Sub-project 1: Refactor into flat modules

### Target layout

```
sybil_detector/
├── config.py          # all constants and thresholds
├── api.py             # post(), load_cache(), save_cache(), all fetch_* functions
├── scoring.py         # classify_funder(), find_cluster_windows(),
│                      #   score_sybil_risk_v2(), find_collector_clusters()
├── report.py          # generate_html_report(), generate_network_map()
├── sybil_detector.py  # main() orchestrator only — imports from above modules
└── tests/
    ├── test_scoring.py
    ├── test_api.py
    └── fixtures/
        ├── known_sybils.json     # 16 confirmed sybil wallet addresses
        └── sample_api_responses/ # canned API responses for mock tests
```

### Rules

- `sybil_detector.py` contains only `main()` — no business logic
- No circular imports: `config` ← `api` ← `scoring` ← `report` ← `sybil_detector`
- All module-level constants stay in `config.py`; other modules import from it
- `wallet_cache.json` path defined in `config.py` as `CACHE_FILE`

---

## Sub-project 2: Scoring improvements

### New signal — collector cluster detection

**Motivation:** The collection creator identified wallets that receive NFTs and immediately transfer them to a single "collector" (main) wallet. This is a stronger signal than shared funder alone.

**`fetch_outbound_nft_transfers` lives in `api.py`** (it's an API call):

```python
def fetch_outbound_nft_transfers(address: str, collection_id: str) -> list[str]:
    """Returns list of destination addresses for outbound NFT transfers from this wallet
    within the given collection. Endpoint needs verification against Subscan API —
    candidate: POST /api/v2/scan/transfers with direction=sent, then filter by
    collection_id in response, or POST /api/scan/multiTokens/transactions.
    Implementer must probe the live API to confirm correct endpoint and response shape."""
```

**`find_collector_clusters` lives in `scoring.py`** (pure analysis, calls api.py):

```python
def find_collector_clusters(
    enriched: list[dict],
    collection_id: str,
) -> dict[str, list[str]]:
    """
    Returns {collector_address: [wallet1, wallet2, ...]} where
    collector received NFT transfers from >= COLLECTOR_MIN_WALLETS holder wallets.
    Calls fetch_outbound_nft_transfers() for each holder not already in cache.
    """
```

**Signal weight:** 35 pts — `"transfers NFTs to shared collector (N wallets)"`  
**Threshold:** `COLLECTOR_MIN_WALLETS = 3` (configurable in `config.py`)  
**New result column:** `collector_address` — the destination wallet, or `"—"`

### Scoring model after changes

| Signal | Max pts | Condition |
|---|---|---|
| 1. Shared funder (weighted by class) | 50 | `int(min(50, 15 × wallet_count) × weight)` |
| 2. Time-window clustering | 25 | ≥3 wallets funded by same OPERATOR within 1h |
| 3. **Collector cluster** | **35** | **≥3 wallets all sent NFTs to same destination** |
| 4. Wallet age at claim | 15 | true first tx 1–29 days before median claim timestamp |
| 5. Combined low activity | 10 | nonce < 3 AND total_received < 10 |
| 6. Very few multiTokens | 10 | total multitoken count across all collections ≤ 5 |

Max score capped at 100. Risk labels unchanged: ≥60 🔴 HIGH, ≥35 🟡 MEDIUM, ≥15 🟠 LOW, <15 🟢 CLEAN.

### Known sybil validation

The 16 confirmed sybil wallets are stored in `tests/fixtures/known_sybils.json`. After each scoring run, the pipeline prints a validation block:

```
✅ Known sybil coverage: 14/16 wallets scored MEDIUM or above
⚠  Missed: [wallet1, wallet2]
```

Tests assert all 16 score ≥ 35 (MEDIUM threshold) after the collector signal is added.

### Known sybil wallets (ground truth)

```
efSugF3YQFssVfTaRS4Zc1vQnFhFj8q3gpPzYCoPctTdgtVMk
efQhraihnDYzDoyTbEFJ4Pky8YZwrxzyzfhoCckwHddzpgund
efTNPV8seEASdXBGowKE5Fn2mJNcYpK9Lgpq7mAn5CFyywY5c
efS1qm3NX2C1QemZuaLCXGZoQepueLV7Zxmy6h88sxL8VLvhj
efQZoPguHy5BkVfdPaoLH19wJrsmkCpXe9U4PLQEh6UQXqCnA
efTHUmCCPFqTj3qybgxdFeYB3nAVj3yeCxt1JPdSWuMtGvSkN
efQCLHKSGuQRr1t7vVQpRDdnPeKe8M3vsVinoBHzh5Niaxdxb
efRsWbe3JXxuhm75bYfcrz6uxKfvNRf9RXCL94fZEnGjKFbLS
efSmgyF2o7TLkP8jjnL3CcC8F1SBH4gtyMUZ9NPQDjT2J2Nn6
efUKbYFD3aHxvJZeKXNTYSNp91AV5acZMiJBibudy17PL1z4c
efSvHXtyedXfTCameXLVEB3QBVGCJCNUHgRzLWDXmvUL9Bwm4
efTg1H6QYYmLUt4DRK4PLmEbTEZcaDfyMGotyn8MT9pfDiNzT
efSueC8MKJDCzpe6qM6sjwVRNuoxUTZpixRMgcVsyFd9y8aAH
efQFW4PhQLqsgzKFQbe73bEKt8zgop14ZG3X2f2s71kEiDykJ
efQhDBxJ4KGMKm7p254PZmpHqnifHYaDrGLaFDNQ52ZjhmDMa
efPFVfXGhyK6aBvpiVDRoqwkdbAEQSVGVYMFvgnLqtFpkuRju
```

---

## Sub-project 3: Network visualization

### Output

`generate_network_map(df, df_groups, collector_clusters, output_path)` in `report.py` produces a standalone HTML file (no server needed) using **D3.js v7** loaded from CDN.

### Graph structure

**Nodes:**
| Type | Size | Color |
|---|---|---|
| Holder wallet | proportional to risk_score (min 8px, max 30px) | risk level (red/yellow/orange/green) |
| OPERATOR funder hub | fixed large (40px) | dark blue |
| Collector wallet | fixed large (40px) | dark orange |

**Edges:**
| Type | Color | Label |
|---|---|---|
| Funder → holder | blue, thin | — |
| Holder → collector | orange, medium | — |
| Shared-funder cluster | grey dashed | group outline only |

### Layout

- Force-directed (D3 `forceSimulation`) for local clusters
- Cluster nodes (OPERATOR funders, collectors) pinned at center of their cluster
- Zoom + pan enabled
- Click a node → tooltip showing address, risk score, reasons

### Interaction

- Hover: highlight connected edges
- Click: show full wallet details in sidebar panel
- Filter by risk level via checkboxes (HIGH / MEDIUM / LOW / CLEAN)

### Data flow

```
main() → df, df_groups, collector_clusters
       → generate_network_map(df, df_groups, collector_clusters, path)
       → JSON embedded in <script> tag of HTML file
       → D3.js renders from that JSON
```

No Python graph library needed. JSON shape:

```json
{
  "nodes": [{"id": "ef...", "type": "holder", "risk_score": 45, "risk_label": "MEDIUM", ...}],
  "edges": [{"source": "ef...", "target": "ef...", "type": "funder"}]
}
```

---

## Testing strategy

### `tests/test_scoring.py` (unit, no network)

- `test_classify_funder_exchange` — high stddev → EXCHANGE
- `test_classify_funder_operator` — low volume → OPERATOR
- `test_score_clean_wallet` — no signals → score 0, label CLEAN
- `test_score_shared_operator_funder` — 5 wallets sharing OPERATOR → score 45, LOW
- `test_score_collector_cluster` — 4 wallets → same collector → +35 pts
- `test_wallet_age_boundary` — age=0 → no signal; age=1 → signal fires; age=30 → no signal
- `test_known_sybils_all_score_medium` — loads `fixtures/known_sybils_enriched.json` (pre-built snapshot of enriched wallet data including collector info for all 16 wallets, generated once from live API and committed), asserts all 16 score ≥ 35

### `tests/test_api.py` (mocked HTTP)

- `test_post_success` — mock returns code=0, data returned
- `test_post_rate_limited` — mock returns code=20008, retries with backoff
- `test_fetch_first_funder_high_volume` — tx_count=2100 → funder_skipped=True
- `test_fetch_first_funder_normal` — tx_count=50 → fetches last page, returns funder
- `test_cache_load_corrupted` — malformed JSON → returns empty dict

---

## Future work (out of scope for this spec)

- Signal C: transfer-out flag as independent softer signal (in addition to collector cluster)
- Burstiness score (Gini coefficient of active-days distribution)
- ML pipeline: feature vector export + LightGBM scoring when labeled set grows
- Cache TTL / invalidation for stale nonce/nft_count values
- `COLLECTION_ID` as CLI argument instead of hardcoded constant

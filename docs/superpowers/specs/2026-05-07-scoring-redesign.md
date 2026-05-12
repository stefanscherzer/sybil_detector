# Sybil Detector — Scoring Redesign

**Date:** 2026-05-07  
**Status:** Approved

## Problem

The current scoring model treats any shared funder as a sybil signal regardless of whether that funder is an exchange, CEX hot wallet, or legitimate distribution address. This causes false positives: active, legitimate wallets that received funds from a popular exchange are flagged MEDIUM/HIGH simply because 20 other users also withdrew from the same exchange.

Additionally:
- `fetch_first_funder` returns the most *recent* received transfer (API default sort), not the oldest — so `funded_at` is meaningless
- Nonce alone is used as an activity signal, penalising wallets that receive many inbound transfers but rarely send (e.g. cold storage, collection wallets)

---

## Section 1: Data Collection Changes

### True First Funder
`fetch_first_funder` will paginate to the last page of received transfers to get the oldest inbound transfer. Implementation:
1. Fetch page 0 with `row: 1` to get `count`
2. Calculate last page: `last_page = (count - 1) // 100`
3. Fetch last page with `row: 100`, take `transfers[-1]`

For most wallets this is 2 API calls. Expensive for wallets with thousands of transfers but necessary for accuracy.

### Funder Activity Lookup
For each unique funder, fetch their total sent transfer count via `/api/v2/scan/transfers` with `direction: "sent"`, `row: 1` — only the `count` field is needed, so this is cheap (1 call per unique funder).

### Wallet Cache (`wallet_cache.json`)
After enrichment, persist all fetched wallet data to `wallet_cache.json` keyed by address. On subsequent runs, skip API calls for cached addresses. Cache is invalidated by deleting the file or passing `--refresh` flag.

---

## Section 2: Funder Classification

Each unique funder is classified before scoring runs, using a two-step approach:

**Step 1 — Diversity check (free, no API call):**
Compute the standard deviation of nonce values across all collection holders that share this funder.
- High stddev (mixed activity) → likely exchange
- Low stddev, all nonce < 5 → suspicious, proceed to Step 2

**Step 2 — Volume check (one API call per ambiguous funder):**
Fetch total sent transfer count for the funder.
- `sent_count > 500` → `EXCHANGE`
- `sent_count 50–500` with diverse recipients → `DISTRIBUTOR`
- `sent_count < 50`, uniform low-activity recipients → `OPERATOR`

**Funder classes and scoring weight:**

| Class | Criteria | Shared-funder signal weight |
|---|---|---|
| `EXCHANGE` | High volume OR diverse recipients | 0.0 (ignored) |
| `DISTRIBUTOR` | Moderate volume, diverse recipients | 0.3 |
| `OPERATOR` | Low volume, uniform low-activity recipients | 1.0 |

---

## Section 3: Revised Scoring Model

Scores 0–100 from four independent signals:

| Signal | Max pts | Condition |
|---|---|---|
| Shared funder (OPERATOR) | 50 | Weighted by funder class ×1.0 / ×0.3 / ×0.0 |
| Time-window clustering | 25 | ≥3 wallets funded by same OPERATOR within 1h window |
| Wallet age | 15 | True first tx < 30 days before collection claim date |
| Low activity | 10 | nonce < 3 AND total_received < 10 (both required) |

**Risk thresholds:**

| Label | Score |
|---|---|
| 🔴 HIGH | ≥ 60 |
| 🟡 MEDIUM | ≥ 35 |
| 🟠 LOW | ≥ 15 |
| 🟢 CLEAN | < 15 |

**Key improvements over current model:**
- Exchange-class funders contribute 0 pts → eliminates false positives for legitimate users
- Nonce must combine with low received count to score → active wallets not penalised
- Time-window clustering is a strong new signal: sybil operators fund wallets in bursts
- Token count excluded — holding more NFTs is not a sybil signal

---

## Implementation Notes

- `EXCHANGE_THRESHOLD = 500` (sent transfers) — configurable constant at top of file
- `DISTRIBUTOR_THRESHOLD = 50`
- `CLUSTER_WINDOW_SECONDS = 3600` (1 hour)
- `WALLET_AGE_DAYS = 30`
- Cache stored as `wallet_cache.json` in script directory
- `--refresh` CLI flag bypasses cache

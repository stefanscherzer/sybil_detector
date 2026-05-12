# Sybil Detector — Refactor, Scoring & Visualization Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Split `sybil_detector.py` into focused modules, add a test suite, add a collector-cluster detection signal, and generate a D3.js interactive network map.

**Architecture:** Flat module layout — `config.py`, `api.py`, `scoring.py`, `report.py`, thin `sybil_detector.py` orchestrator. Tests live in `tests/` using pytest with mocked HTTP. The collector signal is a pure function fed pre-fetched outbound-transfer data so it stays testable without network access.

**Tech Stack:** Python 3.14, pytest, pytest-mock, pandas, requests, D3.js v7 (CDN, no extra Python dep)

---

## File Map

| File | Action | Responsibility |
|---|---|---|
| `config.py` | Create | All constants and `HEADERS` dict |
| `api.py` | Create | `post()`, cache I/O, all `fetch_*` functions |
| `scoring.py` | Create | `classify_funder()`, `find_cluster_windows()`, `score_sybil_risk_v2()`, `find_collector_clusters()` |
| `report.py` | Create | `generate_html_report()`, `generate_network_map()` |
| `sybil_detector.py` | Modify | `main()` only — imports everything from modules above |
| `tests/__init__.py` | Create | Empty, marks tests as package |
| `tests/test_api.py` | Create | Mocked HTTP tests for API functions |
| `tests/test_scoring.py` | Create | Pure unit tests for scoring functions |
| `tests/fixtures/known_sybils.json` | Create | 16 confirmed sybil addresses |
| `tests/fixtures/known_sybils_enriched.json` | Create | Pre-built enriched wallet data for all 16 (generated once from live API) |
| `tests/fixtures/transfers_response.json` | Create | Canned API response for transfer endpoint tests |

---

## Task 1: Install pytest and create test skeleton

**Files:**
- Modify: `venv/` (pip install)
- Create: `tests/__init__.py`
- Create: `tests/test_scoring.py` (skeleton)
- Create: `tests/test_api.py` (skeleton)

- [ ] **Step 1: Install test dependencies**

```bash
cd /Volumes/Extreme\ SSD/Projects/_private/sybil_detector
source venv/bin/activate
pip install pytest pytest-mock
```

Expected: `Successfully installed pytest-... pytest-mock-...`

- [ ] **Step 2: Create tests package**

```bash
mkdir -p tests/fixtures
touch tests/__init__.py tests/test_scoring.py tests/test_api.py
```

- [ ] **Step 3: Verify pytest finds the package**

```bash
source venv/bin/activate && pytest tests/ -v
```

Expected: `collected 0 items` — no error, just empty.

- [ ] **Step 4: Commit**

```bash
git add tests/
git commit -m "Add test skeleton with pytest"
```

---

## Task 2: Create config.py

**Files:**
- Create: `config.py`

- [ ] **Step 1: Write config.py**

```python
from __future__ import annotations

import os
from dotenv import load_dotenv

load_dotenv()

COLLECTION_ID        = "4063"
SUBSCAN_BASE         = "https://matrix.api.subscan.io"
SUBSCAN_API_KEY      = os.getenv("SUBSCAN_API_KEY", "")
PAGE_SIZE            = 100
REQUEST_DELAY        = 0.3
CACHE_FILE           = "wallet_cache.json"
API_PAGE_LIMIT       = 20

EXCHANGE_THRESHOLD    = 500
DISTRIBUTOR_THRESHOLD = 50
DIVERSITY_STDDEV_MIN  = 5.0
CLUSTER_WINDOW_SECONDS = 3600
WALLET_AGE_DAYS       = 30
COLLECTOR_MIN_WALLETS = 3

HEADERS = {
    "Content-Type": "application/json",
    **({"x-api-key": SUBSCAN_API_KEY} if SUBSCAN_API_KEY else {})
}
```

- [ ] **Step 2: Verify it imports cleanly**

```bash
source venv/bin/activate && python3 -c "import config; print(config.COLLECTION_ID)"
```

Expected: `4063`

- [ ] **Step 3: Commit**

```bash
git add config.py
git commit -m "Extract config module"
```

---

## Task 3: Create api.py

**Files:**
- Create: `api.py`

- [ ] **Step 1: Write api.py** — copy the API functions out of `sybil_detector.py`, changing the import source for constants:

```python
from __future__ import annotations

import json
import os
import time

import requests

from config import (
    API_PAGE_LIMIT, CACHE_FILE, HEADERS, PAGE_SIZE,
    REQUEST_DELAY, SUBSCAN_BASE,
)


def post(endpoint: str, payload: dict) -> dict:
    url = f"{SUBSCAN_BASE}{endpoint}"
    for attempt in range(3):
        try:
            r = requests.post(url, headers=HEADERS, json=payload, timeout=15)
            r.raise_for_status()
            data = r.json()
            if data.get("code") == 0:
                return data.get("data", {})
            elif data.get("code") == 20008:
                wait = 5 * (attempt + 1)
                print(f"  ⚠  Rate limited — waiting {wait}s...")
                time.sleep(wait)
            else:
                print(f"  ✗  API error {data.get('code')}: {data.get('message')}")
                return {}
        except requests.RequestException as e:
            print(f"  ✗  Request failed (attempt {attempt+1}): {e}")
            time.sleep(2)
    return {}


def load_cache() -> dict:
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, "r") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            print("  ⚠  Cache file corrupted or unreadable — starting fresh.")
            return {}
    return {}


def save_cache(cache: dict) -> None:
    with open(CACHE_FILE, "w") as f:
        json.dump(cache, f)


def fetch_all_holders(collection_id: str) -> list[dict]:
    holders = []
    page = 0
    print(f"\n📦 Fetching holders for collection {collection_id}...")
    while True:
        data = post("/api/scan/multiTokens/holders", {
            "collection_id": collection_id,
            "row": PAGE_SIZE,
            "page": page,
        })
        if not data:
            break
        items = data.get("list") or []
        holders.extend(items)
        count = data.get("count", 0)
        print(f"  Page {page} — fetched {len(items)} holders (total so far: {len(holders)}/{count})")
        if len(holders) >= count or not items:
            break
        page += 1
        time.sleep(REQUEST_DELAY)
    print(f"  ✅ Total holders: {len(holders)}")
    return holders


def fetch_true_first_funder(address: str) -> dict:
    data = post("/api/v2/scan/transfers", {
        "address": address,
        "direction": "received",
        "row": 1,
        "page": 0,
    })
    if not data:
        return {"funder": None, "funded_at": None, "total_tx_received": 0}

    tx_count = data.get("count", 0)
    if tx_count == 0:
        return {"funder": None, "funded_at": None, "total_tx_received": 0}

    last_page = (tx_count - 1) // PAGE_SIZE
    if last_page >= API_PAGE_LIMIT:
        return {"funder": None, "funded_at": None, "total_tx_received": tx_count, "funder_skipped": True}

    time.sleep(REQUEST_DELAY)
    data2 = post("/api/v2/scan/transfers", {
        "address": address,
        "direction": "received",
        "row": PAGE_SIZE,
        "page": last_page,
    })
    transfers = (data2.get("transfers") or []) if data2 else []
    if not transfers:
        return {"funder": None, "funded_at": None, "total_tx_received": tx_count}

    oldest = transfers[-1]
    return {
        "funder": oldest.get("from"),
        "funded_at": oldest.get("block_timestamp"),
        "first_tx_hash": oldest.get("hash"),
        "total_tx_received": tx_count,
    }


def fetch_account_info(address: str) -> dict:
    data = post("/api/v2/scan/search", {"key": address})
    if not data:
        return {"nonce": None, "account_display": None}
    account = data.get("account") or {}
    return {
        "nonce": account.get("nonce"),
        "account_display": account.get("address"),
    }


def fetch_multitoken_count(address: str) -> int | None:
    data = post("/api/scan/multiTokens/account/balances", {
        "address": address,
        "row": 1,
        "page": 0,
    })
    if not data:
        return None
    return data.get("count")


def fetch_funder_sent_count(address: str) -> int:
    data = post("/api/v2/scan/transfers", {
        "address": address,
        "direction": "sent",
        "row": 1,
        "page": 0,
    })
    return data.get("count", 0) if data else 0


def fetch_outbound_nft_transfers(address: str, collection_id: str) -> list[str]:
    """Returns destination addresses for outbound multiToken transfers from this wallet
    in the given collection.

    NOTE: The exact endpoint and response shape must be verified against the live API.
    Candidate endpoint: POST /api/scan/multiTokens/transfers with address + collection_id.
    If that returns an error, try /api/v2/scan/transfers direction=sent and filter by
    token metadata. Log the raw response on first call to confirm the shape.
    Returns empty list on any error or if no outbound NFT transfers found.
    """
    data = post("/api/scan/multiTokens/transfers", {
        "address": address,
        "collection_id": collection_id,
        "direction": "send",
        "row": PAGE_SIZE,
        "page": 0,
    })
    if not data:
        return []
    items = data.get("list") or data.get("transfers") or []
    return [
        item.get("to") or item.get("recipient")
        for item in items
        if (item.get("to") or item.get("recipient")) and item.get("from") == address
    ]
```

- [ ] **Step 2: Verify it imports cleanly**

```bash
source venv/bin/activate && python3 -c "import api; print('ok')"
```

Expected: `ok`

- [ ] **Step 3: Commit**

```bash
git add api.py
git commit -m "Extract api module"
```

---

## Task 4: Probe the outbound NFT transfer endpoint

Before implementing the collector signal fully, confirm which Subscan endpoint returns outbound multiToken transfers.

**Files:**
- No permanent changes — this is an exploration step.

- [ ] **Step 1: Run the probe script** (requires `.env` with valid `SUBSCAN_API_KEY`)

```bash
source venv/bin/activate && python3 - <<'EOF'
from api import post

# One of the 16 known sybil wallets — likely has outbound transfers
addr = "efSugF3YQFssVfTaRS4Zc1vQnFhFj8q3gpPzYCoPctTdgtVMk"
collection_id = "4063"

# Try candidate 1
print("=== Candidate 1: /api/scan/multiTokens/transfers ===")
import json
import requests, os
from dotenv import load_dotenv
load_dotenv()
key = os.getenv("SUBSCAN_API_KEY","")
headers = {"Content-Type":"application/json","x-api-key":key} if key else {"Content-Type":"application/json"}
r = requests.post("https://matrix.api.subscan.io/api/scan/multiTokens/transfers",
    headers=headers, json={"address":addr,"collection_id":collection_id,"row":5,"page":0})
print(r.status_code, json.dumps(r.json(), indent=2)[:800])
EOF
```

- [ ] **Step 2: If candidate 1 fails (non-zero code or 404), try candidate 2**

```bash
source venv/bin/activate && python3 - <<'EOF'
import json, requests, os
from dotenv import load_dotenv
load_dotenv()
key = os.getenv("SUBSCAN_API_KEY","")
headers = {"Content-Type":"application/json","x-api-key":key} if key else {"Content-Type":"application/json"}
addr = "efSugF3YQFssVfTaRS4Zc1vQnFhFj8q3gpPzYCoPctTdgtVMk"
r = requests.post("https://matrix.api.subscan.io/api/v2/scan/transfers",
    headers=headers, json={"address":addr,"direction":"sent","row":10,"page":0})
data = r.json()
print(r.status_code, json.dumps(data, indent=2)[:1200])
EOF
```

- [ ] **Step 3: Update `fetch_outbound_nft_transfers` in api.py** with the confirmed endpoint and correct response field names. The function must return a `list[str]` of destination addresses.

---

## Task 5: Create scoring.py

**Files:**
- Create: `scoring.py`

- [ ] **Step 1: Write scoring.py**

```python
from __future__ import annotations

from collections import defaultdict

from config import (
    CLUSTER_WINDOW_SECONDS,
    COLLECTOR_MIN_WALLETS,
    DISTRIBUTOR_THRESHOLD,
    DIVERSITY_STDDEV_MIN,
    EXCHANGE_THRESHOLD,
    WALLET_AGE_DAYS,
)
from api import fetch_funder_sent_count


def classify_funder(funder: str, recipient_nonces: list[int], funder_sent_cache: dict) -> str:
    if len(recipient_nonces) >= 2:
        valid = [n for n in recipient_nonces if n is not None]
        if valid:
            mean = sum(valid) / len(valid)
            variance = sum((n - mean) ** 2 for n in valid) / len(valid)
            if variance ** 0.5 >= DIVERSITY_STDDEV_MIN:
                return "EXCHANGE"

    if funder not in funder_sent_cache:
        funder_sent_cache[funder] = fetch_funder_sent_count(funder)

    sent = funder_sent_cache[funder]
    if sent >= EXCHANGE_THRESHOLD:
        return "EXCHANGE"
    elif sent >= DISTRIBUTOR_THRESHOLD:
        return "DISTRIBUTOR"
    return "OPERATOR"


def find_cluster_windows(enriched: list[dict], funder_to_wallets: dict) -> set[str]:
    clustered: set[str] = set()
    addr_to_funded_at = {r["address"]: r.get("funded_at") for r in enriched}

    for funder, wallets in funder_to_wallets.items():
        if len(wallets) < 3:
            continue
        timestamps = []
        for w in wallets:
            ts = addr_to_funded_at.get(w)
            if ts is not None:
                try:
                    timestamps.append((int(ts), w))
                except (ValueError, TypeError):
                    pass

        timestamps.sort()
        for i, (ts_i, addr_i) in enumerate(timestamps):
            window = [addr_i]
            for ts_j, addr_j in timestamps[i + 1:]:
                if ts_j - ts_i <= CLUSTER_WINDOW_SECONDS:
                    window.append(addr_j)
                else:
                    break
            if len(window) >= 3:
                clustered.update(window)

    return clustered


def find_collector_clusters(
    wallet_to_collectors: dict[str, list[str]],
    min_wallets: int = COLLECTOR_MIN_WALLETS,
) -> dict[str, list[str]]:
    """Pure function. Returns {collector_addr: [wallet1, ...]} for collectors
    that received NFT transfers from >= min_wallets distinct holder wallets."""
    collector_to_wallets: dict[str, list[str]] = defaultdict(list)
    for wallet, collectors in wallet_to_collectors.items():
        for collector in collectors:
            if collector:
                collector_to_wallets[collector].append(wallet)
    return {c: ws for c, ws in collector_to_wallets.items() if len(ws) >= min_wallets}


def score_sybil_risk_v2(
    row: dict,
    funder_class: str,
    funder_wallet_count: int,
    in_cluster_window: bool,
    in_collector_cluster: bool,
    claim_timestamp: int | None,
) -> tuple[str, int, str]:
    """Returns (risk_label, risk_score 0-100, reasons_str)."""
    score = 0
    reasons: list[str] = []

    # Signal 1: shared funder weighted by class (max 50 pts)
    weight = {"OPERATOR": 1.0, "DISTRIBUTOR": 0.3, "EXCHANGE": 0.0}.get(funder_class, 0.0)
    if funder_wallet_count >= 2 and weight > 0:
        pts = int(min(50, 15 * funder_wallet_count) * weight)
        if pts > 0:
            score += pts
            reasons.append(f"shared {funder_class.lower()} funder ({funder_wallet_count} wallets)")

    # Signal 2: time-window clustering (25 pts)
    if in_cluster_window:
        score += 25
        reasons.append("funded in burst window (≥3 wallets within 1h)")

    # Signal 3: collector cluster (35 pts)
    if in_collector_cluster:
        score += 35
        reasons.append("transfers NFTs to shared collector")

    # Signal 4: wallet age relative to claim (15 pts)
    funded_at = row.get("funded_at")
    if funded_at is not None and claim_timestamp is not None:
        try:
            age_days = (claim_timestamp - int(funded_at)) / 86400
            if 1 <= age_days < WALLET_AGE_DAYS:
                score += 15
                reasons.append(f"wallet only {int(age_days)}d old at claim time")
        except (ValueError, TypeError):
            pass

    # Signal 5: combined low activity (10 pts)
    nonce = row.get("nonce")
    tx_received = row.get("total_tx_received", 0) or 0
    if nonce is not None and nonce < 3 and tx_received < 10:
        score += 10
        reasons.append("very low activity (nonce<3 and received<10)")

    # Signal 6: very few multiTokens (10 pts)
    total_nft = row.get("total_nft_count")
    if total_nft is not None and total_nft <= 5:
        score += 10
        reasons.append(f"holds only {total_nft} multiToken(s) across all collections")

    score = min(100, score)

    if score >= 60:
        label = "🔴 HIGH"
    elif score >= 35:
        label = "🟡 MEDIUM"
    elif score >= 15:
        label = "🟠 LOW"
    else:
        label = "🟢 CLEAN"

    return label, score, "; ".join(reasons)
```

- [ ] **Step 2: Verify it imports cleanly**

```bash
source venv/bin/activate && python3 -c "import scoring; print('ok')"
```

Expected: `ok`

- [ ] **Step 3: Commit**

```bash
git add scoring.py
git commit -m "Extract scoring module with collector cluster signal"
```

---

## Task 6: Create report.py (HTML report only — network map added in Task 11)

**Files:**
- Create: `report.py`

- [ ] **Step 1: Write report.py** — copy `generate_html_report` out of `sybil_detector.py`, add `collector_address` column to each row, and add a stub for `generate_network_map`:

```python
from __future__ import annotations

import pandas as pd
from datetime import datetime, timezone

from config import COLLECTION_ID


def generate_html_report(df: pd.DataFrame, df_groups: pd.DataFrame, output_path: str) -> None:
    high = len(df[df["sybil_risk"].str.startswith("🔴")])
    medium = len(df[df["sybil_risk"].str.startswith("🟡")])
    low_risk = len(df[df["sybil_risk"].str.startswith("🟠")])
    clean = len(df[df["sybil_risk"].str.startswith("🟢")])
    clusters = len(df_groups)

    rows_html = ""
    for _, r in df.iterrows():
        risk = r["sybil_risk"]
        if "HIGH" in risk:
            cls = "risk-high"
        elif "MEDIUM" in risk:
            cls = "risk-medium"
        elif "LOW" in risk:
            cls = "risk-low"
        else:
            cls = "risk-clean"

        addr = r["address"]
        short = addr[:8] + "…" + addr[-6:]
        funder = r["funder_address"]
        funder_short = (funder[:8] + "…" + funder[-6:]) if funder not in ("—", "high-volume, skipped") else funder
        funder_link = (
            f'<a href="https://matrix.subscan.io/account/{funder}" target="_blank">{funder_short}</a>'
            if funder not in ("—", "high-volume, skipped") else funder_short
        )
        collector = r.get("collector_address", "—")
        collector_cell = (
            f'<a href="https://matrix.subscan.io/account/{collector}" target="_blank">'
            f'{collector[:8]}…{collector[-6:]}</a>'
            if collector != "—" else "—"
        )

        rows_html += f"""
        <tr class="{cls}" data-addr="{addr}" data-funder="{funder}">
          <td><a href="{r['subscan_link']}" target="_blank">{short}</a></td>
          <td class="text-center">{r['token_count']}</td>
          <td>{funder_link}</td>
          <td class="text-center">{r.get('funder_class', '—')}</td>
          <td class="text-center">{r['wallets_sharing_funder']}</td>
          <td>{r['funded_at']}</td>
          <td class="text-center">{r['outgoing_tx_count']}</td>
          <td class="text-center">{r['total_nft_count'] if r['total_nft_count'] is not None else '—'}</td>
          <td class="text-center">{collector_cell}</td>
          <td class="text-center"><span class="badge {cls}">{risk}</span></td>
          <td class="text-center"><strong>{r['risk_score']}</strong></td>
          <td class="reasons">{r['risk_reasons']}</td>
        </tr>"""

    groups_html = ""
    if not df_groups.empty:
        for _, g in df_groups.iterrows():
            fa = g["funder_address"]
            wallets = g["wallet_list"].split(", ")
            wallet_links = " ".join([
                f'<a href="https://matrix.subscan.io/account/{w}" target="_blank">{w[:8]}…</a>'
                for w in wallets
            ])
            fc = g.get("funder_class", "OPERATOR")
            fc_badge = {"OPERATOR": "risk-high", "DISTRIBUTOR": "risk-medium", "EXCHANGE": "risk-clean"}.get(fc, "risk-high")
            groups_html += f"""
            <div class="cluster-card">
              <div class="cluster-header">
                <strong>Funder:</strong>
                <a href="{g['funder_subscan']}" target="_blank">{fa}</a>
                <span class="badge {fc_badge}">{fc}</span>
                <span class="badge risk-high">Controls {g['controlled_wallets']} wallets</span>
              </div>
              <div class="cluster-wallets">{wallet_links}</div>
            </div>"""
    else:
        groups_html = '<p class="muted">No shared-funder clusters detected.</p>'

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Sybil Report — Enjin Collection {COLLECTION_ID}</title>
<style>
  :root {{
    --bg: #0f1117; --surface: #161b22; --surface2: #1c2028;
    --border: #30363d; --text: #e6edf3; --muted: #8b949e; --faint: #484f58;
    --primary: #4f98a3; --high: #f85149; --medium: #d29922; --low: #e3b341; --clean: #3fb950;
    --radius: 8px; --font: 'Inter', 'Segoe UI', system-ui, sans-serif;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ background: var(--bg); color: var(--text); font-family: var(--font); font-size: 14px; line-height: 1.5; }}
  a {{ color: var(--primary); text-decoration: none; }} a:hover {{ text-decoration: underline; }}
  .header {{ background: var(--surface); border-bottom: 1px solid var(--border); padding: 24px 32px; display: flex; align-items: center; gap: 16px; }}
  .logo {{ width: 36px; height: 36px; }}
  .header h1 {{ font-size: 20px; font-weight: 600; }}
  .header p {{ color: var(--muted); font-size: 13px; margin-top: 2px; }}
  .container {{ max-width: 1400px; margin: 0 auto; padding: 24px 32px; }}
  .kpis {{ display: grid; grid-template-columns: repeat(5, 1fr); gap: 12px; margin-bottom: 28px; }}
  .kpi {{ background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 16px 20px; }}
  .kpi-value {{ font-size: 28px; font-weight: 700; }}
  .kpi-label {{ color: var(--muted); font-size: 12px; text-transform: uppercase; letter-spacing: 0.05em; margin-top: 4px; }}
  .kpi.kpi-high .kpi-value {{ color: var(--high); }}
  .kpi.kpi-medium .kpi-value {{ color: var(--medium); }}
  .kpi.kpi-clean .kpi-value {{ color: var(--clean); }}
  h2 {{ font-size: 16px; font-weight: 600; margin-bottom: 14px; padding-bottom: 8px; border-bottom: 1px solid var(--border); }}
  .section {{ margin-bottom: 36px; }}
  .table-wrap {{ overflow-x: auto; border: 1px solid var(--border); border-radius: var(--radius); }}
  table {{ width: 100%; border-collapse: collapse; }}
  th {{ background: var(--surface2); color: var(--muted); font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em; padding: 10px 14px; text-align: left; white-space: nowrap; border-bottom: 1px solid var(--border); position: sticky; top: 0; }}
  td {{ padding: 9px 14px; border-bottom: 1px solid var(--border); vertical-align: middle; white-space: nowrap; }}
  tr:last-child td {{ border-bottom: none; }}
  tr.risk-high {{ background: rgba(248,81,73,0.05); }}
  tr.risk-medium {{ background: rgba(210,153,34,0.05); }}
  .text-center {{ text-align: center; }}
  .badge {{ display: inline-block; padding: 2px 8px; border-radius: 12px; font-size: 12px; font-weight: 500; }}
  .badge.risk-high {{ background: rgba(248,81,73,0.15); color: var(--high); }}
  .badge.risk-medium {{ background: rgba(210,153,34,0.15); color: var(--medium); }}
  .badge.risk-low {{ background: rgba(227,179,65,0.12); color: var(--low); }}
  .badge.risk-clean {{ background: rgba(63,185,80,0.12); color: var(--clean); }}
  .reasons {{ color: var(--muted); font-size: 12px; white-space: normal; min-width: 180px; }}
  .muted {{ color: var(--muted); }}
  .search-bar {{ margin-bottom: 16px; }}
  .search-bar input {{
    background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
    color: var(--text); padding: 8px 14px; width: 360px; font-size: 13px;
  }}
  .search-bar input:focus {{ outline: 2px solid var(--primary); border-color: transparent; }}
  .cluster-card {{ background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px 18px; margin-bottom: 10px; }}
  .cluster-header {{ display: flex; align-items: center; gap: 10px; margin-bottom: 8px; flex-wrap: wrap; }}
  .cluster-wallets {{ display: flex; flex-wrap: wrap; gap: 8px; margin-top: 6px; }}
  .cluster-wallets a {{ background: var(--surface2); border: 1px solid var(--border); border-radius: 4px; padding: 3px 8px; font-size: 12px; font-family: monospace; }}
  .footer {{ color: var(--faint); font-size: 12px; padding: 24px 32px; border-top: 1px solid var(--border); text-align: center; }}
  @media (max-width: 768px) {{ .kpis {{ grid-template-columns: repeat(2, 1fr); }} .container {{ padding: 16px; }} }}
</style>
</head>
<body>
<header class="header">
  <svg class="logo" viewBox="0 0 36 36" fill="none">
    <rect width="36" height="36" rx="8" fill="#4f98a3" opacity="0.15"/>
    <path d="M18 6L30 12V24L18 30L6 24V12L18 6Z" stroke="#4f98a3" stroke-width="2" fill="none"/>
    <path d="M18 6V30M6 12L30 24M30 12L6 24" stroke="#4f98a3" stroke-width="1" opacity="0.5"/>
  </svg>
  <div>
    <h1>Sybil Detector — Collection {COLLECTION_ID}</h1>
    <p>Enjin Matrixchain &nbsp;·&nbsp; Generated {datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")} &nbsp;·&nbsp; <a href="https://matrix.subscan.io/multitoken_collection/{COLLECTION_ID}" target="_blank">View on Subscan ↗</a></p>
  </div>
</header>
<div class="container">
  <div class="kpis">
    <div class="kpi kpi-high"><div class="kpi-value">{high}</div><div class="kpi-label">🔴 High Risk</div></div>
    <div class="kpi kpi-medium"><div class="kpi-value">{medium}</div><div class="kpi-label">🟡 Medium Risk</div></div>
    <div class="kpi"><div class="kpi-value">{low_risk}</div><div class="kpi-label">🟠 Low Risk</div></div>
    <div class="kpi kpi-clean"><div class="kpi-value">{clean}</div><div class="kpi-label">🟢 Clean</div></div>
    <div class="kpi"><div class="kpi-value">{clusters}</div><div class="kpi-label">⛓ Shared Funder Clusters</div></div>
  </div>
  <div class="section">
    <h2>⛓ Sybil Clusters (Shared Funder Wallets)</h2>
    {groups_html}
  </div>
  <div class="section">
    <h2>📋 All Holders — Risk Ranking</h2>
    <div class="search-bar">
      <input type="text" id="searchInput" placeholder="Filter by address, funder, or risk level…" oninput="filterTable()">
    </div>
    <div class="table-wrap">
      <table id="holdersTable">
        <thead>
          <tr>
            <th>Wallet Address</th>
            <th class="text-center">Tokens Held</th>
            <th>Funder Wallet</th>
            <th class="text-center">Funder Type</th>
            <th class="text-center">Wallets Sharing Funder</th>
            <th>Funded At</th>
            <th class="text-center">Outgoing TXs</th>
            <th class="text-center">Total MultiTokens</th>
            <th class="text-center">Collector Wallet</th>
            <th>Risk Level</th>
            <th class="text-center">Score</th>
            <th>Reasons</th>
          </tr>
        </thead>
        <tbody>{rows_html}</tbody>
      </table>
    </div>
  </div>
</div>
<footer class="footer">
  Sybil analysis based on funding graph topology. Signals: shared OPERATOR funder, burst funding window, collector cluster, new wallet at claim time, low activity, single-collection holdings. Always manually verify before taking action.
</footer>
<script>
function filterTable() {{
  const q = document.getElementById('searchInput').value.toLowerCase();
  document.querySelectorAll('#holdersTable tbody tr').forEach(row => {{
    const text = row.textContent.toLowerCase();
    const addr = (row.dataset.addr || '').toLowerCase();
    const funder = (row.dataset.funder || '').toLowerCase();
    row.style.display = (text.includes(q) || addr.includes(q) || funder.includes(q)) ? '' : 'none';
  }});
}}
</script>
</body>
</html>"""

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html)


def generate_network_map(
    df: pd.DataFrame,
    df_groups: pd.DataFrame,
    collector_to_wallets: dict[str, list[str]],
    output_path: str,
) -> None:
    """Stub — implemented in Task 11."""
    pass
```

- [ ] **Step 2: Verify import**

```bash
source venv/bin/activate && python3 -c "import report; print('ok')"
```

Expected: `ok`

- [ ] **Step 3: Commit**

```bash
git add report.py
git commit -m "Extract report module with collector_address column"
```

---

## Task 7: Slim down sybil_detector.py to thin orchestrator

**Files:**
- Modify: `sybil_detector.py`

- [ ] **Step 1: Replace the entire content of sybil_detector.py**

```python
#!/usr/bin/env python3
"""
Enjin Matrixchain — Sybil Wallet Detector for NFT Collection
Detects wallets likely controlled by the same person via funding graph analysis.

Usage:
    pip install requests pandas tqdm python-dotenv
    python sybil_detector.py
    python sybil_detector.py --refresh

Output (written to reports/ with timestamp versioning):
    sybil_report_YYYYMMDD_HHMMSS.csv    — All holders with sybil risk scoring
    sybil_groups_YYYYMMDD_HHMMSS.csv    — Grouped suspicious wallet clusters
    sybil_report_YYYYMMDD_HHMMSS.html   — Interactive HTML report
    sybil_network_YYYYMMDD_HHMMSS.html  — D3.js network/bubble map
"""

from __future__ import annotations

import argparse
import json
import os
import time
from collections import defaultdict
from datetime import datetime, timezone

import pandas as pd
from tqdm import tqdm

from api import (
    fetch_account_info,
    fetch_all_holders,
    fetch_multitoken_count,
    fetch_outbound_nft_transfers,
    fetch_true_first_funder,
    load_cache,
    save_cache,
)
from config import COLLECTION_ID, REQUEST_DELAY, SUBSCAN_BASE
from report import generate_html_report, generate_network_map
from scoring import (
    classify_funder,
    find_cluster_windows,
    find_collector_clusters,
    score_sybil_risk_v2,
)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--refresh", action="store_true", help="Ignore cache and re-fetch all wallet data")
    args = parser.parse_args()

    cache = {} if args.refresh else load_cache()

    version = datetime.now().strftime("%Y%m%d_%H%M%S")
    reports_dir = "reports"
    os.makedirs(reports_dir, exist_ok=True)

    print("=" * 60)
    print("  Enjin Matrixchain — Sybil Detector")
    print(f"  Collection: {COLLECTION_ID}")
    print(f"  API Base:   {SUBSCAN_BASE}")
    print("=" * 60)

    # ── Step 1: Get all holders ──────────────────
    holders_raw = fetch_all_holders(COLLECTION_ID)
    if not holders_raw:
        print("\n❌ No holders found. Check the collection ID or API availability.")
        return

    holders = []
    for h in holders_raw:
        addr = (h.get("holder") or {}).get("address") or h.get("address")
        if addr:
            holders.append({
                "address": addr,
                "token_count": h.get("balance") or h.get("token_count") or h.get("count") or 1,
                "token_ids": h.get("token_ids") or h.get("tokens") or [],
            })

    seen: set[str] = set()
    unique_holders = []
    for h in holders:
        if h["address"] not in seen:
            seen.add(h["address"])
            unique_holders.append(h)
    holders = unique_holders

    print(f"\n🔍 Analysing {len(holders)} unique holder wallets...")

    # ── Step 2 & 3: Enrich each holder ───────────
    enriched = []
    cache_hits = 0
    for holder in tqdm(holders, desc="  Fetching wallet data"):
        addr = holder["address"]
        if addr in cache:
            cached = cache[addr].copy()
            cached["token_count"] = holder["token_count"]
            enriched.append(cached)
            cache_hits += 1
            continue

        funder_info = fetch_true_first_funder(addr)
        time.sleep(REQUEST_DELAY)
        account_info = fetch_account_info(addr)
        time.sleep(REQUEST_DELAY)
        multitoken_count = fetch_multitoken_count(addr)
        time.sleep(REQUEST_DELAY)

        row = {
            "address": addr,
            "token_count": holder["token_count"],
            **funder_info,
            **account_info,
            "total_nft_count": multitoken_count,
        }
        enriched.append(row)
        cache[addr] = row

    save_cache(cache)
    if cache_hits:
        print(f"  💾 Used cache for {cache_hits}/{len(holders)} wallets")

    # ── Step 4: Fetch outbound NFT transfers (collector signal) ──
    print("\n🔎 Fetching outbound NFT transfers for collector detection...")
    wallet_to_collectors: dict[str, list[str]] = {}
    for row in tqdm(enriched, desc="  Outbound transfers"):
        addr = row["address"]
        if "outbound_collectors" in row:
            wallet_to_collectors[addr] = row["outbound_collectors"]
        else:
            collectors = fetch_outbound_nft_transfers(addr, COLLECTION_ID)
            time.sleep(REQUEST_DELAY)
            wallet_to_collectors[addr] = collectors
            row["outbound_collectors"] = collectors
            cache[addr] = row

    save_cache(cache)

    collector_to_wallets = find_collector_clusters(wallet_to_collectors)
    wallets_in_collector_cluster = {
        w for wallets in collector_to_wallets.values() for w in wallets
    }

    # ── Step 5: Build funding graph ───────────────
    print("\n📊 Building funding graph & classifying funders...")
    funder_to_wallets: dict[str, list[str]] = defaultdict(list)
    for row in enriched:
        funder = row.get("funder")
        if funder:
            funder_to_wallets[funder].append(row["address"])

    funder_sent_cache: dict[str, int] = {}
    addr_to_nonce = {r["address"]: r.get("nonce") for r in enriched}
    funder_classes: dict[str, str] = {}
    for funder, wallets in funder_to_wallets.items():
        recipient_nonces = [addr_to_nonce.get(w) for w in wallets]
        funder_classes[funder] = classify_funder(funder, recipient_nonces, funder_sent_cache)
        time.sleep(REQUEST_DELAY)

    operator_funders = {f: ws for f, ws in funder_to_wallets.items() if funder_classes.get(f) == "OPERATOR"}
    clustered_wallets = find_cluster_windows(enriched, operator_funders)

    all_ts = []
    for row in enriched:
        ts = row.get("funded_at")
        if ts:
            try:
                all_ts.append(int(ts))
            except (ValueError, TypeError):
                pass
    claim_timestamp = sorted(all_ts)[len(all_ts) // 2] if all_ts else None

    # ── Step 6: Score each wallet ──────────────────
    results = []
    for row in enriched:
        funder = row.get("funder")
        funder_count = len(funder_to_wallets.get(funder, [])) if funder else 0
        funder_class = funder_classes.get(funder, "OPERATOR") if funder else "OPERATOR"
        in_cluster = row["address"] in clustered_wallets
        in_collector = row["address"] in wallets_in_collector_cluster
        collector_addr = next(
            (c for c, ws in collector_to_wallets.items() if row["address"] in ws), None
        )

        label, score, reasons = score_sybil_risk_v2(
            row, funder_class, funder_count, in_cluster, in_collector, claim_timestamp
        )

        funded_at_str = ""
        if row.get("funded_at"):
            try:
                funded_at_str = datetime.fromtimestamp(int(row["funded_at"]), timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            except Exception:
                funded_at_str = str(row["funded_at"])

        funder_skipped = row.get("funder_skipped", False)
        results.append({
            "address": row["address"],
            "token_count": row["token_count"],
            "funder_address": funder or ("high-volume, skipped" if funder_skipped else "—"),
            "funder_class": funder_class if funder else ("high-volume" if funder_skipped else "—"),
            "wallets_sharing_funder": funder_count,
            "funded_at": funded_at_str,
            "outgoing_tx_count": row.get("nonce") or 0,
            "total_tx_received": row.get("total_tx_received") or 0,
            "total_nft_count": row.get("total_nft_count"),
            "collector_address": collector_addr or "—",
            "in_cluster_window": in_cluster,
            "sybil_risk": label,
            "risk_score": score,
            "risk_reasons": reasons,
            "subscan_link": f"https://matrix.subscan.io/account/{row['address']}",
        })

    df = pd.DataFrame(results)
    df.sort_values("risk_score", ascending=False, inplace=True)

    # ── Step 7: Build sybil groups ─────────────────
    group_rows = []
    for funder, wallets in funder_to_wallets.items():
        if len(wallets) >= 2:
            group_rows.append({
                "funder_address": funder,
                "funder_class": funder_classes.get(funder, "OPERATOR"),
                "controlled_wallets": len(wallets),
                "wallet_list": ", ".join(wallets),
                "funder_subscan": f"https://matrix.subscan.io/account/{funder}",
            })
    df_groups = (
        pd.DataFrame(group_rows).sort_values("controlled_wallets", ascending=False)
        if group_rows else pd.DataFrame()
    )

    # ── Step 8: Export CSV ─────────────────────────
    report_csv  = os.path.join(reports_dir, f"sybil_report_{version}.csv")
    groups_csv  = os.path.join(reports_dir, f"sybil_groups_{version}.csv")
    report_html = os.path.join(reports_dir, f"sybil_report_{version}.html")
    network_html = os.path.join(reports_dir, f"sybil_network_{version}.html")

    df.to_csv(report_csv, index=False)
    df_groups.to_csv(groups_csv, index=False)
    print(f"\n✅ Exported {report_csv} ({len(df)} rows)")
    print(f"✅ Exported {groups_csv} ({len(df_groups)} rows)")

    # ── Step 9: Print summary ──────────────────────
    print("\n" + "=" * 60)
    print("  SUMMARY")
    print("=" * 60)
    for label, cnt in df["sybil_risk"].value_counts().items():
        print(f"  {label}: {cnt} wallets")
    print(f"\n  Shared funder clusters:   {len(df_groups)}")
    print(f"  Collector clusters:       {len(collector_to_wallets)}")
    print(f"  Total wallets analysed:   {len(df)}")

    # Known sybil validation
    known_sybils_path = "tests/fixtures/known_sybils.json"
    if os.path.exists(known_sybils_path):
        with open(known_sybils_path) as f:
            known = set(json.load(f))
        covered = df[df["address"].isin(known) & (df["risk_score"] >= 35)]
        missed = known - set(covered["address"])
        print(f"\n  🎯 Known sybil coverage: {len(covered)}/{len(known)} scored MEDIUM or above")
        if missed:
            for m in sorted(missed):
                print(f"     ⚠  Missed: {m}")

    if not df_groups.empty:
        print("\n  TOP SUSPICIOUS CLUSTERS:")
        for _, row in df_groups.head(10).iterrows():
            print(f"    Funder: {row['funder_address']}")
            print(f"    Controls {row['controlled_wallets']} claimant wallets")
            print(f"    → {row['funder_subscan']}")
            print()

    # ── Step 10: Generate reports ──────────────────
    generate_html_report(df, df_groups, report_html)
    print(f"✅ HTML report saved: {report_html}")

    generate_network_map(df, df_groups, collector_to_wallets, network_html)
    print(f"✅ Network map saved:  {network_html}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Verify it imports cleanly (no API calls)**

```bash
source venv/bin/activate && python3 -c "import sybil_detector; print('ok')"
```

Expected: `ok`

- [ ] **Step 3: Commit**

```bash
git add sybil_detector.py
git commit -m "Slim sybil_detector.py to thin orchestrator"
```

---

## Task 8: Write test_api.py

**Files:**
- Create: `tests/fixtures/transfers_response.json`
- Modify: `tests/test_api.py`

- [ ] **Step 1: Create transfers fixture**

Create `tests/fixtures/transfers_response.json`:

```json
{
  "code": 0,
  "data": {
    "count": 3,
    "transfers": [
      {"from": "efFunder1", "block_timestamp": 1694000100, "hash": "0xaaa"},
      {"from": "efFunder1", "block_timestamp": 1694000050, "hash": "0xbbb"},
      {"from": "efFunder1", "block_timestamp": 1694000000, "hash": "0xccc"}
    ]
  }
}
```

- [ ] **Step 2: Write the failing tests**

Replace `tests/test_api.py` with:

```python
import json
import pytest
from unittest.mock import patch, MagicMock

import api


def _mock_response(payload: dict, status: int = 200) -> MagicMock:
    m = MagicMock()
    m.status_code = status
    m.json.return_value = payload
    m.raise_for_status = MagicMock()
    return m


class TestPost:
    def test_success_returns_data(self):
        payload = {"code": 0, "data": {"count": 5}}
        with patch("api.requests.post", return_value=_mock_response(payload)):
            result = api.post("/test", {})
        assert result == {"count": 5}

    def test_rate_limited_retries(self):
        rate_limited = {"code": 20008, "message": "rate limited"}
        success = {"code": 0, "data": {"ok": True}}
        responses = [_mock_response(rate_limited), _mock_response(rate_limited), _mock_response(success)]
        with patch("api.requests.post", side_effect=responses), patch("api.time.sleep"):
            result = api.post("/test", {})
        assert result == {"ok": True}

    def test_api_error_returns_empty(self):
        payload = {"code": 400, "message": "bad request"}
        with patch("api.requests.post", return_value=_mock_response(payload)):
            result = api.post("/test", {})
        assert result == {}


class TestCache:
    def test_load_cache_missing_file(self, tmp_path, monkeypatch):
        monkeypatch.setattr("api.CACHE_FILE", str(tmp_path / "nonexistent.json"))
        assert api.load_cache() == {}

    def test_load_cache_corrupted(self, tmp_path, monkeypatch):
        f = tmp_path / "cache.json"
        f.write_text("not json {{{")
        monkeypatch.setattr("api.CACHE_FILE", str(f))
        assert api.load_cache() == {}

    def test_save_and_load_roundtrip(self, tmp_path, monkeypatch):
        f = tmp_path / "cache.json"
        monkeypatch.setattr("api.CACHE_FILE", str(f))
        data = {"efABC": {"nonce": 5, "funder": "efXYZ"}}
        api.save_cache(data)
        assert api.load_cache() == data


class TestFetchTrueFirstFunder:
    def test_high_volume_wallet_skipped(self):
        # tx_count=2100 → last_page=20 >= API_PAGE_LIMIT → skipped
        count_response = {"code": 0, "data": {"count": 2100, "transfers": []}}
        with patch("api.requests.post", return_value=_mock_response(count_response)):
            result = api.fetch_true_first_funder("efBigWallet")
        assert result["funder"] is None
        assert result["funder_skipped"] is True
        assert result["total_tx_received"] == 2100

    def test_normal_wallet_returns_oldest_funder(self):
        count_resp = {"code": 0, "data": {"count": 3, "transfers": []}}
        page_resp = {
            "code": 0,
            "data": {
                "count": 3,
                "transfers": [
                    {"from": "efFunder1", "block_timestamp": 1694000100, "hash": "0xaaa"},
                    {"from": "efFunder1", "block_timestamp": 1694000050, "hash": "0xbbb"},
                    {"from": "efFunder1", "block_timestamp": 1694000000, "hash": "0xccc"},
                ],
            },
        }
        with patch("api.requests.post", side_effect=[
            _mock_response(count_resp), _mock_response(page_resp)
        ]), patch("api.time.sleep"):
            result = api.fetch_true_first_funder("efSmallWallet")
        assert result["funder"] == "efFunder1"
        assert result["funded_at"] == 1694000000
        assert result["total_tx_received"] == 3

    def test_zero_received_returns_none(self):
        count_resp = {"code": 0, "data": {"count": 0, "transfers": []}}
        with patch("api.requests.post", return_value=_mock_response(count_resp)):
            result = api.fetch_true_first_funder("efNewWallet")
        assert result == {"funder": None, "funded_at": None, "total_tx_received": 0}
```

- [ ] **Step 3: Run tests and confirm they pass**

```bash
source venv/bin/activate && pytest tests/test_api.py -v
```

Expected: all tests `PASSED`.

- [ ] **Step 4: Commit**

```bash
git add tests/test_api.py tests/fixtures/transfers_response.json
git commit -m "Add test_api.py with mocked HTTP tests"
```

---

## Task 9: Write test_scoring.py

**Files:**
- Modify: `tests/test_scoring.py`
- Create: `tests/fixtures/known_sybils.json`

- [ ] **Step 1: Create the known_sybils.json fixture**

Create `tests/fixtures/known_sybils.json`:

```json
[
  "efSugF3YQFssVfTaRS4Zc1vQnFhFj8q3gpPzYCoPctTdgtVMk",
  "efQhraihnDYzDoyTbEFJ4Pky8YZwrxzyzfhoCckwHddzpgund",
  "efTNPV8seEASdXBGowKE5Fn2mJNcYpK9Lgpq7mAn5CFyywY5c",
  "efS1qm3NX2C1QemZuaLCXGZoQepueLV7Zxmy6h88sxL8VLvhj",
  "efQZoPguHy5BkVfdPaoLH19wJrsmkCpXe9U4PLQEh6UQXqCnA",
  "efTHUmCCPFqTj3qybgxdFeYB3nAVj3yeCxt1JPdSWuMtGvSkN",
  "efQCLHKSGuQRr1t7vVQpRDdnPeKe8M3vsVinoBHzh5Niaxdxb",
  "efRsWbe3JXxuhm75bYfcrz6uxKfvNRf9RXCL94fZEnGjKFbLS",
  "efSmgyF2o7TLkP8jjnL3CcC8F1SBH4gtyMUZ9NPQDjT2J2Nn6",
  "efUKbYFD3aHxvJZeKXNTYSNp91AV5acZMiJBibudy17PL1z4c",
  "efSvHXtyedXfTCameXLVEB3QBVGCJCNUHgRzLWDXmvUL9Bwm4",
  "efTg1H6QYYmLUt4DRK4PLmEbTEZcaDfyMGotyn8MT9pfDiNzT",
  "efSueC8MKJDCzpe6qM6sjwVRNuoxUTZpixRMgcVsyFd9y8aAH",
  "efQFW4PhQLqsgzKFQbe73bEKt8zgop14ZG3X2f2s71kEiDykJ",
  "efQhDBxJ4KGMKm7p254PZmpHqnifHYaDrGLaFDNQ52ZjhmDMa",
  "efPFVfXGhyK6aBvpiVDRoqwkdbAEQSVGVYMFvgnLqtFpkuRju"
]
```

- [ ] **Step 2: Write test_scoring.py**

Replace `tests/test_scoring.py` with:

```python
import json
import os
from unittest.mock import patch

import pytest

from scoring import (
    classify_funder,
    find_cluster_windows,
    find_collector_clusters,
    score_sybil_risk_v2,
)

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")


# ── classify_funder ───────────────────────────────────────────────────────────

class TestClassifyFunder:
    def test_exchange_by_nonce_diversity(self):
        """High stddev in recipient nonces → EXCHANGE (no API call)."""
        cache: dict = {}
        result = classify_funder("efFunder", [1, 100, 200, 5, 150], cache)
        assert result == "EXCHANGE"
        assert cache == {}

    def test_operator_low_volume(self):
        cache = {"efFunder": 10}
        assert classify_funder("efFunder", [2, 3, 4], cache) == "OPERATOR"

    def test_distributor_mid_volume(self):
        cache = {"efFunder": 75}
        assert classify_funder("efFunder", [2, 3, 4], cache) == "DISTRIBUTOR"

    def test_exchange_high_volume(self):
        cache = {"efFunder": 600}
        assert classify_funder("efFunder", [2, 3, 4], cache) == "EXCHANGE"

    def test_fetches_sent_count_when_not_cached(self):
        """classify_funder calls fetch_funder_sent_count when funder not in cache."""
        cache: dict = {}
        with patch("scoring.fetch_funder_sent_count", return_value=10) as mock_fetch:
            result = classify_funder("efUnknown", [2, 3, 4], cache)
        mock_fetch.assert_called_once_with("efUnknown")
        assert result == "OPERATOR"
        assert cache["efUnknown"] == 10


# ── find_collector_clusters ───────────────────────────────────────────────────

class TestFindCollectorClusters:
    def test_returns_cluster_when_threshold_met(self):
        wallet_to_collectors = {
            "efW1": ["efCollector"],
            "efW2": ["efCollector"],
            "efW3": ["efCollector"],
        }
        result = find_collector_clusters(wallet_to_collectors, min_wallets=3)
        assert "efCollector" in result
        assert set(result["efCollector"]) == {"efW1", "efW2", "efW3"}

    def test_excludes_collector_below_threshold(self):
        wallet_to_collectors = {
            "efW1": ["efCollector"],
            "efW2": ["efCollector"],
        }
        result = find_collector_clusters(wallet_to_collectors, min_wallets=3)
        assert result == {}

    def test_handles_empty_collector_lists(self):
        wallet_to_collectors = {"efW1": [], "efW2": [], "efW3": []}
        assert find_collector_clusters(wallet_to_collectors) == {}

    def test_multiple_collectors(self):
        wallet_to_collectors = {
            "efW1": ["efColA"],
            "efW2": ["efColA"],
            "efW3": ["efColA"],
            "efW4": ["efColB"],
            "efW5": ["efColB"],
            "efW6": ["efColB"],
        }
        result = find_collector_clusters(wallet_to_collectors, min_wallets=3)
        assert set(result.keys()) == {"efColA", "efColB"}

    def test_ignores_none_collectors(self):
        wallet_to_collectors = {
            "efW1": [None, "efCollector"],
            "efW2": [None, "efCollector"],
            "efW3": [None, "efCollector"],
        }
        result = find_collector_clusters(wallet_to_collectors, min_wallets=3)
        assert "efCollector" in result
        assert None not in result


# ── score_sybil_risk_v2 ───────────────────────────────────────────────────────

def _clean_row(address="efTest"):
    return {
        "address": address,
        "funded_at": None,
        "nonce": 50,
        "total_tx_received": 100,
        "total_nft_count": 50,
    }


class TestScoreSybilRisk:
    def test_clean_wallet_scores_zero(self):
        label, score, reasons = score_sybil_risk_v2(_clean_row(), "EXCHANGE", 0, False, False, None)
        assert score == 0
        assert label == "🟢 CLEAN"
        assert reasons == ""

    def test_shared_operator_funder_5_wallets(self):
        # min(50, 15*5) * 1.0 = 50
        label, score, reasons = score_sybil_risk_v2(_clean_row(), "OPERATOR", 5, False, False, None)
        assert score == 50
        assert label == "🟡 MEDIUM"
        assert "shared operator funder" in reasons

    def test_shared_distributor_funder_weighted(self):
        # min(50, 15*5) * 0.3 = 15
        label, score, reasons = score_sybil_risk_v2(_clean_row(), "DISTRIBUTOR", 5, False, False, None)
        assert score == 15
        assert label == "🟠 LOW"

    def test_collector_cluster_adds_35_pts(self):
        label, score, reasons = score_sybil_risk_v2(_clean_row(), "OPERATOR", 0, False, True, None)
        assert score == 35
        assert label == "🟡 MEDIUM"
        assert "shared collector" in reasons

    def test_burst_window_adds_25_pts(self):
        label, score, reasons = score_sybil_risk_v2(_clean_row(), "OPERATOR", 0, True, False, None)
        assert score == 25
        assert label == "🟠 LOW"

    def test_low_activity_adds_10_pts(self):
        row = {**_clean_row(), "nonce": 2, "total_tx_received": 5}
        label, score, reasons = score_sybil_risk_v2(row, "OPERATOR", 0, False, False, None)
        assert score == 10
        assert "very low activity" in reasons

    def test_few_nfts_adds_10_pts(self):
        row = {**_clean_row(), "total_nft_count": 3}
        label, score, reasons = score_sybil_risk_v2(row, "OPERATOR", 0, False, False, None)
        assert score == 10
        assert "multiToken" in reasons

    def test_score_capped_at_100(self):
        row = {**_clean_row(), "funded_at": 1000000, "nonce": 1, "total_tx_received": 2, "total_nft_count": 1}
        # funder 50 + burst 25 + collector 35 + age 15 + activity 10 + nft 10 = 145 → capped 100
        claim_ts = 1000000 + 15 * 86400
        label, score, reasons = score_sybil_risk_v2(row, "OPERATOR", 5, True, True, claim_ts)
        assert score == 100
        assert label == "🔴 HIGH"

    def test_wallet_age_0_days_no_signal(self):
        row = {**_clean_row(), "funded_at": 1000000}
        _, _, reasons = score_sybil_risk_v2(row, "OPERATOR", 0, False, False, 1000000)
        assert "wallet only" not in reasons

    def test_wallet_age_1_day_fires(self):
        row = {**_clean_row(), "funded_at": 1000000}
        claim_ts = 1000000 + 86400
        _, _, reasons = score_sybil_risk_v2(row, "OPERATOR", 0, False, False, claim_ts)
        assert "wallet only 1d old" in reasons

    def test_wallet_age_30_days_no_signal(self):
        row = {**_clean_row(), "funded_at": 1000000}
        claim_ts = 1000000 + 30 * 86400
        _, _, reasons = score_sybil_risk_v2(row, "OPERATOR", 0, False, False, claim_ts)
        assert "wallet only" not in reasons


# ── find_cluster_windows ──────────────────────────────────────────────────────

class TestFindClusterWindows:
    def test_three_wallets_within_window_clustered(self):
        enriched = [
            {"address": "efW1", "funded_at": 1000000},
            {"address": "efW2", "funded_at": 1000100},
            {"address": "efW3", "funded_at": 1000200},
            {"address": "efW4", "funded_at": 1010000},  # outside window
        ]
        funder_to_wallets = {"efF1": ["efW1", "efW2", "efW3", "efW4"]}
        result = find_cluster_windows(enriched, funder_to_wallets)
        assert {"efW1", "efW2", "efW3"}.issubset(result)
        assert "efW4" not in result

    def test_fewer_than_3_wallets_not_clustered(self):
        enriched = [
            {"address": "efW1", "funded_at": 1000000},
            {"address": "efW2", "funded_at": 1000100},
        ]
        funder_to_wallets = {"efF1": ["efW1", "efW2"]}
        result = find_cluster_windows(enriched, funder_to_wallets)
        assert result == set()
```

- [ ] **Step 3: Run tests and confirm they all pass**

```bash
source venv/bin/activate && pytest tests/test_scoring.py -v
```

Expected: all tests `PASSED`.

- [ ] **Step 4: Commit**

```bash
git add tests/test_scoring.py tests/fixtures/known_sybils.json
git commit -m "Add test_scoring.py and known_sybils fixture"
```

---

## Task 10: Generate known_sybils_enriched.json fixture (requires live API)

This one-time step builds the pre-built enriched data for all 16 known sybil wallets so the coverage test can run without live API calls.

**Files:**
- Create: `tests/fixtures/known_sybils_enriched.json`

- [ ] **Step 1: Run the fixture builder** (requires `.env` with valid API key)

```bash
source venv/bin/activate && python3 - <<'EOF'
import json, time
from api import fetch_true_first_funder, fetch_account_info, fetch_multitoken_count, fetch_outbound_nft_transfers
from config import COLLECTION_ID, REQUEST_DELAY

with open("tests/fixtures/known_sybils.json") as f:
    addresses = json.load(f)

enriched = []
for addr in addresses:
    print(f"Fetching {addr[:16]}...")
    funder_info = fetch_true_first_funder(addr)
    time.sleep(REQUEST_DELAY)
    account_info = fetch_account_info(addr)
    time.sleep(REQUEST_DELAY)
    nft_count = fetch_multitoken_count(addr)
    time.sleep(REQUEST_DELAY)
    collectors = fetch_outbound_nft_transfers(addr, COLLECTION_ID)
    time.sleep(REQUEST_DELAY)
    row = {
        "address": addr,
        "token_count": 1,
        **funder_info,
        **account_info,
        "total_nft_count": nft_count,
        "outbound_collectors": collectors,
    }
    enriched.append(row)
    print(f"  → funder={row.get('funder','?')}, nonce={row.get('nonce','?')}")

with open("tests/fixtures/known_sybils_enriched.json", "w") as f:
    json.dump(enriched, f, indent=2)
print("Done. Saved tests/fixtures/known_sybils_enriched.json")
EOF
```

- [ ] **Step 2: Add coverage test to test_scoring.py** — append this class at the end of `tests/test_scoring.py`:

```python
class TestKnownSybilCoverage:
    def test_all_known_sybils_score_medium_or_above(self):
        """All 16 confirmed sybil wallets must score >= 35 (MEDIUM threshold)."""
        fixture_path = os.path.join(FIXTURES, "known_sybils_enriched.json")
        if not os.path.exists(fixture_path):
            pytest.skip("known_sybils_enriched.json not yet generated — run Task 10 Step 1")

        with open(fixture_path) as f:
            enriched = json.load(f)

        # Build wallet_to_collectors from fixture
        wallet_to_collectors = {r["address"]: r.get("outbound_collectors", []) for r in enriched}
        collector_to_wallets = find_collector_clusters(wallet_to_collectors)
        wallets_in_collector_cluster = {w for ws in collector_to_wallets.values() for w in ws}

        # Build a minimal funder graph
        from collections import defaultdict
        funder_to_wallets: dict = defaultdict(list)
        for row in enriched:
            if row.get("funder"):
                funder_to_wallets[row["funder"]].append(row["address"])

        # Use OPERATOR class for all funders in this fixture (conservative)
        funder_classes = {f: "OPERATOR" for f in funder_to_wallets}
        clustered = find_cluster_windows(enriched, funder_to_wallets)

        all_ts = [int(r["funded_at"]) for r in enriched if r.get("funded_at")]
        claim_ts = sorted(all_ts)[len(all_ts) // 2] if all_ts else None

        failed = []
        for row in enriched:
            funder = row.get("funder")
            funder_count = len(funder_to_wallets.get(funder, [])) if funder else 0
            funder_class = funder_classes.get(funder, "OPERATOR") if funder else "OPERATOR"
            in_cluster = row["address"] in clustered
            in_collector = row["address"] in wallets_in_collector_cluster

            _, score, _ = score_sybil_risk_v2(
                row, funder_class, funder_count, in_cluster, in_collector, claim_ts
            )
            if score < 35:
                failed.append((row["address"], score))

        assert failed == [], f"Wallets scored below MEDIUM: {failed}"
```

- [ ] **Step 3: Run the coverage test**

```bash
source venv/bin/activate && pytest tests/test_scoring.py::TestKnownSybilCoverage -v
```

Expected: `PASSED`. If any wallets miss, investigate their cache data — they may lack funder info (high-volume skip) or outbound collectors. Adjust `COLLECTOR_MIN_WALLETS` or add signals as needed.

- [ ] **Step 4: Commit**

```bash
git add tests/fixtures/known_sybils_enriched.json tests/test_scoring.py
git commit -m "Add known_sybils_enriched fixture and coverage test"
```

---

## Task 11: Implement generate_network_map in report.py

**Files:**
- Modify: `report.py` — replace the `generate_network_map` stub

- [ ] **Step 1: Replace the stub with the full implementation**

Find this in `report.py`:

```python
def generate_network_map(
    df: pd.DataFrame,
    df_groups: pd.DataFrame,
    collector_to_wallets: dict[str, list[str]],
    output_path: str,
) -> None:
    """Stub — implemented in Task 11."""
    pass
```

Replace with:

```python
def generate_network_map(
    df: pd.DataFrame,
    df_groups: pd.DataFrame,
    collector_to_wallets: dict[str, list[str]],
    output_path: str,
) -> None:
    """Generates a self-contained D3.js force-directed network map HTML file."""
    import json as _json

    nodes = []
    edges = []
    seen_nodes: set[str] = set()

    def add_node(node_id: str, node_type: str, **attrs):
        if node_id not in seen_nodes:
            seen_nodes.add(node_id)
            nodes.append({"id": node_id, "type": node_type, **attrs})

    # Add holder nodes
    for _, r in df.iterrows():
        risk_label = r["sybil_risk"]
        if "HIGH" in risk_label:
            level = "HIGH"
        elif "MEDIUM" in risk_label:
            level = "MEDIUM"
        elif "LOW" in risk_label:
            level = "LOW"
        else:
            level = "CLEAN"
        add_node(
            r["address"],
            "holder",
            risk_score=int(r["risk_score"]),
            risk_label=level,
            reasons=str(r.get("risk_reasons", "")),
            short=r["address"][:8] + "…" + r["address"][-6:],
        )

    # Add funder hub nodes and edges
    if not df_groups.empty:
        for _, g in df_groups.iterrows():
            fc = g.get("funder_class", "OPERATOR")
            if fc == "OPERATOR":
                funder_addr = g["funder_address"]
                add_node(funder_addr, "funder", risk_score=0, risk_label="FUNDER",
                         reasons="", short=funder_addr[:8] + "…" + funder_addr[-6:])
                for wallet in g["wallet_list"].split(", "):
                    if wallet in seen_nodes:
                        edges.append({"source": funder_addr, "target": wallet, "type": "funder"})

    # Add collector nodes and edges
    for collector, wallets in collector_to_wallets.items():
        add_node(collector, "collector", risk_score=0, risk_label="COLLECTOR",
                 reasons="NFT collector wallet", short=collector[:8] + "…" + collector[-6:])
        for wallet in wallets:
            if wallet in seen_nodes:
                edges.append({"source": wallet, "target": collector, "type": "collector"})

    graph_json = _json.dumps({"nodes": nodes, "edges": edges})

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>Sybil Network Map — Collection {COLLECTION_ID}</title>
<script src="https://d3js.org/d3.v7.min.js"></script>
<style>
  body {{ margin: 0; background: #0f1117; color: #e6edf3; font-family: 'Inter', system-ui, sans-serif; overflow: hidden; }}
  #controls {{ position: fixed; top: 16px; left: 16px; z-index: 10; background: #161b22; border: 1px solid #30363d; border-radius: 8px; padding: 12px 16px; font-size: 13px; }}
  #controls h3 {{ margin: 0 0 8px; font-size: 14px; }}
  #controls label {{ display: flex; align-items: center; gap: 6px; margin: 4px 0; cursor: pointer; }}
  #tooltip {{ position: fixed; background: #161b22; border: 1px solid #30363d; border-radius: 6px; padding: 10px 14px; font-size: 12px; pointer-events: none; opacity: 0; max-width: 320px; transition: opacity 0.15s; z-index: 20; }}
  #tooltip strong {{ display: block; margin-bottom: 4px; font-size: 13px; word-break: break-all; }}
  .legend {{ margin-top: 12px; border-top: 1px solid #30363d; padding-top: 8px; }}
  .legend-item {{ display: flex; align-items: center; gap: 6px; margin: 3px 0; }}
  .legend-dot {{ width: 10px; height: 10px; border-radius: 50%; flex-shrink: 0; }}
</style>
</head>
<body>
<div id="controls">
  <h3>Network Map — Collection {COLLECTION_ID}</h3>
  <div>Filter by risk:</div>
  <label><input type="checkbox" checked data-level="HIGH"> 🔴 High</label>
  <label><input type="checkbox" checked data-level="MEDIUM"> 🟡 Medium</label>
  <label><input type="checkbox" checked data-level="LOW"> 🟠 Low</label>
  <label><input type="checkbox" checked data-level="CLEAN"> 🟢 Clean</label>
  <div class="legend">
    <div class="legend-item"><div class="legend-dot" style="background:#4f98a3"></div> Funder hub (OPERATOR)</div>
    <div class="legend-item"><div class="legend-dot" style="background:#e06c1a"></div> Collector wallet</div>
    <div class="legend-item"><div class="legend-dot" style="background:#f85149"></div> High risk holder</div>
    <div class="legend-item"><div class="legend-dot" style="background:#d29922"></div> Medium risk holder</div>
    <div class="legend-item"><div class="legend-dot" style="background:#e3b341"></div> Low risk holder</div>
    <div class="legend-item"><div class="legend-dot" style="background:#3fb950"></div> Clean holder</div>
  </div>
</div>
<div id="tooltip"></div>
<svg id="graph"></svg>
<script>
const data = {graph_json};

const colorMap = {{
  HIGH: "#f85149", MEDIUM: "#d29922", LOW: "#e3b341", CLEAN: "#3fb950",
  FUNDER: "#4f98a3", COLLECTOR: "#e06c1a"
}};

const sizeMap = node => {{
  if (node.type === "funder" || node.type === "collector") return 22;
  return Math.max(7, Math.min(24, node.risk_score * 0.24));
}};

const width = window.innerWidth, height = window.innerHeight;
const svg = d3.select("#graph").attr("width", width).attr("height", height);
const g = svg.append("g");

svg.call(d3.zoom().scaleExtent([0.1, 8]).on("zoom", e => g.attr("transform", e.transform)));

const sim = d3.forceSimulation(data.nodes)
  .force("link", d3.forceLink(data.edges).id(d => d.id).distance(90).strength(0.6))
  .force("charge", d3.forceManyBody().strength(-300))
  .force("center", d3.forceCenter(width / 2, height / 2))
  .force("collide", d3.forceCollide().radius(d => sizeMap(d) + 4));

const link = g.append("g").selectAll("line")
  .data(data.edges).join("line")
  .attr("stroke", d => d.type === "funder" ? "#4f98a3" : "#e06c1a")
  .attr("stroke-width", d => d.type === "collector" ? 2 : 1)
  .attr("stroke-opacity", 0.45);

const node = g.append("g").selectAll("circle")
  .data(data.nodes).join("circle")
  .attr("r", sizeMap)
  .attr("fill", d => colorMap[d.risk_label] || "#888")
  .attr("stroke", "#0f1117")
  .attr("stroke-width", 1.5)
  .style("cursor", "pointer")
  .call(d3.drag()
    .on("start", (e, d) => {{ if (!e.active) sim.alphaTarget(0.3).restart(); d.fx = d.x; d.fy = d.y; }})
    .on("drag", (e, d) => {{ d.fx = e.x; d.fy = e.y; }})
    .on("end", (e, d) => {{ if (!e.active) sim.alphaTarget(0); d.fx = null; d.fy = null; }}));

const tooltip = d3.select("#tooltip");
node
  .on("mouseover", (e, d) => {{
    tooltip.style("opacity", 1)
      .html(`<strong>${{d.short}}</strong>Risk: ${{d.risk_label}} (${{d.risk_score}})<br>${{d.reasons || ""}}`)
      .style("left", (e.clientX + 14) + "px")
      .style("top", (e.clientY - 10) + "px");
    link.attr("stroke-opacity", l =>
      l.source.id === d.id || l.target.id === d.id ? 0.9 : 0.1);
  }})
  .on("mousemove", e => tooltip.style("left", (e.clientX + 14) + "px").style("top", (e.clientY - 10) + "px"))
  .on("mouseout", () => {{ tooltip.style("opacity", 0); link.attr("stroke-opacity", 0.45); }});

sim.on("tick", () => {{
  link.attr("x1", d => d.source.x).attr("y1", d => d.source.y)
      .attr("x2", d => d.target.x).attr("y2", d => d.target.y);
  node.attr("cx", d => d.x).attr("cy", d => d.y);
}});

// Filter checkboxes
document.querySelectorAll("#controls input[type=checkbox]").forEach(cb => {{
  cb.addEventListener("change", () => {{
    const hidden = new Set([...document.querySelectorAll("#controls input:not(:checked)")]
      .map(c => c.dataset.level));
    node.style("display", d => {{
      if (d.type !== "holder") return null;
      return hidden.has(d.risk_label) ? "none" : null;
    }});
    link.style("display", l => {{
      const sHidden = l.source.type === "holder" && hidden.has(l.source.risk_label);
      const tHidden = l.target.type === "holder" && hidden.has(l.target.risk_label);
      return (sHidden || tHidden) ? "none" : null;
    }});
  }});
}});
</script>
</body>
</html>"""

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html)
```

- [ ] **Step 2: Smoke-test the network map with sample data**

```bash
source venv/bin/activate && python3 - <<'EOF'
import pandas as pd
from report import generate_network_map

df = pd.DataFrame([
    {"address": "efAAAA1111111111111111111111111111111111111111111111",
     "sybil_risk": "🔴 HIGH", "risk_score": 75, "risk_reasons": "shared operator funder (5 wallets)"},
    {"address": "efBBBB1111111111111111111111111111111111111111111111",
     "sybil_risk": "🟡 MEDIUM", "risk_score": 40, "risk_reasons": "transfers NFTs to shared collector"},
    {"address": "efCCCC1111111111111111111111111111111111111111111111",
     "sybil_risk": "🟢 CLEAN", "risk_score": 0, "risk_reasons": ""},
])
df_groups = pd.DataFrame()
collector_to_wallets = {
    "efCOLLECTOR111111111111111111111111111111111111111111": [
        "efBBBB1111111111111111111111111111111111111111111111"
    ]
}
generate_network_map(df, df_groups, collector_to_wallets, "/tmp/test_network.html")
print("Generated /tmp/test_network.html — open in browser to verify")
EOF
```

Open `/tmp/test_network.html` in a browser. Verify: nodes render, tooltip appears on hover, risk filter checkboxes work.

- [ ] **Step 3: Commit**

```bash
git add report.py
git commit -m "Implement D3.js network map in generate_network_map"
```

---

## Task 12: Final integration test and cleanup

**Files:**
- Modify: `CLAUDE.md` — update outputs section
- Modify: `.gitignore` — add `tests/fixtures/known_sybils_enriched.json` note

- [ ] **Step 1: Run the full test suite**

```bash
source venv/bin/activate && pytest tests/ -v
```

Expected: all tests `PASSED`. Fix any failures before continuing.

- [ ] **Step 2: Verify clean imports across all modules**

```bash
source venv/bin/activate && python3 -c "
import config, api, scoring, report, sybil_detector
print('All modules import cleanly')
"
```

Expected: `All modules import cleanly`

- [ ] **Step 3: Update CLAUDE.md outputs section**

In `CLAUDE.md`, replace the outputs table:

```markdown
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
```

- [ ] **Step 4: Final commit**

```bash
git add CLAUDE.md
git commit -m "Update CLAUDE.md with module layout and new outputs"
```

---

## Self-Review Checklist (already run — issues fixed inline)

| Spec requirement | Task |
|---|---|
| Flat module layout (config, api, scoring, report) | Tasks 2–6 |
| sybil_detector.py is thin orchestrator | Task 7 |
| pytest + pytest-mock installed | Task 1 |
| test_api.py with mocked HTTP | Task 8 |
| test_scoring.py with unit tests | Task 9 |
| Known sybil fixture + coverage test | Tasks 9–10 |
| Probe outbound NFT transfer endpoint | Task 4 |
| fetch_outbound_nft_transfers in api.py | Tasks 3+4 |
| find_collector_clusters pure function in scoring.py | Task 5 |
| score_sybil_risk_v2 with in_collector_cluster param | Task 5 |
| collector_address column in results + report | Tasks 6–7 |
| D3.js network map (generate_network_map) | Task 11 |
| Network map wired into main() | Task 7 |

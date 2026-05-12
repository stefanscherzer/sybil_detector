# Sybil Detector Scoring Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the naive shared-funder scoring with a model that classifies funders as EXCHANGE/DISTRIBUTOR/OPERATOR and adds time-window clustering, true wallet age, and combined activity signals to eliminate false positives.

**Architecture:** All changes are in `sybil_detector.py`. New functions `fetch_true_first_funder`, `fetch_funder_sent_count`, `classify_funder`, and `score_sybil_risk_v2` replace/supplement existing ones. A `wallet_cache.json` file persists enriched wallet data between runs. A `--refresh` CLI flag bypasses the cache.

**Tech Stack:** Python 3.11+, requests, pandas, tqdm, python-dotenv, json (stdlib), argparse (stdlib)

---

### Task 1: Fix `fetch_first_funder` to return the true oldest inbound transfer

**Files:**
- Modify: `sybil_detector.py` — replace `fetch_first_funder` (lines 107–131)

- [ ] **Step 1: Replace `fetch_first_funder` with `fetch_true_first_funder`**

Replace the entire `fetch_first_funder` function with:

```python
def fetch_true_first_funder(address: str) -> dict:
    """
    Returns the oldest-ever inbound transfer to this wallet by paginating
    to the last page of received transfers (API returns newest-first).
    """
    # First call: get total count only
    data = post("/api/v2/scan/transfers", {
        "address": address,
        "direction": "received",
        "row": 1,
        "page": 0
    })
    if not data:
        return {"funder": None, "funded_at": None, "total_tx_received": 0}

    tx_count = data.get("count", 0)
    if tx_count == 0:
        return {"funder": None, "funded_at": None, "total_tx_received": 0}

    # Calculate last page and fetch it
    last_page = (tx_count - 1) // 100
    time.sleep(REQUEST_DELAY)
    data2 = post("/api/v2/scan/transfers", {
        "address": address,
        "direction": "received",
        "row": 100,
        "page": last_page
    })

    transfers = (data2.get("transfers") or []) if data2 else []
    if not transfers:
        return {"funder": None, "funded_at": None, "total_tx_received": tx_count}

    oldest = transfers[-1]
    return {
        "funder": oldest.get("from"),
        "funded_at": oldest.get("block_timestamp"),
        "first_tx_hash": oldest.get("hash"),
        "total_tx_received": tx_count
    }
```

- [ ] **Step 2: Update the call site in `main` to use the new function name**

In `main`, find:
```python
        funder_info = fetch_first_funder(addr)
```
Replace with:
```python
        funder_info = fetch_true_first_funder(addr)
```

- [ ] **Step 3: Verify manually**

Run: `python sybil_detector.py 2>&1 | head -30`

Expected: Script starts fetching, no errors on first wallet. The `funded_at` dates in output should now be old dates (2022–2024 era), not today's date.

---

### Task 2: Add wallet cache (`wallet_cache.json`) and `--refresh` flag

**Files:**
- Modify: `sybil_detector.py` — add imports, constants, cache helpers, argparse in `main`

- [ ] **Step 1: Add `argparse` import and cache constant at top of file**

After the existing imports block, add `import argparse` to the imports and add this constant below `REQUEST_DELAY`:

```python
CACHE_FILE = "wallet_cache.json"
```

- [ ] **Step 2: Add cache load/save helpers after the `post` function**

Insert after the `post` function (before `fetch_all_holders`):

```python
def load_cache() -> dict:
    if os.path.exists(CACHE_FILE):
        with open(CACHE_FILE, "r") as f:
            return json.load(f)
    return {}


def save_cache(cache: dict):
    with open(CACHE_FILE, "w") as f:
        json.dump(cache, f)
```

- [ ] **Step 3: Add `--refresh` argparse and cache integration in `main`**

At the very top of `main()`, before the print header, add:

```python
    parser = argparse.ArgumentParser()
    parser.add_argument("--refresh", action="store_true", help="Ignore cache and re-fetch all wallet data")
    args = parser.parse_args()

    cache = {} if args.refresh else load_cache()
```

- [ ] **Step 4: Use cache in the enrichment loop**

Replace the enrichment loop in `main`:

```python
    # ── Step 2 & 3: Enrich each holder ───────────
    enriched = []
    for holder in tqdm(holders, desc="  Fetching wallet data"):
        addr = holder["address"]
        funder_info = fetch_true_first_funder(addr)
        account_info = fetch_account_info(addr)
        time.sleep(REQUEST_DELAY)

        enriched.append({
            "address": addr,
            "token_count": holder["token_count"],
            **funder_info,
            **account_info
        })
```

With:

```python
    # ── Step 2 & 3: Enrich each holder ───────────
    enriched = []
    cache_hits = 0
    for holder in tqdm(holders, desc="  Fetching wallet data"):
        addr = holder["address"]
        if addr in cache:
            cached = cache[addr]
            cached["token_count"] = holder["token_count"]
            enriched.append(cached)
            cache_hits += 1
            continue

        funder_info = fetch_true_first_funder(addr)
        time.sleep(REQUEST_DELAY)
        account_info = fetch_account_info(addr)
        time.sleep(REQUEST_DELAY)

        row = {
            "address": addr,
            "token_count": holder["token_count"],
            **funder_info,
            **account_info
        }
        enriched.append(row)
        cache[addr] = row

    save_cache(cache)
    if cache_hits:
        print(f"  💾 Used cache for {cache_hits}/{len(holders)} wallets")
```

- [ ] **Step 5: Verify cache works**

Run once: `python sybil_detector.py`
Run again: `python sybil_detector.py`

Expected on second run: `💾 Used cache for 173/173 wallets` and completes in seconds.

Run with refresh: `python sybil_detector.py --refresh`
Expected: No cache message, fetches everything fresh.

---

### Task 3: Add funder activity lookup (`fetch_funder_sent_count`)

**Files:**
- Modify: `sybil_detector.py` — add new function after `fetch_account_info`

- [ ] **Step 1: Add `fetch_funder_sent_count` function**

Insert after `fetch_account_info`:

```python
def fetch_funder_sent_count(address: str) -> int:
    """Returns total number of outgoing transfers from this address (cheap: row=1)."""
    data = post("/api/v2/scan/transfers", {
        "address": address,
        "direction": "sent",
        "row": 1,
        "page": 0
    })
    return data.get("count", 0) if data else 0
```

---

### Task 4: Add funder classification (`classify_funder`)

**Files:**
- Modify: `sybil_detector.py` — add constants and new function after `fetch_funder_sent_count`

- [ ] **Step 1: Add classification thresholds as constants**

Add after `CACHE_FILE`:

```python
EXCHANGE_THRESHOLD    = 500   # sent transfers → classify as EXCHANGE
DISTRIBUTOR_THRESHOLD = 50    # sent transfers → classify as DISTRIBUTOR
DIVERSITY_STDDEV_MIN  = 5.0   # nonce stddev above this = diverse recipients
```

- [ ] **Step 2: Add `classify_funder` function**

Insert after `fetch_funder_sent_count`:

```python
def classify_funder(funder: str, recipient_nonces: list[int], funder_sent_cache: dict) -> str:
    """
    Returns 'EXCHANGE', 'DISTRIBUTOR', or 'OPERATOR'.

    Step 1 (free): check nonce diversity of recipients already fetched.
    Step 2 (1 API call): only for ambiguous funders — check funder's sent volume.
    """
    # Step 1: diversity check
    if len(recipient_nonces) >= 2:
        valid = [n for n in recipient_nonces if n is not None]
        if valid:
            mean = sum(valid) / len(valid)
            variance = sum((n - mean) ** 2 for n in valid) / len(valid)
            stddev = variance ** 0.5
            if stddev >= DIVERSITY_STDDEV_MIN:
                return "EXCHANGE"

    # Step 2: volume check (cached to avoid duplicate API calls)
    if funder not in funder_sent_cache:
        funder_sent_cache[funder] = fetch_funder_sent_count(funder)
        time.sleep(REQUEST_DELAY)

    sent = funder_sent_cache[funder]
    if sent >= EXCHANGE_THRESHOLD:
        return "EXCHANGE"
    elif sent >= DISTRIBUTOR_THRESHOLD:
        return "DISTRIBUTOR"
    return "OPERATOR"
```

---

### Task 5: Add time-window clustering detection

**Files:**
- Modify: `sybil_detector.py` — add `find_cluster_windows` function after `classify_funder`

- [ ] **Step 1: Add `CLUSTER_WINDOW_SECONDS` constant**

Add after `DIVERSITY_STDDEV_MIN`:

```python
CLUSTER_WINDOW_SECONDS = 3600  # 1 hour — funding bursts within this window are suspicious
```

- [ ] **Step 2: Add `find_cluster_windows` function**

Insert after `classify_funder`:

```python
def find_cluster_windows(enriched: list[dict], funder_to_wallets: dict) -> set[str]:
    """
    Returns a set of wallet addresses that were funded by an OPERATOR funder
    within CLUSTER_WINDOW_SECONDS of at least 2 other wallets from the same funder.
    """
    clustered = set()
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
            window_members = [addr_i]
            for ts_j, addr_j in timestamps[i + 1:]:
                if ts_j - ts_i <= CLUSTER_WINDOW_SECONDS:
                    window_members.append(addr_j)
                else:
                    break
            if len(window_members) >= 3:
                clustered.update(window_members)

    return clustered
```

---

### Task 6: Replace scoring function with `score_sybil_risk_v2`

**Files:**
- Modify: `sybil_detector.py` — replace `score_sybil_risk` function and update call site in `main`

- [ ] **Step 1: Add `WALLET_AGE_DAYS` constant**

Add after `CLUSTER_WINDOW_SECONDS`:

```python
WALLET_AGE_DAYS = 30  # wallet funded within this many days before claim = suspicious
```

- [ ] **Step 2: Replace the `score_sybil_risk` function**

Delete the existing `score_sybil_risk` function (lines 152–197) and replace with:

```python
def score_sybil_risk_v2(
    row: dict,
    funder_class: str,
    funder_wallet_count: int,
    in_cluster_window: bool,
    claim_timestamp: int | None,
) -> tuple[str, int, str]:
    """
    Returns (risk_label, risk_score 0-100, reasons_str).

    Signals:
      - Shared funder weighted by class (max 50 pts)
      - Time-window clustering: ≥3 wallets funded within 1h (25 pts)
      - Wallet age: true first tx < WALLET_AGE_DAYS before claim (15 pts)
      - Low activity: nonce < 3 AND total_received < 10 (10 pts)
    """
    score = 0
    reasons = []

    # Signal 1: shared funder weighted by class
    weight = {"OPERATOR": 1.0, "DISTRIBUTOR": 0.3, "EXCHANGE": 0.0}.get(funder_class, 0.0)
    if funder_wallet_count >= 2 and weight > 0:
        pts = int(min(50, 15 * funder_wallet_count) * weight)
        if pts > 0:
            score += pts
            reasons.append(f"shared {funder_class.lower()} funder ({funder_wallet_count} wallets)")

    # Signal 2: time-window clustering
    if in_cluster_window:
        score += 25
        reasons.append("funded in burst window (≥3 wallets within 1h)")

    # Signal 3: wallet age relative to claim
    funded_at = row.get("funded_at")
    if funded_at is not None and claim_timestamp is not None:
        try:
            age_days = (claim_timestamp - int(funded_at)) / 86400
            if 0 <= age_days < WALLET_AGE_DAYS:
                score += 15
                reasons.append(f"wallet only {int(age_days)}d old at claim time")
        except (ValueError, TypeError):
            pass

    # Signal 4: combined low activity (both conditions required)
    nonce = row.get("nonce")
    tx_received = row.get("total_tx_received", 0) or 0
    if nonce is not None and nonce < 3 and tx_received < 10:
        score += 10
        reasons.append("very low activity (nonce<3 and received<10)")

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

- [ ] **Step 3: Update the scoring block in `main`**

Replace the existing "Step 4: Build funding graph" and "Step 5: Score each wallet" blocks with:

```python
    # ── Step 4: Build funding graph ───────────────
    print("\n📊 Building funding graph & classifying funders...")
    funder_to_wallets = defaultdict(list)
    for row in enriched:
        funder = row.get("funder")
        if funder:
            funder_to_wallets[funder].append(row["address"])

    # Classify each unique funder
    funder_sent_cache: dict = {}
    addr_to_nonce = {r["address"]: r.get("nonce") for r in enriched}
    funder_classes: dict[str, str] = {}
    for funder, wallets in funder_to_wallets.items():
        recipient_nonces = [addr_to_nonce.get(w) for w in wallets]
        funder_classes[funder] = classify_funder(funder, recipient_nonces, funder_sent_cache)

    # Detect time-window clusters (only among OPERATOR funders)
    operator_funders = {f: ws for f, ws in funder_to_wallets.items() if funder_classes.get(f) == "OPERATOR"}
    clustered_wallets = find_cluster_windows(enriched, operator_funders)

    # Estimate claim timestamp as median funded_at across all holders
    all_ts = []
    for row in enriched:
        ts = row.get("funded_at")
        if ts:
            try:
                all_ts.append(int(ts))
            except (ValueError, TypeError):
                pass
    claim_timestamp = sorted(all_ts)[len(all_ts) // 2] if all_ts else None

    # ── Step 5: Score each wallet ──────────────────
    results = []
    for row in enriched:
        funder = row.get("funder")
        funder_count = len(funder_to_wallets.get(funder, [])) if funder else 0
        funder_class = funder_classes.get(funder, "OPERATOR") if funder else "OPERATOR"
        in_cluster = row["address"] in clustered_wallets
        label, score, reasons = score_sybil_risk_v2(row, funder_class, funder_count, in_cluster, claim_timestamp)

        funded_at_str = ""
        if row.get("funded_at"):
            try:
                funded_at_str = datetime.utcfromtimestamp(int(row["funded_at"])).strftime("%Y-%m-%d %H:%M UTC")
            except Exception:
                funded_at_str = str(row["funded_at"])

        results.append({
            "address": row["address"],
            "token_count": row["token_count"],
            "funder_address": funder or "—",
            "funder_class": funder_class if funder else "—",
            "wallets_sharing_funder": funder_count,
            "funded_at": funded_at_str,
            "outgoing_tx_count": row.get("nonce") or 0,
            "total_tx_received": row.get("total_tx_received") or 0,
            "in_cluster_window": in_cluster,
            "sybil_risk": label,
            "risk_score": score,
            "risk_reasons": reasons,
            "subscan_link": f"https://matrix.subscan.io/account/{row['address']}"
        })
```

- [ ] **Step 4: Run a full end-to-end test**

Delete the cache first so it re-fetches with the new `fetch_true_first_funder`:
```bash
rm -f wallet_cache.json
python sybil_detector.py 2>&1 | tail -30
```

Expected:
- No errors
- `funded_at` dates in CSV are old (pre-2026)
- Your wallet shows `funder_class = EXCHANGE` and `risk_score < 35` (CLEAN or LOW)

Check a specific wallet:
```bash
python -c "
import pandas as pd
df = pd.read_csv('sybil_report.csv')
print(df[df['address']=='<your_wallet_address>'][['address','funder_class','wallets_sharing_funder','risk_score','sybil_risk','risk_reasons']].to_string())
"
```

Expected: `funder_class = EXCHANGE`, `sybil_risk = 🟢 CLEAN`

---

### Task 7: Add `funder_class` column to HTML report

**Files:**
- Modify: `sybil_detector.py` — update `generate_html_report` table header and row rendering

- [ ] **Step 1: Add `funder_class` to the HTML table header**

Find in `generate_html_report`:
```python
            <th>Funder Wallet</th>
            <th class="text-center">Wallets Sharing Funder</th>
```

Replace with:
```python
            <th>Funder Wallet</th>
            <th class="text-center">Funder Type</th>
            <th class="text-center">Wallets Sharing Funder</th>
```

- [ ] **Step 2: Add `funder_class` to each HTML table row**

Find in `generate_html_report`:
```python
          <td>{funder_link}</td>
          <td class="text-center">{r['wallets_sharing_funder']}</td>
```

Replace with:
```python
          <td>{funder_link}</td>
          <td class="text-center">{r.get('funder_class', '—')}</td>
          <td class="text-center">{r['wallets_sharing_funder']}</td>
```

- [ ] **Step 3: Verify HTML report renders correctly**

Run: `python sybil_detector.py` (uses cache, fast)

Open `sybil_report.html` in a browser and confirm:
- New "Funder Type" column appears between "Funder Wallet" and "Wallets Sharing Funder"
- Your wallet shows `EXCHANGE` in that column
- HIGH risk wallets show `OPERATOR`

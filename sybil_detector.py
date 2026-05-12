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
    fetch_collection_owner,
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

    # ── Detect collection owner ───────────────────
    print("\n🔑 Detecting collection owner...")
    collection_owner = fetch_collection_owner(COLLECTION_ID)
    if collection_owner is None:
        # Fall back to top holder by balance (creator typically retains most tokens)
        collection_owner = max(holders, key=lambda h: int(h["token_count"] or 0))["address"]
        print(f"  ℹ  Owner not in event history — using top holder: {collection_owner[:16]}…")
    else:
        print(f"  ✅ Owner confirmed from chain: {collection_owner[:16]}…")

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
        addr = row["address"]
        funder = row.get("funder")
        funder_count = len(funder_to_wallets.get(funder, [])) if funder else 0
        funder_skipped = row.get("funder_skipped", False)
        funder_class = funder_classes.get(funder, "OPERATOR") if funder else ("EXCHANGE" if funder_skipped else "OPERATOR")
        in_cluster = addr in clustered_wallets
        in_collector = addr in wallets_in_collector_cluster
        collector_addr = next(
            (c for c, ws in collector_to_wallets.items() if addr in ws), None
        )

        if addr == collection_owner:
            label, score, reasons = "👑 OWNER", 0, "collection owner/creator"
        else:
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
            "address": addr,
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
            "subscan_link": f"https://matrix.subscan.io/account/{addr}",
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
    generate_html_report(df, df_groups, collection_owner, report_html)
    print(f"✅ HTML report saved: {report_html}")

    generate_network_map(df, df_groups, collector_to_wallets, collection_owner, network_html)
    print(f"✅ Network map saved:  {network_html}")


if __name__ == "__main__":
    main()

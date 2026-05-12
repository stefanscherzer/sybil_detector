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
    collector_to_wallets: dict[str, set[str]] = defaultdict(set)
    for wallet, collectors in wallet_to_collectors.items():
        for collector in collectors:
            if collector:
                collector_to_wallets[collector].add(wallet)
    return {c: list(ws) for c, ws in collector_to_wallets.items() if len(ws) >= min_wallets}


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

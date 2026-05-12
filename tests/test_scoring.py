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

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

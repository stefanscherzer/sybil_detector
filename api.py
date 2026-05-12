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


def fetch_collection_owner(collection_id: str) -> str | None:
    """Fetch the owner/creator address for a collection from the Subscan event history.

    Uses the CollectionCreated event log. Events are returned newest-first, so recently
    created collections (higher IDs) are found on page 0; older ones may be outside the
    available history window. Caps at 15 extrinsic fetches to stay cheap.

    Returns the owner address, or None if the collection is too old for event history
    (caller should fall back to the top holder by balance as a heuristic).
    """
    cid = str(collection_id)
    fetches = 0
    page = 0

    while fetches < 15:
        time.sleep(REQUEST_DELAY)
        batch = post("/api/v2/scan/events", {
            "module": "multitokens",
            "event_id": "CollectionCreated",
            "row": PAGE_SIZE,
            "page": page,
        })
        events = (batch.get("events") or []) if batch else []
        if not events:
            break

        for ev in events:
            if fetches >= 15:
                break
            time.sleep(REQUEST_DELAY)
            ex = post("/api/scan/extrinsic", {"hash": ev["extrinsic_hash"]})
            fetches += 1
            if not ex:
                continue
            for event in (ex.get("event") or []):
                if event.get("event_id") != "CollectionCreated":
                    continue
                try:
                    params = json.loads(event.get("params", "[]"))
                except (ValueError, TypeError):
                    continue
                ev_cid = next((p.get("value") for p in params if p.get("name") == "collection_id"), None)
                if str(ev_cid) == cid:
                    return (ex.get("account_display") or {}).get("address") or ex.get("account_id")

        page += 1

    return None


def fetch_outbound_nft_transfers(address: str, collection_id: str) -> list[str]:
    """Returns destination addresses for outbound multiToken transfers from this wallet
    in the given collection.

    Uses POST /api/v2/scan/transfers with direction=sent and filters results to
    module=multitokens and asset_symbol=collection_id. The destination address is
    in the "to" field of each transfer record.
    Returns empty list on any error or if no outbound NFT transfers found.
    """
    destinations: list[str] = []
    page = 0
    while page < API_PAGE_LIMIT:
        data = post("/api/v2/scan/transfers", {
            "address": address,
            "direction": "sent",
            "row": PAGE_SIZE,
            "page": page,
        })
        if not data:
            break
        transfers = data.get("transfers") or []
        count = data.get("count", float('inf'))
        for item in transfers:
            if item.get("module") == "multitokens" and item.get("asset_symbol") == collection_id:
                dest = item.get("to")
                if dest:
                    destinations.append(dest)
        if not transfers or len(transfers) < PAGE_SIZE or (page + 1) * PAGE_SIZE >= count:
            break
        page += 1
        time.sleep(REQUEST_DELAY)
    return destinations

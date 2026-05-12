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

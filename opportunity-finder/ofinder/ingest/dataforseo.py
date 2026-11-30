"""DataForSEO keyword adapter - Google India search volume, 24 months.

Not wired up: it needs paid credentials. The CSV adapter covers Phase 1 from a
Keyword Planner export, and this is where the automated path lands when you
decide the manual export is the bottleneck.

Endpoint: POST /v3/keywords_data/google_ads/search_volume/live
Body:     [{"keywords": [...], "location_code": 2356,   # India
             "language_code": "en", "search_partners": false}]
Response: .tasks[0].result[*].monthly_searches[] -> {year, month, search_volume}

Credentials: DATAFORSEO_LOGIN / DATAFORSEO_PASSWORD (HTTP basic).
Cost control: the endpoint bills per keyword per call, so cache by
(keyword, month) and only request keywords whose latest month is missing.
"""

from __future__ import annotations

import os

from .base import KeywordRecord

LOCATION_CODE_INDIA = 2356
ENDPOINT = "https://api.dataforseo.com/v3/keywords_data/google_ads/search_volume/live"


def available() -> bool:
    return bool(os.environ.get("DATAFORSEO_LOGIN") and os.environ.get("DATAFORSEO_PASSWORD"))


def read(keywords: list[str], captured_at: str | None = None) -> list[KeywordRecord]:
    raise NotImplementedError(
        "DataForSEO adapter is not implemented. Phase 1 runs on a Keyword Planner "
        "CSV export via `ofinder ingest-keywords`. To automate: set DATAFORSEO_LOGIN "
        "and DATAFORSEO_PASSWORD, then implement this against the endpoint documented "
        "in this module."
    )

"""Amazon Product Advertising API v5 adapter - amazon.in catalogue.

Not wired up, and worth knowing why before you plan around it:

  - PA-API requires an active Associates account with qualifying sales. A new
    account's keys get throttled to near-zero until it makes sales, so this is
    not a path you can rely on from day one.
  - SearchItems returns at most 10 items per page and 10 pages per query - 100
    SKUs per query. A category read needs many queries (by size, by material,
    by brand) and de-duplication by ASIN.
  - It does NOT return review text. Only rating and review count. Review text is
    a Phase 2 problem and needs a licensed vendor.
  - BSR comes back only for some categories and only at BrowseNode level.

Marketplace: www.amazon.in, host webservices.amazon.in, region eu-west-1.
Resources needed: ItemInfo.Title, ItemInfo.Features, ItemInfo.ByLineInfo,
ItemInfo.ProductInfo, Offers.Listings.Price, CustomerReviews.Count,
CustomerReviews.StarRating, BrowseNodeInfo.WebsiteSalesRank.

Credentials: PAAPI_ACCESS_KEY / PAAPI_SECRET_KEY / PAAPI_PARTNER_TAG.
"""

from __future__ import annotations

import os

from .base import ProductRecord

MARKETPLACE = "www.amazon.in"
HOST = "webservices.amazon.in"
REGION = "eu-west-1"


def available() -> bool:
    return all(
        os.environ.get(k)
        for k in ("PAAPI_ACCESS_KEY", "PAAPI_SECRET_KEY", "PAAPI_PARTNER_TAG")
    )


def read(keywords: list[str], captured_at: str | None = None) -> list[ProductRecord]:
    raise NotImplementedError(
        "PA-API adapter is not implemented. Phase 1 runs on a catalogue CSV via "
        "`ofinder ingest-products`. See this module's docstring for the API's real "
        "limits before building on it - notably no review text and 100 SKUs per query."
    )

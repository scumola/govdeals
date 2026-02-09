"""Web scraper for GovDeals.com auctions using their Maestro API."""

import re
import time
import uuid
import requests
from bs4 import BeautifulSoup
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any, Tuple
from urllib.parse import urljoin
from dataclasses import dataclass, field, asdict
from geopy.distance import geodesic

from .config import get_config, ScraperConfig, UserConfig
from .database import Database


BASE_URL = "https://www.govdeals.com"
API_URL = "https://maestro.lqdt1.com"
API_KEY = "your_govdeals_api_key"


@dataclass
class AuctionListing:
    """Auction listing from API."""

    govdeals_id: str
    url: str
    title: str
    description: str
    current_price: float
    bid_count: int
    auction_end: datetime
    auction_start: datetime

    # Location
    seller_name: str
    seller_city: str
    seller_state: str
    seller_zip: str
    country: str

    category: str
    category_description: str

    # Vehicle-specific
    vehicle_year: Optional[int] = None
    vehicle_make: Optional[str] = None
    vehicle_model: Optional[str] = None

    # Computed
    distance_miles: Optional[float] = None
    time_remaining: str = ""
    currency: str = "USD"
    has_reserve: bool = False
    reserve_met: bool = True
    photo_url: str = ""


class GovDealsScraper:
    """Scraper for GovDeals.com using their Maestro API."""

    # Vehicle categories to search
    VEHICLE_CATEGORIES = [
        "10",   # Automobiles
        "12",   # Trucks
        "88",   # SUVs & Crossovers
        "90",   # Vans & Minivans
        "94R",  # Electric/Hybrid Vehicles
    ]

    # Categories to exclude (commercial, military, etc.)
    EXCLUDED_CATEGORIES = [
        "14",   # Heavy Trucks & Tractors
        "16",   # Trailers
        "17",   # Buses
        "18",   # Military Vehicles
        "19",   # Emergency Vehicles
        "20",   # Construction Equipment
    ]

    def __init__(
        self, scraper_config: Optional[ScraperConfig] = None, user_config: Optional[UserConfig] = None
    ):
        config = get_config()
        self.scraper_config = scraper_config or config.scraper
        self.user_config = user_config or config.user
        self.session = requests.Session()
        self._last_request_time = 0

    def _get_headers(self) -> dict:
        """Get headers for API requests."""
        return {
            "User-Agent": self.scraper_config.user_agent,
            "Accept": "application/json",
            "Content-Type": "application/json",
            "x-api-key": API_KEY,
            "x-user-id": "-1",
            "x-api-correlation-id": str(uuid.uuid4()),
            "x-page-unique-id": str(uuid.uuid4()),
            "Origin": "https://www.govdeals.com",
            "Referer": "https://www.govdeals.com/",
        }

    def _rate_limit(self):
        """Enforce rate limiting between requests."""
        elapsed = time.time() - self._last_request_time
        if elapsed < self.scraper_config.delay_between_requests:
            time.sleep(self.scraper_config.delay_between_requests - elapsed)
        self._last_request_time = time.time()

    def _post_api(self, endpoint: str, data: dict) -> dict:
        """Make a POST request to the Maestro API."""
        self._rate_limit()

        url = f"{API_URL}{endpoint}"
        headers = self._get_headers()

        for attempt in range(self.scraper_config.max_retries):
            try:
                response = self.session.post(url, headers=headers, json=data, timeout=30)
                response.raise_for_status()
                return response.json()
            except requests.RequestException as e:
                if attempt < self.scraper_config.max_retries - 1:
                    wait_time = (attempt + 1) * 2
                    print(f"  API request failed, retrying in {wait_time}s: {e}")
                    time.sleep(wait_time)
                else:
                    raise

    def _parse_datetime(self, dt_str: str) -> datetime:
        """Parse datetime string from API."""
        if not dt_str:
            return datetime.now() + timedelta(days=7)
        try:
            # Handle "2026-01-20T18:00:00Z" format
            if dt_str.endswith("Z"):
                dt_str = dt_str[:-1]
            return datetime.fromisoformat(dt_str)
        except (ValueError, TypeError):
            return datetime.now() + timedelta(days=7)

    def _parse_listing(self, item: dict) -> AuctionListing:
        """Parse an API result item into an AuctionListing."""
        account_id = item.get("accountId", 0)
        asset_id = item.get("assetId", 0)
        govdeals_id = f"{account_id}-{asset_id}"
        url = f"{BASE_URL}/asset/{asset_id}/{account_id}"

        # Parse vehicle year from modelYear or title
        vehicle_year = None
        model_year = item.get("modelYear", "")
        if model_year and model_year.isdigit():
            vehicle_year = int(model_year)
        else:
            # Try to extract from title
            title = item.get("assetShortDescription", "")
            year_match = re.search(r"\b(19|20)\d{2}\b", title)
            if year_match:
                vehicle_year = int(year_match.group(0))

        # Calculate distance if we have location
        distance_miles = None
        city = item.get("locationCity", "")
        state = item.get("locationState", "")
        country = item.get("country", "USA")

        if city and state and country == "USA":
            # Estimate distance based on state (rough approximation)
            distance_miles = self._estimate_distance(state)

        # Build photo URL
        photo = item.get("photo", "")
        photo_url = f"https://webassets.lqdt1.com/ecomm/media/image/{photo}" if photo else ""

        return AuctionListing(
            govdeals_id=govdeals_id,
            url=url,
            title=item.get("assetShortDescription", "Unknown"),
            description=item.get("assetLongDescription") or item.get("assetShortDescription", ""),
            current_price=item.get("currentBid", 0) or 0,
            bid_count=item.get("bidCount") or 0,
            auction_end=self._parse_datetime(item.get("assetAuctionEndDateUtc", "")),
            auction_start=self._parse_datetime(item.get("assetAuctionStartDate", "")),
            seller_name=item.get("companyName", ""),
            seller_city=city,
            seller_state=state,
            seller_zip=item.get("locationZip", ""),
            country=country,
            category=item.get("assetCategory", ""),
            category_description=item.get("categoryDescription", ""),
            vehicle_year=vehicle_year,
            vehicle_make=item.get("makebrand", ""),
            vehicle_model=item.get("model", ""),
            distance_miles=distance_miles,
            time_remaining=item.get("timeRemaining", ""),
            currency=item.get("currencyCode", "USD"),
            has_reserve=item.get("hasReservePrice", False),
            reserve_met=not item.get("isReserveNotMet", False),
            photo_url=photo_url,
        )

    def _estimate_distance(self, state: str) -> float:
        """Estimate distance from Colorado based on state."""
        # Rough distances from Denver, CO to state capitals
        state_distances = {
            "CO": 0, "WY": 180, "NE": 480, "KS": 540, "NM": 390, "UT": 530, "AZ": 600,
            "OK": 660, "TX": 780, "SD": 560, "ND": 720, "MT": 830, "ID": 830, "NV": 770,
            "CA": 1020, "OR": 1240, "WA": 1320, "MN": 920, "IA": 680, "MO": 600,
            "AR": 850, "LA": 1080, "MS": 1050, "TN": 1080, "KY": 1170, "IL": 920,
            "WI": 1040, "MI": 1270, "IN": 1100, "OH": 1340, "WV": 1480, "VA": 1650,
            "NC": 1650, "SC": 1620, "GA": 1420, "FL": 1840, "AL": 1320, "PA": 1700,
            "NY": 1780, "NJ": 1780, "CT": 1860, "MA": 1920, "VT": 1960, "NH": 1920,
            "ME": 2120, "RI": 1920, "DE": 1750, "MD": 1680, "DC": 1680,
        }
        return state_distances.get(state.upper(), 1500)

    def search(
        self,
        keywords: str = "",
        category_ids: str = "",
        page: int = 1,
        page_size: int = 100,
        sort_field: str = "",
        sort_order: str = "",
    ) -> Tuple[List[AuctionListing], int]:
        """
        Search for auctions using the API.

        Returns:
            Tuple of (listings, total_count)
        """
        search_data = {
            "categoryIds": category_ids,
            "businessId": "GD",
            "searchText": keywords,
            "isQAL": False,
            "locationId": "",
            "model": "",
            "makebrand": "",
            "eventId": "",
            "auctionTypeId": "",
            "page": page,
            "displayRows": page_size,
            "sortField": sort_field,
            "sortOrder": sort_order,
            "sessionId": "",
            "requestType": "",
            "responseStyle": "",
            "facets": [],
        }

        print(f"  Searching: keywords='{keywords}' category='{category_ids}' page={page}")

        result = self._post_api("/search/list", search_data)

        listings = []
        items = result.get("assetSearchResults", [])

        for item in items:
            try:
                listing = self._parse_listing(item)
                listings.append(listing)
            except Exception as e:
                print(f"  Warning: Failed to parse listing: {e}")

        # Try to get total count from response headers (stored in facets)
        total_count = len(items)
        facets = result.get("assetSearchFacets", [])
        for facet in facets:
            if facet.get("facetTypeId") == 1:  # Category facet usually has total
                total_count = sum(opt.get("count", 0) for opt in facet.get("options", []))
                break

        return listings, total_count

    def search_local(
        self,
        keywords: str = "",
        category: str = "",
        max_results: int = 100,
    ) -> List[AuctionListing]:
        """
        Search for local auctions near user's location.

        Note: The API doesn't support ZIP-based filtering directly,
        so we fetch and filter by state/distance.
        """
        all_listings = []
        page = 1

        # Get nearby states
        nearby_states = ["CO", "WY", "NE", "KS", "NM", "UT"]

        while len(all_listings) < max_results:
            listings, _ = self.search(
                keywords=keywords,
                category_ids=category,
                page=page,
                page_size=min(100, max_results - len(all_listings)),
            )

            if not listings:
                break

            # Filter to nearby states and within radius
            for listing in listings:
                if listing.country != "USA":
                    continue
                if listing.seller_state in nearby_states:
                    if listing.distance_miles is None or listing.distance_miles <= self.user_config.local_radius * 3:
                        all_listings.append(listing)
                        if len(all_listings) >= max_results:
                            break

            page += 1
            if page > 10:  # Safety limit
                break

        return all_listings[:max_results]

    def search_vehicles_nationwide(
        self,
        keywords: str = "",
        min_price: float = None,
        max_price: float = None,
        min_year: int = 2005,
        max_results: int = 500,
    ) -> List[AuctionListing]:
        """Search for vehicles across the entire US."""
        all_listings = []

        # Search each vehicle category
        for category in self.VEHICLE_CATEGORIES:
            if len(all_listings) >= max_results:
                break

            print(f"Searching vehicle category: {category}")
            page = 1

            while len(all_listings) < max_results:
                listings, _ = self.search(
                    keywords=keywords,
                    category_ids=category,
                    page=page,
                    page_size=100,
                )

                if not listings:
                    break

                for listing in listings:
                    # Filter: USA only
                    if listing.country != "USA":
                        continue

                    # Filter: year
                    if min_year and listing.vehicle_year and listing.vehicle_year < min_year:
                        continue

                    # Filter: price
                    if min_price and listing.current_price < min_price:
                        continue
                    if max_price and listing.current_price > max_price:
                        continue

                    # Filter: exclude commercial vehicles by category
                    if listing.category in self.EXCLUDED_CATEGORIES:
                        continue

                    all_listings.append(listing)
                    if len(all_listings) >= max_results:
                        break

                page += 1
                if page > 5:  # Limit pages per category
                    break

        return all_listings[:max_results]

    def get_auction_details(self, govdeals_id: str) -> Optional[AuctionListing]:
        """
        Get detailed information for a specific auction.

        Args:
            govdeals_id: Format "accountId-assetId" or URL
        """
        if govdeals_id.startswith("http"):
            # Extract from URL
            match = re.search(r"/asset/(\d+)/(\d+)", govdeals_id)
            if match:
                asset_id = match.group(1)
                account_id = match.group(2)
                govdeals_id = f"{account_id}-{asset_id}"

        parts = govdeals_id.split("-")
        if len(parts) != 2:
            print(f"Invalid govdeals_id format: {govdeals_id}")
            return None

        account_id, asset_id = parts

        # Use the asset detail endpoint
        data = {
            "businessId": "GD",
            "assetId": int(asset_id),
            "accountId": int(account_id),
        }

        try:
            # Try getting via search with specific asset
            search_data = {
                "categoryIds": "",
                "businessId": "GD",
                "searchText": "",
                "isQAL": False,
                "locationId": "",
                "model": "",
                "makebrand": "",
                "eventId": "",
                "auctionTypeId": "",
                "page": 1,
                "displayRows": 1,
                "sortField": "",
                "sortOrder": "",
                "sessionId": "",
                "requestType": "",
                "responseStyle": "",
                "facets": [],
            }

            # For now, return None and let the listing data suffice
            # The search results already contain most details
            return None

        except Exception as e:
            print(f"Error getting auction details: {e}")
            return None

    def listing_to_dict(self, listing: AuctionListing) -> Dict[str, Any]:
        """Convert AuctionListing to dict for database storage."""
        return {
            "govdeals_id": listing.govdeals_id,
            "url": listing.url,
            "title": listing.title,
            "description": listing.description,
            "current_price": listing.current_price,
            "bid_count": listing.bid_count,
            "auction_end": listing.auction_end,
            "seller_name": listing.seller_name,
            "seller_city": listing.seller_city,
            "seller_state": listing.seller_state,
            "seller_zip": listing.seller_zip,
            "category": listing.category,
            "subcategory": listing.category_description,
            "vehicle_year": listing.vehicle_year,
            "vehicle_make": listing.vehicle_make,
            "vehicle_model": listing.vehicle_model,
            "distance_miles": listing.distance_miles,
            "status": "active",
            "has_reserve": listing.has_reserve,
            "reserve_met": listing.reserve_met,
        }


def scrape_and_store(
    db: Database,
    scraper: GovDealsScraper,
    search_type: str = "local",
    keywords: str = "",
    category: str = "",
    max_results: int = 100,
) -> List[int]:
    """
    Scrape auctions and store them in the database.

    Args:
        db: Database instance
        scraper: GovDealsScraper instance
        search_type: "local" or "vehicles"
        keywords: Search keywords
        category: Category filter
        max_results: Maximum results to fetch

    Returns:
        List of auction IDs that were created/updated
    """
    auction_ids = []

    if search_type == "local":
        print(f"Searching local auctions...")
        listings = scraper.search_local(
            keywords=keywords,
            category=category,
            max_results=max_results,
        )
    elif search_type == "vehicles":
        print(f"Searching vehicles nationwide...")
        listings = scraper.search_vehicles_nationwide(
            keywords=keywords,
            max_results=max_results,
        )
    else:
        listings, _ = scraper.search(
            keywords=keywords,
            category_ids=category,
            page_size=max_results,
        )

    print(f"\nFound {len(listings)} listings. Storing in database...")

    for i, listing in enumerate(listings):
        try:
            auction_data = scraper.listing_to_dict(listing)
            auction_id = db.upsert_auction(auction_data)
            auction_ids.append(auction_id)

            if (i + 1) % 20 == 0:
                print(f"  Stored {i + 1}/{len(listings)} auctions...")
        except Exception as e:
            print(f"  Error storing listing {listing.govdeals_id}: {e}")

    print(f"Stored {len(auction_ids)} auctions in database.")
    return auction_ids

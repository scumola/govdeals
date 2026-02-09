# GovDeals Auction Hunter - Design Document

## Overview

A CLI tool to crawl govdeals.com for auction deals, with AI-powered analysis to find "diamonds in the rough" - particularly for local computer gear and nationwide automobile deals.

## User Profile

- **Location**: Longmont, Colorado (ZIP 80501)
- **Primary Interests**:
  1. **Local (50 mile radius)**: Computer gear, electronics, anything interesting
  2. **Nationwide (CONUS)**: Automobiles - passenger vehicles (cars, trucks, SUVs) that are daily-driver suitable
- **Vehicle Criteria**:
  - 2005 or newer
  - Must be drivable off the lot
  - Must be road-legal (no broken lights, etc.) for cross-country drive
  - No semi trucks, military vehicles, utility vehicles, tractors, etc.
  - Looking for flip potential (buy, minor fixes, sell for profit)

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                         CLI Interface                            │
│  (search, watch, update, snipe, analyze, report, open-browser)  │
└─────────────────────────────────────────────────────────────────┘
                                │
                                ▼
┌─────────────────────────────────────────────────────────────────┐
│                        Core Engine                               │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────────────┐  │
│  │   Scraper    │  │   Analyzer   │  │   Bid Manager        │  │
│  │  (requests/  │  │   (Ollama)   │  │  (snipe scheduler)   │  │
│  │   selenium)  │  │              │  │                      │  │
│  └──────────────┘  └──────────────┘  └──────────────────────┘  │
└─────────────────────────────────────────────────────────────────┘
                                │
                                ▼
┌─────────────────────────────────────────────────────────────────┐
│                      Data Layer (MySQL)                          │
│  tools.badcheese.com | user: steve | db: govdeals               │
└─────────────────────────────────────────────────────────────────┘
                                │
                                ▼
┌─────────────────────────────────────────────────────────────────┐
│                    External Services                             │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────────────┐  │
│  │ govdeals.com │  │   Ollama     │  │   Browser (xdg-open) │  │
│  │              │  │ gpu.badcheese│  │                      │  │
│  └──────────────┘  └──────────────┘  └──────────────────────┘  │
└─────────────────────────────────────────────────────────────────┘
```

---

## Database Schema (MySQL)

```sql
-- Configuration and settings
CREATE TABLE config (
    key_name VARCHAR(100) PRIMARY KEY,
    value TEXT,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);

-- User accounts for future web interface
CREATE TABLE users (
    id INT AUTO_INCREMENT PRIMARY KEY,
    username VARCHAR(100) UNIQUE NOT NULL,
    password_hash VARCHAR(255),
    email VARCHAR(255),
    govdeals_username VARCHAR(100),
    govdeals_password_encrypted TEXT,  -- AES encrypted
    home_zip VARCHAR(10) DEFAULT '80501',
    home_lat DECIMAL(10, 8),
    home_lng DECIMAL(11, 8),
    local_radius_miles INT DEFAULT 50,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);

-- Saved searches
CREATE TABLE saved_searches (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT,
    name VARCHAR(255) NOT NULL,
    search_type ENUM('local', 'nationwide') NOT NULL,
    category VARCHAR(100),  -- 'vehicles', 'computers', 'electronics', etc.
    keywords TEXT,
    min_price DECIMAL(10, 2),
    max_price DECIMAL(10, 2),
    min_year INT,  -- For vehicles
    max_year INT,
    max_mileage INT,
    exclude_keywords TEXT,  -- Comma-separated terms to exclude
    location_state VARCHAR(2),  -- NULL for nationwide
    is_active BOOLEAN DEFAULT TRUE,
    notify_new BOOLEAN DEFAULT TRUE,
    last_run_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id)
);

-- Auction listings
CREATE TABLE auctions (
    id INT AUTO_INCREMENT PRIMARY KEY,
    govdeals_id VARCHAR(100) UNIQUE NOT NULL,  -- Their internal ID
    url VARCHAR(500) NOT NULL,
    title VARCHAR(500) NOT NULL,
    description TEXT,
    category VARCHAR(100),
    subcategory VARCHAR(100),

    -- Location
    seller_name VARCHAR(255),
    seller_city VARCHAR(100),
    seller_state VARCHAR(2),
    seller_zip VARCHAR(10),
    latitude DECIMAL(10, 8),
    longitude DECIMAL(11, 8),
    distance_miles DECIMAL(10, 2),  -- From user's home

    -- Pricing
    current_price DECIMAL(10, 2),
    starting_price DECIMAL(10, 2),
    bid_count INT DEFAULT 0,

    -- Timing
    auction_end DATETIME,
    time_remaining_seconds INT,  -- Computed on last update

    -- Vehicle-specific fields
    vehicle_year INT,
    vehicle_make VARCHAR(50),
    vehicle_model VARCHAR(100),
    vehicle_vin VARCHAR(20),
    vehicle_mileage INT,
    vehicle_condition VARCHAR(50),

    -- Status tracking
    status ENUM('active', 'ended', 'won', 'lost', 'cancelled') DEFAULT 'active',

    -- Scraping metadata
    first_seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    raw_html MEDIUMTEXT,  -- Store for re-parsing if needed

    INDEX idx_auction_end (auction_end),
    INDEX idx_status (status),
    INDEX idx_category (category),
    INDEX idx_govdeals_id (govdeals_id)
);

-- Price history for tracking
CREATE TABLE price_history (
    id INT AUTO_INCREMENT PRIMARY KEY,
    auction_id INT NOT NULL,
    price DECIMAL(10, 2) NOT NULL,
    bid_count INT,
    recorded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (auction_id) REFERENCES auctions(id),
    INDEX idx_auction_recorded (auction_id, recorded_at)
);

-- AI analysis results
CREATE TABLE ai_analysis (
    id INT AUTO_INCREMENT PRIMARY KEY,
    auction_id INT NOT NULL,
    model_used VARCHAR(50),  -- 'qwen3:3b', 'qwen:8b'

    -- Analysis results
    is_drivable BOOLEAN,
    is_road_legal BOOLEAN,
    condition_score INT,  -- 1-10
    condition_summary TEXT,
    issues_found TEXT,  -- JSON array of issues
    estimated_repair_cost DECIMAL(10, 2),
    estimated_market_value DECIMAL(10, 2),
    profit_potential DECIMAL(10, 2),
    profit_potential_pct DECIMAL(5, 2),

    -- Ranking
    overall_score INT,  -- 1-100, computed score
    recommendation ENUM('strong_buy', 'buy', 'maybe', 'pass', 'avoid'),
    recommendation_reason TEXT,

    -- For non-vehicles
    item_quality_score INT,  -- 1-10
    item_summary TEXT,

    analyzed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    raw_response TEXT,  -- Full Ollama response for debugging

    FOREIGN KEY (auction_id) REFERENCES auctions(id),
    UNIQUE KEY unique_auction_analysis (auction_id, model_used)
);

-- User's watched auctions
CREATE TABLE watched_auctions (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT,
    auction_id INT NOT NULL,
    max_bid DECIMAL(10, 2),  -- Maximum auto-bid amount
    snipe_enabled BOOLEAN DEFAULT FALSE,
    snipe_seconds_before INT DEFAULT 30,  -- Configurable per-auction
    snipe_amount DECIMAL(10, 2),  -- Amount to bid when sniping
    notes TEXT,
    priority ENUM('low', 'medium', 'high') DEFAULT 'medium',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id),
    FOREIGN KEY (auction_id) REFERENCES auctions(id),
    UNIQUE KEY unique_user_auction (user_id, auction_id)
);

-- Bid history (our bids)
CREATE TABLE bids (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT,
    auction_id INT NOT NULL,
    amount DECIMAL(10, 2) NOT NULL,
    bid_type ENUM('manual', 'auto', 'snipe') NOT NULL,
    status ENUM('pending', 'submitted', 'accepted', 'rejected', 'error') DEFAULT 'pending',
    scheduled_for DATETIME,  -- For snipe bids
    submitted_at DATETIME,
    response_message TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id),
    FOREIGN KEY (auction_id) REFERENCES auctions(id)
);

-- Top 10 reports
CREATE TABLE reports (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT,
    report_type ENUM('vehicles', 'computers', 'all') NOT NULL,
    title VARCHAR(255),
    summary TEXT,  -- AI-generated summary
    top_picks JSON,  -- Array of auction IDs with reasons
    generated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    html_output MEDIUMTEXT,  -- Static HTML for viewing
    FOREIGN KEY (user_id) REFERENCES users(id)
);

-- Session tokens for future web interface
CREATE TABLE sessions (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    token VARCHAR(255) UNIQUE NOT NULL,
    expires_at DATETIME NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id)
);

-- API tokens for future web interface
CREATE TABLE api_tokens (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    token VARCHAR(255) UNIQUE NOT NULL,
    name VARCHAR(100),
    permissions JSON,  -- ['read', 'write', 'bid']
    last_used_at DATETIME,
    expires_at DATETIME,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id)
);
```

---

## Module Design

### 1. Scraper Module (`scraper/`)

**Approach (in order of preference):**
1. **Direct API** - Check if govdeals has a public or semi-public API
2. **Requests + BeautifulSoup** - Parse HTML directly (preferred)
3. **Selenium** - Only if JavaScript rendering is required

**Key Classes:**
```python
class GovDealsScraper:
    def search(self, query: str, category: str = None,
               location: tuple = None, radius: int = None) -> List[AuctionListing]
    def get_auction_details(self, auction_id: str) -> AuctionDetails
    def get_auction_images(self, auction_id: str) -> List[str]
    def login(self, username: str, password: str) -> bool
    def place_bid(self, auction_id: str, amount: float) -> BidResult
```

**Search URLs to implement:**
- Local search: `https://www.govdeals.com/index.cfm?fa=Main.AdvSearchResultsNew&zipCode=80202&radius=50`
- Category search: Vehicles, Computers, Electronics
- Keyword search with filters

### 2. Analyzer Module (`analyzer/`)

**Ollama Integration:**
```python
class OllamaAnalyzer:
    def __init__(self, base_url="http://gpu.badcheese.com:11434"):
        self.base_url = base_url
        self.models = ["qwen3:3b", "qwen:8b"]  # 3b for quick, 8b for detailed

    def analyze_vehicle(self, auction: AuctionDetails) -> VehicleAnalysis
    def analyze_item(self, auction: AuctionDetails) -> ItemAnalysis
    def generate_top_10(self, auctions: List[AuctionAnalysis]) -> Top10Report
```

**Vehicle Analysis Prompt Template:**
```
Analyze this government auction vehicle listing:

Title: {title}
Year: {year} | Make: {make} | Model: {model}
Mileage: {mileage}
Current Price: ${price}
Location: {city}, {state} (Distance: {distance} miles from Denver, CO)

Description:
{description}

IMPORTANT: I need to drive this vehicle from {state} back to Colorado.

Analyze and respond in JSON format:
{
    "is_drivable": true/false,
    "is_road_legal": true/false,
    "drivability_issues": ["list of issues preventing driving"],
    "condition_score": 1-10,
    "condition_summary": "brief condition summary",
    "major_issues": ["list of major problems"],
    "minor_issues": ["list of minor problems"],
    "estimated_repair_cost": dollar_amount,
    "estimated_market_value": dollar_amount,
    "profit_potential": dollar_amount,
    "recommendation": "strong_buy/buy/maybe/pass/avoid",
    "recommendation_reason": "why this recommendation"
}
```

**Top 10 Generation (chunked for token limits):**
1. First pass: Score each vehicle (qwen3:3b - fast)
2. Filter to top 50 by score
3. Detailed analysis of top 50 (qwen:8b)
4. Generate final top 10 with reasoning

### 3. Bid Manager Module (`bidding/`)

```python
class BidManager:
    def __init__(self, db: Database, scraper: GovDealsScraper):
        pass

    def schedule_snipe(self, auction_id: int, amount: float,
                       seconds_before: int = 30) -> SnipeJob
    def cancel_snipe(self, job_id: int) -> bool
    def run_snipe_daemon(self) -> None  # Background process
    def execute_bid(self, auction_id: int, amount: float) -> BidResult
```

**Snipe Scheduling:**
- Uses APScheduler or similar for precise timing
- Monitors auction end time (refreshes periodically)
- Executes bid at configured seconds before end
- Handles govdeals' anti-bot measures if any

### 4. CLI Interface (`cli.py`)

```bash
# Search commands
govdeals search "computer" --local --radius 50
govdeals search "ford f150" --category vehicles --nationwide --max-price 10000
govdeals search --saved "my-truck-search"

# Saved searches
govdeals searches list
govdeals searches create "cheap-trucks" --keywords "ford,chevy,truck" --max-price 8000 --min-year 2005
govdeals searches run "cheap-trucks"
govdeals searches delete "cheap-trucks"

# Auction management
govdeals watch <auction-id> --max-bid 5000 --snipe --snipe-seconds 15
govdeals unwatch <auction-id>
govdeals watched list
govdeals update --watched  # Bulk update watched auctions
govdeals update --all      # Update all active auctions

# Viewing
govdeals show <auction-id>
govdeals open <auction-id>  # Opens in browser
govdeals images <auction-id>  # Downloads/displays images

# Analysis
govdeals analyze <auction-id>
govdeals analyze --watched --pending  # Analyze all unanalyzed watched
govdeals analyze --category vehicles --batch  # Batch analyze vehicles

# Reports
govdeals report --vehicles --top 10
govdeals report --local --top 10
govdeals report --html --output report.html

# Bidding
govdeals bid <auction-id> <amount>
govdeals snipe <auction-id> <amount> --seconds 30
govdeals bids list
govdeals snipes list
govdeals snipes cancel <snipe-id>

# Full pipeline
govdeals morning-run  # Scrape, analyze, generate report
```

---

## Scoring Algorithm

### Vehicle Deal Score (0-100)

```python
def calculate_vehicle_score(auction, analysis):
    score = 50  # Base score

    # Must be drivable (deal-breaker)
    if not analysis.is_drivable or not analysis.is_road_legal:
        return 0

    # Profit potential (+/- 20 points)
    profit_pct = analysis.profit_potential / auction.current_price * 100
    if profit_pct > 100:
        score += 20
    elif profit_pct > 50:
        score += 15
    elif profit_pct > 25:
        score += 10
    elif profit_pct < 0:
        score -= 20

    # Condition (+/- 15 points)
    score += (analysis.condition_score - 5) * 3

    # Distance penalty (up to -15 points)
    if auction.distance_miles > 2000:
        score -= 15
    elif auction.distance_miles > 1500:
        score -= 10
    elif auction.distance_miles > 1000:
        score -= 5

    # Bid competition (-10 points for hot auctions)
    if auction.bid_count > 20:
        score -= 10
    elif auction.bid_count > 10:
        score -= 5

    # Time urgency bonus (+5 for ending soon with low bids)
    if auction.time_remaining_seconds < 86400 and auction.bid_count < 5:
        score += 5

    # Popular makes bonus (+5)
    popular_makes = ['toyota', 'honda', 'ford', 'chevrolet']
    if auction.vehicle_make.lower() in popular_makes:
        score += 5

    return max(0, min(100, score))
```

---

## Configuration File

`~/.govdeals/config.yaml`:
```yaml
database:
  host: tools.badcheese.com
  user: steve
  password: koala1
  database: govdeals

ollama:
  base_url: http://gpu.badcheese.com:11434
  quick_model: qwen3:3b
  detailed_model: qwen:8b

user:
  home_zip: "80501"
  home_lat: 40.1672
  home_lng: -105.1019
  local_radius: 50

defaults:
  snipe_seconds: 30
  max_results: 100

scraper:
  delay_between_requests: 2  # seconds
  user_agent: "Mozilla/5.0..."

categories:
  local:
    - computers
    - electronics
    - office equipment
  nationwide:
    - vehicles

vehicle_filters:
  min_year: 2005
  exclude_types:
    - semi truck
    - military
    - tractor
    - utility
    - bus
    - trailer
```

---

## Output Examples

### CLI Output - Search Results
```
$ govdeals search "pickup truck" --max-price 8000 --min-year 2010

Found 23 auctions matching your criteria:

ID       Price    Bids  Ends In    Location          Title
──────────────────────────────────────────────────────────────────────
4521789  $3,200   5     2d 4h      Austin, TX        2012 Ford F-150 XL
4521834  $4,100   12    1d 2h      Phoenix, AZ       2011 Chevrolet Silverado
4522001  $2,800   3     4d 6h      Tampa, FL         2010 Dodge Ram 1500
...

Use 'govdeals show <id>' for details or 'govdeals watch <id>' to track
```

### CLI Output - Analysis
```
$ govdeals analyze 4521789

Auction #4521789: 2012 Ford F-150 XL
════════════════════════════════════════════════════════════════════

Current Price: $3,200 (5 bids)
Location: Austin, TX (932 miles from Denver)
Ends: 2024-01-15 14:30 MST (2 days, 4 hours)

AI Analysis (qwen:8b):
─────────────────────────────────────────
Drivable: ✓ Yes
Road Legal: ✓ Yes
Condition Score: 7/10

Summary: Vehicle is in good running condition with minor cosmetic
issues. Inspection report confirms engine starts and runs, transmission
shifts through all gears. Minor rust on rear wheel wells.

Issues Found:
  • Minor rust on rear wheel wells (cosmetic)
  • A/C needs recharge
  • Small dent on tailgate

Estimated Repair Cost: $400
Estimated Market Value: $8,500-$10,000
Profit Potential: $4,900-$6,400 (153%-200%)

Recommendation: ★★★★☆ STRONG BUY
Reason: Low current bid, good condition, popular model with strong
resale value. Distance is moderate. Excellent flip potential.

[w]atch  [b]id  [o]pen in browser  [q]uit
```

### HTML Report Output
```html
<!-- Generated static HTML for viewing top 10 -->
<!DOCTYPE html>
<html>
<head>
    <title>GovDeals Top 10 Vehicles - 2024-01-13</title>
    <style>/* Embedded CSS for standalone viewing */</style>
</head>
<body>
    <h1>Top 10 Vehicle Deals - January 13, 2024</h1>
    <p class="summary">
        Analyzed 847 vehicle auctions. Found 234 drivable vehicles.
        Here are the top 10 opportunities based on profit potential,
        condition, and distance from Denver.
    </p>

    <div class="ranking">
        <div class="rank-1">
            <h2>#1: 2012 Ford F-150 XL - Austin, TX</h2>
            <div class="details">
                <span class="price">Current: $3,200</span>
                <span class="profit">Potential profit: $5,500 (172%)</span>
                <span class="score">Score: 92/100</span>
            </div>
            <p class="why">
                <strong>Why #1?</strong> Best combination of low price,
                excellent condition (7/10), high profit margin, and
                reasonable distance. Popular F-150 model sells quickly.
            </p>
            <a href="https://govdeals.com/..." target="_blank">View Auction</a>
        </div>
        <!-- ... more rankings ... -->
    </div>
</body>
</html>
```

---

## Implementation Phases

### Phase 1: Foundation (MVP)
- [ ] Project setup, dependencies, config
- [ ] MySQL database schema creation
- [ ] Basic scraper (search + details)
- [ ] CLI framework with basic commands
- [ ] Watch/unwatch functionality

### Phase 2: Intelligence
- [ ] Ollama integration
- [ ] Vehicle analysis prompts
- [ ] Scoring algorithm
- [ ] Top 10 report generation

### Phase 3: Automation
- [ ] Saved searches
- [ ] Bid placement
- [ ] Snipe scheduling daemon
- [ ] Morning run pipeline

### Phase 4: Polish
- [ ] HTML report generation
- [ ] Image handling
- [ ] Price history tracking
- [ ] Better error handling

### Phase 5: Future (Nice to Have)
- [ ] Web interface (JavaScript/React)
- [ ] Mobile notifications
- [ ] More sophisticated ML analysis
- [ ] Historical deal analysis

---

## Security Considerations

1. **Credentials Storage**: GovDeals password stored AES-encrypted
2. **MySQL Password**: Stored in config file with restricted permissions (600)
3. **Rate Limiting**: Respect govdeals.com, don't hammer their servers
4. **Session Management**: Handle login sessions properly, don't leave stale sessions

---

## Dependencies

```
# Core
requests>=2.28.0
beautifulsoup4>=4.11.0
mysql-connector-python>=8.0.0
click>=8.0.0  # CLI framework
pyyaml>=6.0

# Analysis
httpx>=0.24.0  # For async Ollama calls

# Scheduling
apscheduler>=3.10.0

# Optional (if Selenium needed)
selenium>=4.0.0
webdriver-manager>=3.8.0

# Utilities
python-dateutil>=2.8.0
geopy>=2.3.0  # Distance calculations
tabulate>=0.9.0  # CLI tables
rich>=13.0.0  # Pretty CLI output
```

---

## Questions Resolved

| Question | Answer |
|----------|--------|
| Location | Longmont, CO (80501) |
| Local radius | 50 miles |
| Car year filter | 2005+ |
| Database | MySQL on tools.badcheese.com |
| Snipe timing | Configurable per-auction (default 30 sec) |
| Price limits | Custom per-search |
| Web interface | Plan in schema, implement later |

---

## Next Steps

1. Research govdeals.com structure (inspect network traffic, find APIs)
2. Create MySQL database and tables
3. Start implementing scraper module
4. Build out from there based on what works

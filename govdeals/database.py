"""Database management for GovDeals CLI."""

import mysql.connector
from mysql.connector import Error
from contextlib import contextmanager
from typing import Optional, List, Dict, Any
from datetime import datetime
from .config import get_config, DatabaseConfig


SCHEMA_VERSION = 1

SCHEMA_SQL = """
-- Configuration and settings
CREATE TABLE IF NOT EXISTS config (
    key_name VARCHAR(100) PRIMARY KEY,
    value TEXT,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);

-- User accounts for future web interface
CREATE TABLE IF NOT EXISTS users (
    id INT AUTO_INCREMENT PRIMARY KEY,
    username VARCHAR(100) UNIQUE NOT NULL,
    password_hash VARCHAR(255),
    email VARCHAR(255),
    govdeals_username VARCHAR(100),
    govdeals_password_encrypted TEXT,
    home_zip VARCHAR(10) DEFAULT '80501',
    home_lat DECIMAL(10, 8),
    home_lng DECIMAL(11, 8),
    local_radius_miles INT DEFAULT 50,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);

-- Saved searches
CREATE TABLE IF NOT EXISTS saved_searches (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT,
    name VARCHAR(255) NOT NULL,
    search_type ENUM('local', 'nationwide') NOT NULL,
    category VARCHAR(100),
    keywords TEXT,
    min_price DECIMAL(10, 2),
    max_price DECIMAL(10, 2),
    min_year INT,
    max_year INT,
    max_mileage INT,
    exclude_keywords TEXT,
    location_state VARCHAR(2),
    is_active BOOLEAN DEFAULT TRUE,
    notify_new BOOLEAN DEFAULT TRUE,
    last_run_at TIMESTAMP NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

-- Auction listings
CREATE TABLE IF NOT EXISTS auctions (
    id INT AUTO_INCREMENT PRIMARY KEY,
    govdeals_id VARCHAR(100) UNIQUE NOT NULL,
    url VARCHAR(500) NOT NULL,
    title VARCHAR(500) NOT NULL,
    description TEXT,
    category VARCHAR(100),
    subcategory VARCHAR(100),

    seller_name VARCHAR(255),
    seller_city VARCHAR(100),
    seller_state VARCHAR(2),
    seller_zip VARCHAR(10),
    latitude DECIMAL(10, 8),
    longitude DECIMAL(11, 8),
    distance_miles DECIMAL(10, 2),

    current_price DECIMAL(10, 2),
    starting_price DECIMAL(10, 2),
    bid_count INT DEFAULT 0,

    auction_end DATETIME,
    time_remaining_seconds INT,

    vehicle_year INT,
    vehicle_make VARCHAR(50),
    vehicle_model VARCHAR(100),
    vehicle_vin VARCHAR(20),
    vehicle_mileage INT,
    vehicle_condition VARCHAR(50),

    status ENUM('active', 'ended', 'won', 'lost', 'cancelled') DEFAULT 'active',
    has_reserve BOOLEAN DEFAULT FALSE,
    reserve_met BOOLEAN DEFAULT TRUE,
    ignored BOOLEAN DEFAULT FALSE,
    ignore_reason VARCHAR(255),

    first_seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    raw_html MEDIUMTEXT,

    INDEX idx_auction_end (auction_end),
    INDEX idx_status (status),
    INDEX idx_category (category),
    INDEX idx_govdeals_id (govdeals_id),
    INDEX idx_vehicle_year (vehicle_year),
    INDEX idx_current_price (current_price)
);

-- Price history for tracking
CREATE TABLE IF NOT EXISTS price_history (
    id INT AUTO_INCREMENT PRIMARY KEY,
    auction_id INT NOT NULL,
    price DECIMAL(10, 2) NOT NULL,
    bid_count INT,
    recorded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (auction_id) REFERENCES auctions(id) ON DELETE CASCADE,
    INDEX idx_auction_recorded (auction_id, recorded_at)
);

-- AI analysis results
CREATE TABLE IF NOT EXISTS ai_analysis (
    id INT AUTO_INCREMENT PRIMARY KEY,
    auction_id INT NOT NULL,
    model_used VARCHAR(50),

    is_drivable BOOLEAN,
    is_road_legal BOOLEAN,
    condition_score INT,
    condition_summary TEXT,
    issues_found TEXT,
    estimated_repair_cost DECIMAL(10, 2),
    estimated_market_value DECIMAL(10, 2),
    profit_potential DECIMAL(10, 2),
    profit_potential_pct DECIMAL(5, 2),

    overall_score INT,
    recommendation ENUM('strong_buy', 'buy', 'maybe', 'pass', 'avoid'),
    recommendation_reason TEXT,

    item_quality_score INT,
    item_summary TEXT,

    analyzed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    raw_response TEXT,

    FOREIGN KEY (auction_id) REFERENCES auctions(id) ON DELETE CASCADE,
    UNIQUE KEY unique_auction_analysis (auction_id, model_used)
);

-- User's watched auctions
CREATE TABLE IF NOT EXISTS watched_auctions (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT,
    auction_id INT NOT NULL,
    max_bid DECIMAL(10, 2),
    snipe_enabled BOOLEAN DEFAULT FALSE,
    snipe_seconds_before INT DEFAULT 30,
    snipe_amount DECIMAL(10, 2),
    notes TEXT,
    priority ENUM('low', 'medium', 'high') DEFAULT 'medium',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (auction_id) REFERENCES auctions(id) ON DELETE CASCADE,
    UNIQUE KEY unique_user_auction (user_id, auction_id)
);

-- Bid history (our bids)
CREATE TABLE IF NOT EXISTS bids (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT,
    auction_id INT NOT NULL,
    amount DECIMAL(10, 2) NOT NULL,
    bid_type ENUM('manual', 'auto', 'snipe') NOT NULL,
    status ENUM('pending', 'submitted', 'accepted', 'rejected', 'error') DEFAULT 'pending',
    scheduled_for DATETIME,
    submitted_at DATETIME,
    response_message TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (auction_id) REFERENCES auctions(id) ON DELETE CASCADE
);

-- Top 10 reports
CREATE TABLE IF NOT EXISTS reports (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT,
    report_type ENUM('vehicles', 'computers', 'all') NOT NULL,
    title VARCHAR(255),
    summary TEXT,
    top_picks JSON,
    generated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    html_output MEDIUMTEXT,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

-- Session tokens for future web interface
CREATE TABLE IF NOT EXISTS sessions (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    token VARCHAR(255) UNIQUE NOT NULL,
    expires_at DATETIME NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

-- API tokens for future web interface
CREATE TABLE IF NOT EXISTS api_tokens (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    token VARCHAR(255) UNIQUE NOT NULL,
    name VARCHAR(100),
    permissions JSON,
    last_used_at DATETIME,
    expires_at DATETIME,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

-- Insert default user
INSERT IGNORE INTO users (id, username, home_zip, home_lat, home_lng, local_radius_miles)
VALUES (1, 'default', '80501', 40.1672, -105.1019, 50);

-- Insert schema version
INSERT INTO config (key_name, value) VALUES ('schema_version', '1')
ON DUPLICATE KEY UPDATE value = '1';
"""


class Database:
    """Database connection and operations handler."""

    def __init__(self, config: Optional[DatabaseConfig] = None):
        if config is None:
            config = get_config().database
        self.config = config
        self._connection = None

    def connect(self) -> mysql.connector.MySQLConnection:
        """Get database connection."""
        if self._connection is None or not self._connection.is_connected():
            self._connection = mysql.connector.connect(
                host=self.config.host,
                user=self.config.user,
                password=self.config.password,
                database=self.config.database,
                port=self.config.port,
                autocommit=True,
            )
        return self._connection

    def close(self):
        """Close database connection."""
        if self._connection and self._connection.is_connected():
            self._connection.close()
            self._connection = None

    @contextmanager
    def cursor(self, dictionary=True):
        """Context manager for database cursor."""
        conn = self.connect()
        cursor = conn.cursor(dictionary=dictionary)
        try:
            yield cursor
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            cursor.close()

    def init_schema(self):
        """Initialize database schema."""
        conn = self.connect()
        cursor = conn.cursor()
        try:
            # Split and execute each statement
            for statement in SCHEMA_SQL.split(";"):
                statement = statement.strip()
                if statement:
                    cursor.execute(statement)
            conn.commit()
            print("Database schema initialized successfully.")
        except Error as e:
            print(f"Error initializing schema: {e}")
            raise
        finally:
            cursor.close()

    # Auction operations
    def upsert_auction(self, auction_data: Dict[str, Any]) -> int:
        """Insert or update an auction record. Returns the auction ID."""
        with self.cursor() as cursor:
            # Check if auction exists
            cursor.execute(
                "SELECT id FROM auctions WHERE govdeals_id = %s",
                (auction_data["govdeals_id"],),
            )
            existing = cursor.fetchone()

            if existing:
                # Update existing
                auction_id = existing["id"]
                update_fields = []
                update_values = []
                for key, value in auction_data.items():
                    if key != "govdeals_id":
                        update_fields.append(f"{key} = %s")
                        update_values.append(value)
                update_values.append(auction_data["govdeals_id"])

                cursor.execute(
                    f"UPDATE auctions SET {', '.join(update_fields)} WHERE govdeals_id = %s",
                    update_values,
                )

                # Record price history if price changed
                if "current_price" in auction_data:
                    cursor.execute(
                        """INSERT INTO price_history (auction_id, price, bid_count)
                           VALUES (%s, %s, %s)""",
                        (
                            auction_id,
                            auction_data.get("current_price"),
                            auction_data.get("bid_count"),
                        ),
                    )
            else:
                # Insert new
                fields = list(auction_data.keys())
                placeholders = ", ".join(["%s"] * len(fields))
                cursor.execute(
                    f"INSERT INTO auctions ({', '.join(fields)}) VALUES ({placeholders})",
                    list(auction_data.values()),
                )
                auction_id = cursor.lastrowid

            return auction_id

    def get_auction(self, auction_id: int = None, govdeals_id: str = None) -> Optional[Dict]:
        """Get auction by ID or govdeals_id."""
        with self.cursor() as cursor:
            if auction_id:
                cursor.execute("SELECT * FROM auctions WHERE id = %s", (auction_id,))
            elif govdeals_id:
                cursor.execute(
                    "SELECT * FROM auctions WHERE govdeals_id = %s", (govdeals_id,)
                )
            else:
                return None
            return cursor.fetchone()

    def get_auctions(
        self,
        status: str = None,
        category: str = None,
        min_price: float = None,
        max_price: float = None,
        min_year: int = None,
        state: str = None,
        states: List[str] = None,
        include_ignored: bool = False,
        limit: int = 100,
    ) -> List[Dict]:
        """Get auctions with optional filters."""
        query = "SELECT * FROM auctions WHERE 1=1"
        params = []

        if not include_ignored:
            query += " AND (ignored IS NULL OR ignored = FALSE)"
        if status:
            query += " AND status = %s"
            params.append(status)
        if category:
            query += " AND category = %s"
            params.append(category)
        if min_price is not None:
            query += " AND current_price >= %s"
            params.append(min_price)
        if max_price is not None:
            query += " AND current_price <= %s"
            params.append(max_price)
        if min_year is not None:
            query += " AND vehicle_year >= %s"
            params.append(min_year)
        if state:
            query += " AND seller_state = %s"
            params.append(state)
        if states:
            placeholders = ",".join(["%s"] * len(states))
            query += f" AND seller_state IN ({placeholders})"
            params.extend(states)

        query += " ORDER BY auction_end ASC LIMIT %s"
        params.append(limit)

        with self.cursor() as cursor:
            cursor.execute(query, params)
            return cursor.fetchall()

    # Ignore operations
    def ignore_auction(self, auction_id: int, reason: str = None) -> bool:
        """Mark an auction as ignored."""
        with self.cursor() as cursor:
            cursor.execute(
                "UPDATE auctions SET ignored = TRUE, ignore_reason = %s WHERE id = %s",
                (reason, auction_id),
            )
            return cursor.rowcount > 0

    def ignore_auctions(self, auction_ids: List[int], reason: str = None) -> int:
        """Mark multiple auctions as ignored. Returns count of updated rows."""
        if not auction_ids:
            return 0
        with self.cursor() as cursor:
            placeholders = ",".join(["%s"] * len(auction_ids))
            cursor.execute(
                f"UPDATE auctions SET ignored = TRUE, ignore_reason = %s WHERE id IN ({placeholders})",
                [reason] + auction_ids,
            )
            return cursor.rowcount

    def unignore_auction(self, auction_id: int) -> bool:
        """Remove ignored flag from an auction."""
        with self.cursor() as cursor:
            cursor.execute(
                "UPDATE auctions SET ignored = FALSE, ignore_reason = NULL WHERE id = %s",
                (auction_id,),
            )
            return cursor.rowcount > 0

    def delete_auction(self, auction_id: int) -> bool:
        """Permanently delete an auction from database."""
        with self.cursor() as cursor:
            cursor.execute("DELETE FROM auctions WHERE id = %s", (auction_id,))
            return cursor.rowcount > 0

    def delete_auctions(self, auction_ids: List[int]) -> int:
        """Permanently delete multiple auctions. Returns count of deleted rows."""
        if not auction_ids:
            return 0
        with self.cursor() as cursor:
            placeholders = ",".join(["%s"] * len(auction_ids))
            cursor.execute(f"DELETE FROM auctions WHERE id IN ({placeholders})", auction_ids)
            return cursor.rowcount

    def get_ignored_auctions(self, limit: int = 100) -> List[Dict]:
        """Get all ignored auctions."""
        with self.cursor() as cursor:
            cursor.execute(
                "SELECT * FROM auctions WHERE ignored = TRUE ORDER BY last_updated_at DESC LIMIT %s",
                (limit,),
            )
            return cursor.fetchall()

    def get_active_vehicle_auctions(self, min_year: int = 2005) -> List[Dict]:
        """Get active vehicle auctions meeting criteria."""
        # Vehicle category codes: 10=Automobiles, 12=Trucks, 88=SUVs, 90=Vans, 94*=Various vehicles
        vehicle_categories = ['10', '12', '88', '90', '94A', '94B', '94C', '94D', '94J', '94L', '94R']
        placeholders = ','.join(['%s'] * len(vehicle_categories))
        with self.cursor() as cursor:
            cursor.execute(
                f"""SELECT * FROM auctions
                   WHERE status = 'active'
                   AND (category IN ({placeholders}) OR vehicle_year IS NOT NULL)
                   AND (vehicle_year IS NULL OR vehicle_year >= %s)
                   AND (ignored IS NULL OR ignored = FALSE)
                   ORDER BY auction_end ASC""",
                vehicle_categories + [min_year],
            )
            return cursor.fetchall()

    # Watch operations
    def watch_auction(
        self,
        auction_id: int,
        user_id: int = 1,
        max_bid: float = None,
        snipe_enabled: bool = False,
        snipe_seconds: int = 30,
        snipe_amount: float = None,
        notes: str = None,
        priority: str = "medium",
    ) -> int:
        """Add auction to watch list."""
        with self.cursor() as cursor:
            cursor.execute(
                """INSERT INTO watched_auctions
                   (user_id, auction_id, max_bid, snipe_enabled, snipe_seconds_before,
                    snipe_amount, notes, priority)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                   ON DUPLICATE KEY UPDATE
                   max_bid = VALUES(max_bid),
                   snipe_enabled = VALUES(snipe_enabled),
                   snipe_seconds_before = VALUES(snipe_seconds_before),
                   snipe_amount = VALUES(snipe_amount),
                   notes = VALUES(notes),
                   priority = VALUES(priority)""",
                (
                    user_id,
                    auction_id,
                    max_bid,
                    snipe_enabled,
                    snipe_seconds,
                    snipe_amount,
                    notes,
                    priority,
                ),
            )
            return cursor.lastrowid

    def unwatch_auction(self, auction_id: int, user_id: int = 1) -> bool:
        """Remove auction from watch list."""
        with self.cursor() as cursor:
            cursor.execute(
                "DELETE FROM watched_auctions WHERE auction_id = %s AND user_id = %s",
                (auction_id, user_id),
            )
            return cursor.rowcount > 0

    def get_watched_auctions(self, user_id: int = 1) -> List[Dict]:
        """Get all watched auctions with auction details."""
        with self.cursor() as cursor:
            cursor.execute(
                """SELECT w.*, a.*
                   FROM watched_auctions w
                   JOIN auctions a ON w.auction_id = a.id
                   WHERE w.user_id = %s
                   ORDER BY a.auction_end ASC""",
                (user_id,),
            )
            return cursor.fetchall()

    # Analysis operations
    def save_analysis(self, auction_id: int, analysis_data: Dict[str, Any]) -> int:
        """Save AI analysis results."""
        with self.cursor() as cursor:
            fields = ["auction_id"] + list(analysis_data.keys())
            values = [auction_id] + list(analysis_data.values())
            placeholders = ", ".join(["%s"] * len(fields))

            cursor.execute(
                f"""INSERT INTO ai_analysis ({', '.join(fields)})
                    VALUES ({placeholders})
                    ON DUPLICATE KEY UPDATE {', '.join(f'{f} = VALUES({f})' for f in fields)}""",
                values,
            )
            return cursor.lastrowid

    def get_analysis(self, auction_id: int) -> Optional[Dict]:
        """Get analysis for an auction."""
        with self.cursor() as cursor:
            cursor.execute(
                "SELECT * FROM ai_analysis WHERE auction_id = %s ORDER BY analyzed_at DESC LIMIT 1",
                (auction_id,),
            )
            return cursor.fetchone()

    def get_unanalyzed_auctions(self, category: str = None, limit: int = 100, include_ignored: bool = False) -> List[Dict]:
        """Get auctions that haven't been analyzed yet."""
        query = """SELECT a.* FROM auctions a
                   LEFT JOIN ai_analysis ai ON a.id = ai.auction_id
                   WHERE ai.id IS NULL AND a.status = 'active'"""
        params = []

        if not include_ignored:
            query += " AND (a.ignored IS NULL OR a.ignored = FALSE)"

        if category:
            query += " AND a.category = %s"
            params.append(category)

        query += " ORDER BY a.auction_end ASC LIMIT %s"
        params.append(limit)

        with self.cursor() as cursor:
            cursor.execute(query, params)
            return cursor.fetchall()

    # Saved searches
    def create_saved_search(self, search_data: Dict[str, Any], user_id: int = 1) -> int:
        """Create a saved search."""
        search_data["user_id"] = user_id
        with self.cursor() as cursor:
            fields = list(search_data.keys())
            placeholders = ", ".join(["%s"] * len(fields))
            cursor.execute(
                f"INSERT INTO saved_searches ({', '.join(fields)}) VALUES ({placeholders})",
                list(search_data.values()),
            )
            return cursor.lastrowid

    def get_saved_searches(self, user_id: int = 1, active_only: bool = True) -> List[Dict]:
        """Get saved searches."""
        query = "SELECT * FROM saved_searches WHERE user_id = %s"
        params = [user_id]
        if active_only:
            query += " AND is_active = TRUE"
        with self.cursor() as cursor:
            cursor.execute(query, params)
            return cursor.fetchall()

    def delete_saved_search(self, search_id: int, user_id: int = 1) -> bool:
        """Delete a saved search."""
        with self.cursor() as cursor:
            cursor.execute(
                "DELETE FROM saved_searches WHERE id = %s AND user_id = %s",
                (search_id, user_id),
            )
            return cursor.rowcount > 0

    # Reports
    def save_report(self, report_data: Dict[str, Any], user_id: int = 1) -> int:
        """Save a generated report."""
        report_data["user_id"] = user_id
        with self.cursor() as cursor:
            fields = list(report_data.keys())
            placeholders = ", ".join(["%s"] * len(fields))
            cursor.execute(
                f"INSERT INTO reports ({', '.join(fields)}) VALUES ({placeholders})",
                list(report_data.values()),
            )
            return cursor.lastrowid

    def get_latest_report(self, report_type: str, user_id: int = 1) -> Optional[Dict]:
        """Get the latest report of a given type."""
        with self.cursor() as cursor:
            cursor.execute(
                """SELECT * FROM reports
                   WHERE report_type = %s AND user_id = %s
                   ORDER BY generated_at DESC LIMIT 1""",
                (report_type, user_id),
            )
            return cursor.fetchone()


def init_database():
    """Initialize the database with schema."""
    db = Database()
    db.init_schema()
    db.close()
    return db

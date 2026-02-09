"""Configuration management for GovDeals CLI."""

import os
import yaml
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional, List


CONFIG_DIR = Path.home() / ".govdeals"
CONFIG_FILE = CONFIG_DIR / "config.yaml"

DEFAULT_CONFIG = {
    "database": {
        "host": "localhost",
        "user": "your_db_user",
        "password": "your_db_password",
        "database": "govdeals",
        "port": 3306,
    },
    "ollama": {
        "base_url": "http://localhost:11434",
        "quick_model": "qwen3:4b",
        "detailed_model": "qwen3:14b",
        "timeout": 300,  # 5 minutes for long analyses
    },
    "user": {
        "home_zip": "80501",
        "home_lat": 40.1672,
        "home_lng": -105.1019,
        "local_radius": 50,
    },
    "defaults": {
        "snipe_seconds": 30,
        "max_results": 100,
    },
    "scraper": {
        "delay_between_requests": 2,
        "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "max_retries": 3,
    },
    "categories": {
        "local": ["computers", "electronics", "office equipment"],
        "nationwide": ["vehicles"],
    },
    "vehicle_filters": {
        "min_year": 2005,
        "exclude_types": [
            "semi truck",
            "military",
            "tractor",
            "utility",
            "bus",
            "trailer",
            "forklift",
            "loader",
            "excavator",
        ],
    },
}


@dataclass
class DatabaseConfig:
    host: str
    user: str
    password: str
    database: str
    port: int = 3306


@dataclass
class OllamaConfig:
    base_url: str
    quick_model: str
    detailed_model: str
    timeout: int = 300


@dataclass
class UserConfig:
    home_zip: str
    home_lat: float
    home_lng: float
    local_radius: int = 50


@dataclass
class ScraperConfig:
    delay_between_requests: int = 2
    user_agent: str = ""
    max_retries: int = 3


@dataclass
class Config:
    database: DatabaseConfig
    ollama: OllamaConfig
    user: UserConfig
    scraper: ScraperConfig
    defaults: dict = field(default_factory=dict)
    categories: dict = field(default_factory=dict)
    vehicle_filters: dict = field(default_factory=dict)


def ensure_config_dir():
    """Create config directory if it doesn't exist."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)


def load_config() -> Config:
    """Load configuration from file, creating default if needed."""
    ensure_config_dir()

    if not CONFIG_FILE.exists():
        save_config(DEFAULT_CONFIG)
        raw_config = DEFAULT_CONFIG
    else:
        with open(CONFIG_FILE, "r") as f:
            raw_config = yaml.safe_load(f)
        # Merge with defaults for any missing keys
        raw_config = _merge_configs(DEFAULT_CONFIG, raw_config)

    return Config(
        database=DatabaseConfig(**raw_config["database"]),
        ollama=OllamaConfig(**raw_config["ollama"]),
        user=UserConfig(**raw_config["user"]),
        scraper=ScraperConfig(**raw_config["scraper"]),
        defaults=raw_config["defaults"],
        categories=raw_config["categories"],
        vehicle_filters=raw_config["vehicle_filters"],
    )


def save_config(config_dict: dict):
    """Save configuration to file."""
    ensure_config_dir()
    with open(CONFIG_FILE, "w") as f:
        yaml.dump(config_dict, f, default_flow_style=False)


def _merge_configs(default: dict, override: dict) -> dict:
    """Recursively merge override into default."""
    result = default.copy()
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _merge_configs(result[key], value)
        else:
            result[key] = value
    return result


def get_config() -> Config:
    """Get the global configuration instance."""
    return load_config()

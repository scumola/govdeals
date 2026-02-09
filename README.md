# GovDeals Auction Hunter

A CLI tool for hunting deals on GovDeals.com government surplus auctions. Features AI-powered analysis via Ollama for scoring vehicle condition, drivability, and profit potential.

## Features

- **Search**: Query GovDeals auctions by keyword, category, and location
- **AI Analysis**: Ollama-powered scoring of vehicle condition and flip potential
- **Deal Scoring**: 0-100 scale considering drivability, profit, condition, distance
- **Watch & Bid**: Track auctions and set snipe bids
- **Top 10 Reports**: HTML deal reports with AI-generated rankings
- **Local + Nationwide**: Local computer gear (50mi radius) and nationwide vehicles

## Setup

1. Copy credential files:
```bash
cp govdeals/config.example.py govdeals/config.py
cp govdeals/scraper.example.py govdeals/scraper.py
```

2. Update `config.py` with MySQL credentials and Ollama URL

3. Update `scraper.py` with your GovDeals API key

4. Install dependencies:
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
pip install -e .
```

## Usage

```bash
govdeals search "ford f150" --nationwide --max-price 10000
govdeals analyze <auction_id>
govdeals watch <auction_id> --snipe --snipe-seconds 15
govdeals report --vehicles --top 10
govdeals morning-run
```

## Requirements

- Python 3.8+
- MySQL/MariaDB
- Ollama (for AI analysis)

## License

MIT

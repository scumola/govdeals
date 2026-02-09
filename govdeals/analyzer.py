"""AI-powered auction analysis using Ollama."""

import json
import re
import httpx
from typing import Optional, List, Dict, Any
from dataclasses import dataclass, asdict
from datetime import datetime

from .config import get_config, OllamaConfig
from .database import Database


@dataclass
class VehicleAnalysis:
    """AI analysis results for a vehicle auction."""

    is_drivable: bool = False
    is_road_legal: bool = False
    condition_score: int = 5  # 1-10
    condition_summary: str = ""
    issues_found: List[str] = None
    major_issues: List[str] = None
    minor_issues: List[str] = None
    estimated_repair_cost: float = 0.0
    estimated_market_value: float = 0.0
    profit_potential: float = 0.0
    profit_potential_pct: float = 0.0
    overall_score: int = 50  # 0-100
    recommendation: str = "maybe"  # strong_buy, buy, maybe, pass, avoid
    recommendation_reason: str = ""
    raw_response: str = ""

    def __post_init__(self):
        if self.issues_found is None:
            self.issues_found = []
        if self.major_issues is None:
            self.major_issues = []
        if self.minor_issues is None:
            self.minor_issues = []


@dataclass
class ItemAnalysis:
    """AI analysis results for a non-vehicle item."""

    item_quality_score: int = 5  # 1-10
    item_summary: str = ""
    condition_score: int = 5
    condition_summary: str = ""
    issues_found: List[str] = None
    estimated_value: float = 0.0
    overall_score: int = 50
    recommendation: str = "maybe"
    recommendation_reason: str = ""
    raw_response: str = ""

    def __post_init__(self):
        if self.issues_found is None:
            self.issues_found = []


class OllamaAnalyzer:
    """Analyzes auction listings using Ollama LLM."""

    def __init__(self, config: Optional[OllamaConfig] = None):
        self.config = config or get_config().ollama
        self.client = httpx.Client(timeout=self.config.timeout)

    def _call_ollama(self, prompt: str, model: str = None, system_prompt: str = None) -> str:
        """Make a request to Ollama API using chat endpoint."""
        if model is None:
            model = self.config.quick_model

        url = f"{self.config.base_url}/api/chat"

        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        payload = {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {
                "temperature": 0.3,  # Lower for more consistent analysis
                "num_predict": 4000,  # Longer for thinking models
            },
        }

        try:
            response = self.client.post(url, json=payload)
            response.raise_for_status()
            result = response.json()
            content = result.get("message", {}).get("content", "")
            # Strip qwen3 thinking tags
            content = self._strip_thinking_tags(content)
            return content
        except Exception as e:
            print(f"Ollama API error: {e}")
            raise

    def _strip_thinking_tags(self, text: str) -> str:
        """Remove qwen3 <think>...</think> tags from response."""
        # Remove content between <think> and </think>
        text = re.sub(r'<think>.*?</think>', '', text, flags=re.DOTALL)
        # Remove orphaned closing tags (sometimes only </think> appears)
        text = re.sub(r'</think>', '', text)
        # Remove orphaned opening tags
        text = re.sub(r'<think>', '', text)
        return text.strip()

    def _extract_json(self, text: str) -> dict:
        """Extract JSON from LLM response."""
        # First, try to find a JSON block that contains our expected keys
        # Use a more targeted pattern that looks for our specific structure
        patterns = [
            r'\{[^{}]*"is_drivable"[^{}]*\}',  # Simple object with is_drivable
            r'\{[^{}]*"is_drivable".*?"recommendation"[^}]*\}',  # Object with key fields
            r'\{[\s\S]*?"is_drivable"[\s\S]*?\}(?=\s*$|\s*\n)',  # Object at end of text
        ]

        for pattern in patterns:
            json_match = re.search(pattern, text, re.DOTALL)
            if json_match:
                json_str = json_match.group()
                # Clean up common issues
                json_str = re.sub(r',\s*}', '}', json_str)  # Remove trailing commas
                json_str = re.sub(r',\s*]', ']', json_str)  # Remove trailing commas in arrays
                try:
                    return json.loads(json_str)
                except json.JSONDecodeError:
                    continue

        # Try to find any complete JSON object (less greedy approach)
        # Walk through the text looking for balanced braces
        start_idx = text.find('{')
        while start_idx != -1:
            depth = 0
            for i, char in enumerate(text[start_idx:]):
                if char == '{':
                    depth += 1
                elif char == '}':
                    depth -= 1
                    if depth == 0:
                        json_str = text[start_idx:start_idx + i + 1]
                        try:
                            return json.loads(json_str)
                        except json.JSONDecodeError:
                            break
            start_idx = text.find('{', start_idx + 1)

        # Try to parse the whole response
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass

        return {}

    def analyze_vehicle(
        self,
        auction: Dict[str, Any],
        detailed: bool = False,
    ) -> VehicleAnalysis:
        """
        Analyze a vehicle auction listing.

        Args:
            auction: Auction data dict from database
            detailed: Use the more capable (slower) model
        """
        model = self.config.detailed_model if detailed else self.config.quick_model

        # Build reserve info
        has_reserve = auction.get('has_reserve', False)
        reserve_met = auction.get('reserve_met', True)
        reserve_info = ""
        if has_reserve:
            if reserve_met:
                reserve_info = "\n**Reserve:** Has reserve price (MET)"
            else:
                reserve_info = "\n**Reserve:** Has reserve price (NOT MET - bidding hasn't reached seller's minimum yet)"

        # Build the prompt
        prompt = f"""Analyze this government auction vehicle listing. I need to know if this vehicle can be driven from the auction location back to Colorado (long distance).

**Title:** {auction.get('title', 'Unknown')}
**Year:** {auction.get('vehicle_year', 'Unknown')}
**Make:** {auction.get('vehicle_make', 'Unknown')}
**Model:** {auction.get('vehicle_model', 'Unknown')}
**Mileage:** {auction.get('vehicle_mileage', 'Unknown')}
**VIN:** {auction.get('vehicle_vin', 'Unknown')}
**Current Price:** ${auction.get('current_price', 0):,.2f}
**Bid Count:** {auction.get('bid_count', 0)}{reserve_info}
**Location:** {auction.get('seller_city', '')}, {auction.get('seller_state', '')}
**Distance from Colorado:** {auction.get('distance_miles', 'Unknown')} miles

**Full Description:**
{auction.get('description', 'No description available')[:3000]}

---

IMPORTANT CONTEXT:
- This is a LEGITIMATE government surplus auction on GovDeals.com - NOT a private listing or scam
- Government agencies sell vehicles they no longer need through this platform
- Low prices are NORMAL early in auctions or when reserve isn't met - this is NOT suspicious
- If reserve is NOT MET, the current price may be very low but will likely increase
- Focus your analysis on the VEHICLE CONDITION from the description, not the current bid price

CRITICAL: Distinguish between INSTRUCTIONS and ACTUAL VEHICLE STATUS:
- Many listings include BOILERPLATE TEXT explaining what terms like "runs and drives" mean in general
- Look for SPECIFIC STATEMENTS about THIS vehicle like "This vehicle runs and drives" or "CEL is on"
- Ignore instructional text like "Vehicles listed as 'runs and drives' have been verified to..."
- The ACTUAL condition is usually in a section labeled "Condition", "Inspection Notes", or "Asset Details"
- If you can't find a SPECIFIC statement about whether THIS vehicle runs, mark is_drivable as false

MILEAGE HANDLING - VERY IMPORTANT:
- If mileage/odometer is NOT mentioned in the description, assume HIGH MILEAGE (100,000+ miles) for used vehicles
- NEVER assume 0 miles unless explicitly stated - government vehicles are NOT new
- A 2015+ vehicle should have at least 50,000-150,000 miles depending on age
- If no mileage is given, use these estimates: ~15,000 miles per year since the model year
- Example: A 2018 vehicle in 2026 = approximately 120,000 miles if not stated
- Factor the estimated mileage into your market value and profit calculations

RED FLAGS - These issues should SIGNIFICANTLY lower the score or result in PASS/AVOID:
- "CEL" or "Check Engine Light" on = mechanical problem, recommend PASS or AVOID
- "Does not run" or "Does not start" = NOT DRIVABLE, must be AVOID
- "Transmission issues/slipping" = expensive repair, lower score significantly
- "Salvage title" or "Rebuilt title" = major value impact, lower score
- "Flood damage" or "Water damage" = serious hidden damage, recommend AVOID
- "Frame damage" = structural issue, recommend AVOID
- "Engine knocking" or "Rod knock" = engine failure imminent, recommend AVOID
- "Overheats" or "Cooling system issues" = cannot drive long distance, recommend PASS
- Missing catalytic converter = illegal to drive in many states, note as major issue

CRITERIA FOR ASSESSMENT:
1. Vehicle MUST be drivable off the lot (starts, runs, drives) - look for "runs and drives" or similar
2. Vehicle MUST be road legal (all lights work, no major safety issues preventing highway use)
3. I want to drive this 500-2000 miles back to Colorado, so it needs to handle sustained highway driving
4. Looking for vehicles I can fix up and resell for profit - factor in ALL repair costs

For estimated_market_value: Use typical private party or retail value for this year/make/model/mileage.
For profit_potential: Calculate as (estimated_market_value - estimated_repair_cost - current_price).
If CEL is on, add $500-2000 to repair costs for diagnosis and potential repairs.

Analyze and respond with ONLY a JSON object (no other text):
{{
    "is_drivable": true/false,
    "is_road_legal": true/false,
    "drivability_reasoning": "brief explanation of drivability assessment",
    "condition_score": 1-10,
    "condition_summary": "2-3 sentence condition summary",
    "major_issues": ["list", "of", "major", "problems"],
    "minor_issues": ["list", "of", "minor", "issues"],
    "estimated_repair_cost": dollar_amount_number,
    "estimated_market_value": dollar_amount_number,
    "profit_potential": dollar_amount_number,
    "recommendation": "strong_buy/buy/maybe/pass/avoid",
    "recommendation_reason": "1-2 sentence explanation"
}}"""

        print(f"  Analyzing with {model}...")
        try:
            response = self._call_ollama(prompt, model)
            data = self._extract_json(response)

            if not data:
                print(f"  Warning: Could not parse JSON from response")
                return VehicleAnalysis(
                    raw_response=response,
                    recommendation="maybe",
                    recommendation_reason="Analysis failed - could not parse response",
                )

            # Calculate profit percentage (convert Decimal to float for DB values)
            current_price = float(auction.get("current_price", 0) or 0)
            profit = float(data.get("profit_potential", 0) or 0)
            profit_pct = (profit / current_price * 100) if current_price > 0 else 0

            # Calculate overall score
            overall_score = self._calculate_vehicle_score(auction, data)

            return VehicleAnalysis(
                is_drivable=data.get("is_drivable", False),
                is_road_legal=data.get("is_road_legal", False),
                condition_score=data.get("condition_score", 5),
                condition_summary=data.get("condition_summary", ""),
                issues_found=data.get("major_issues", []) + data.get("minor_issues", []),
                major_issues=data.get("major_issues", []),
                minor_issues=data.get("minor_issues", []),
                estimated_repair_cost=data.get("estimated_repair_cost", 0),
                estimated_market_value=data.get("estimated_market_value", 0),
                profit_potential=profit,
                profit_potential_pct=profit_pct,
                overall_score=overall_score,
                recommendation=data.get("recommendation", "maybe"),
                recommendation_reason=data.get("recommendation_reason", ""),
                raw_response=response,
            )

        except Exception as e:
            print(f"  Error analyzing vehicle: {e}")
            return VehicleAnalysis(
                recommendation="avoid",
                recommendation_reason=f"Analysis error: {str(e)}",
            )

    def _calculate_vehicle_score(self, auction: Dict, analysis_data: Dict) -> int:
        """Calculate overall score (0-100) for a vehicle."""
        score = 50  # Base score

        # Must be drivable (deal-breaker)
        if not analysis_data.get("is_drivable") or not analysis_data.get("is_road_legal"):
            return 0

        # Profit potential (+/- 20 points)
        current_price = float(auction.get("current_price", 0) or 1)
        profit = float(analysis_data.get("profit_potential", 0) or 0)
        profit_pct = profit / current_price * 100

        if profit_pct > 100:
            score += 20
        elif profit_pct > 50:
            score += 15
        elif profit_pct > 25:
            score += 10
        elif profit_pct < 0:
            score -= 20

        # Condition (+/- 15 points)
        condition = analysis_data.get("condition_score", 5)
        score += (condition - 5) * 3

        # Distance penalty (up to -15 points)
        distance = float(auction.get("distance_miles") or 0)
        if distance > 2000:
            score -= 15
        elif distance > 1500:
            score -= 10
        elif distance > 1000:
            score -= 5

        # Bid competition (-10 points for hot auctions)
        bid_count = auction.get("bid_count", 0) or 0
        if bid_count > 20:
            score -= 10
        elif bid_count > 10:
            score -= 5

        # Popular makes bonus (+5)
        popular_makes = ["toyota", "honda", "ford", "chevrolet", "chevy"]
        make = (auction.get("vehicle_make") or "").lower()
        if make in popular_makes:
            score += 5

        return max(0, min(100, score))

    def analyze_item(self, auction: Dict[str, Any]) -> ItemAnalysis:
        """Analyze a non-vehicle item."""
        model = self.config.quick_model

        prompt = f"""Analyze this government auction item listing for quality and value.

**Title:** {auction.get('title', 'Unknown')}
**Category:** {auction.get('category', 'Unknown')}
**Current Price:** ${auction.get('current_price', 0):,.2f}
**Bid Count:** {auction.get('bid_count', 0)}
**Location:** {auction.get('seller_city', '')}, {auction.get('seller_state', '')}

**Description:**
{auction.get('description', 'No description available')[:2000]}

---

Analyze and respond with ONLY a JSON object:
{{
    "item_quality_score": 1-10,
    "condition_score": 1-10,
    "condition_summary": "brief condition assessment",
    "issues_found": ["list of any issues or concerns"],
    "estimated_value": dollar_amount_number,
    "recommendation": "strong_buy/buy/maybe/pass/avoid",
    "recommendation_reason": "brief explanation"
}}"""

        try:
            response = self._call_ollama(prompt, model)
            data = self._extract_json(response)

            if not data:
                return ItemAnalysis(raw_response=response)

            # Calculate overall score
            quality = data.get("item_quality_score", 5)
            condition = data.get("condition_score", 5)
            overall_score = int((quality + condition) / 2 * 10)

            return ItemAnalysis(
                item_quality_score=quality,
                condition_score=condition,
                condition_summary=data.get("condition_summary", ""),
                issues_found=data.get("issues_found", []),
                estimated_value=data.get("estimated_value", 0),
                overall_score=overall_score,
                recommendation=data.get("recommendation", "maybe"),
                recommendation_reason=data.get("recommendation_reason", ""),
                raw_response=response,
            )

        except Exception as e:
            print(f"Error analyzing item: {e}")
            return ItemAnalysis(recommendation_reason=f"Analysis error: {str(e)}")

    def generate_top_10_vehicles(
        self,
        auctions_with_analysis: List[Dict[str, Any]],
        use_ai: bool = False,
    ) -> Dict[str, Any]:
        """
        Generate a top 10 report from analyzed vehicles.

        By default, just sorts by score. Set use_ai=True for AI-assisted ranking.
        """
        # Filter to only drivable vehicles with scores
        candidates = [
            a for a in auctions_with_analysis
            if a.get("analysis", {}).get("overall_score", 0) > 0
        ]

        if not candidates:
            # If no positive scores, include all analyzed
            candidates = [a for a in auctions_with_analysis if a.get("analysis")]

        if not candidates:
            return {
                "top_picks": [],
                "summary": "No analyzed vehicles found.",
            }

        # Sort by score (highest first), then by profit potential
        candidates.sort(
            key=lambda x: (
                x.get("analysis", {}).get("overall_score", 0),
                x.get("analysis", {}).get("profit_potential", 0),
            ),
            reverse=True
        )

        # Take top 10
        top_candidates = candidates[:10]

        # Build the result without AI
        top_picks = []
        for i, c in enumerate(top_candidates):
            auction = c.get("auction", c)
            analysis = c.get("analysis", {})

            # Generate reason from analysis
            reasons = []
            score = analysis.get("overall_score", 0)
            if score >= 60:
                reasons.append(f"High score ({score}/100)")
            elif score >= 40:
                reasons.append(f"Good score ({score}/100)")

            profit = analysis.get("profit_potential", 0)
            if profit > 5000:
                reasons.append(f"Great profit potential (${profit:,.0f})")
            elif profit > 2000:
                reasons.append(f"Good profit (${profit:,.0f})")

            rec = analysis.get("recommendation", "")
            if rec in ("strong_buy", "buy"):
                reasons.append(f"Recommended: {rec}")

            condition = analysis.get("condition_summary", "")
            if condition:
                reasons.append(condition[:60])

            top_picks.append({
                "rank": i + 1,
                "auction": auction,
                "analysis": analysis,
                "why_selected": " | ".join(reasons) or "Meets criteria",
            })

        # Summary stats
        avg_score = sum(c.get("analysis", {}).get("overall_score", 0) for c in top_candidates) / len(top_candidates)
        total_profit = sum(c.get("analysis", {}).get("profit_potential", 0) for c in top_candidates)

        summary = f"Top {len(top_picks)} vehicles by AI score. Avg score: {avg_score:.0f}/100. Total potential profit: ${total_profit:,.0f}"

        # If use_ai is True, we could enhance with AI, but skip for speed
        if use_ai:
            pass  # Could add AI-enhanced ranking here

        return {
            "top_picks": top_picks,
            "summary": summary,
        }

    def _generate_top_10_with_ai(
        self,
        auctions_with_analysis: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """AI-assisted top 10 generation (slower but more thoughtful)."""
        candidates = [
            a for a in auctions_with_analysis
            if a.get("analysis", {}).get("is_drivable")
            and a.get("analysis", {}).get("overall_score", 0) >= 40
        ]

        if not candidates:
            return {
                "top_picks": [],
                "summary": "No suitable vehicles found that meet the drivability criteria.",
            }

        candidates.sort(key=lambda x: x.get("analysis", {}).get("overall_score", 0), reverse=True)
        top_candidates = candidates[:20]

        summaries = []
        for i, c in enumerate(top_candidates):
            auction = c.get("auction", c)
            analysis = c.get("analysis", {})
            summary = f"""
{i + 1}. {auction.get('title', 'Unknown')}
   Price: ${auction.get('current_price', 0):,.0f} | Score: {analysis.get('overall_score', 0)}/100
   Profit Potential: ${analysis.get('profit_potential', 0):,.0f} ({analysis.get('profit_potential_pct', 0):.0f}%)
   Condition: {analysis.get('condition_score', 0)}/10 - {analysis.get('condition_summary', 'N/A')[:100]}
   Location: {auction.get('seller_city', '')}, {auction.get('seller_state', '')} ({auction.get('distance_miles', 0):.0f} mi)
   Issues: {', '.join(analysis.get('major_issues', [])[:3]) or 'None major'}
"""
            summaries.append(summary)

        prompt = f"""You are helping select the top 10 best vehicle deals from government auctions.

CRITERIA (in order of importance):
1. Must be drivable and road-legal (all candidates below meet this)
2. High profit potential (buy low, sell high after minor fixes)
3. Good condition with minimal repair needs
4. Reasonable distance from Colorado (shorter is better)
5. Popular makes/models that sell quickly (Toyota, Honda, Ford, etc.)

Here are the top {len(top_candidates)} candidates ranked by initial score:

{''.join(summaries)}

---

Select the TOP 10 best deals and explain why each made the list.
Respond with ONLY a JSON object:
{{
    "top_10": [
        {{
            "rank": 1,
            "index": original_number_from_list_above,
            "title": "vehicle title",
            "why_selected": "1-2 sentence explanation of why this is a top pick"
        }},
        ... (10 total)
    ],
    "summary": "2-3 sentence overall summary of the vehicle market today and top recommendations"
}}"""

        try:
            response = self._call_ollama(prompt, self.config.detailed_model)
            data = self._extract_json(response)

            if not data:
                # Fallback: return top 10 by score
                return {
                    "top_picks": [
                        {
                            "rank": i + 1,
                            "auction": c.get("auction", c),
                            "analysis": c.get("analysis", {}),
                            "why_selected": f"Score: {c.get('analysis', {}).get('overall_score', 0)}/100",
                        }
                        for i, c in enumerate(top_candidates[:10])
                    ],
                    "summary": "Top 10 vehicles ranked by automated scoring.",
                }

            # Map back to full auction data
            top_picks = []
            for pick in data.get("top_10", [])[:10]:
                idx = pick.get("index", 1) - 1
                if 0 <= idx < len(top_candidates):
                    candidate = top_candidates[idx]
                    top_picks.append({
                        "rank": pick.get("rank", len(top_picks) + 1),
                        "auction": candidate.get("auction", candidate),
                        "analysis": candidate.get("analysis", {}),
                        "why_selected": pick.get("why_selected", ""),
                    })

            return {
                "top_picks": top_picks,
                "summary": data.get("summary", ""),
            }

        except Exception as e:
            print(f"Error generating top 10: {e}")
            # Fallback
            return {
                "top_picks": [
                    {
                        "rank": i + 1,
                        "auction": c.get("auction", c),
                        "analysis": c.get("analysis", {}),
                        "why_selected": "Fallback selection by score",
                    }
                    for i, c in enumerate(top_candidates[:10])
                ],
                "summary": f"Error generating AI summary: {str(e)}",
            }


def analyze_and_store(
    db: Database,
    analyzer: OllamaAnalyzer,
    auction_ids: List[int] = None,
    category: str = None,
    limit: int = 100,
    detailed: bool = False,
) -> List[int]:
    """
    Analyze auctions and store results in database.

    Args:
        db: Database instance
        analyzer: OllamaAnalyzer instance
        auction_ids: Specific auction IDs to analyze, or None for unanalyzed
        category: Filter by category
        limit: Max auctions to analyze
        detailed: Use detailed (slower) model

    Returns:
        List of auction IDs that were analyzed
    """
    if auction_ids:
        auctions = [db.get_auction(auction_id=aid) for aid in auction_ids]
        auctions = [a for a in auctions if a]
    else:
        auctions = db.get_unanalyzed_auctions(category=category, limit=limit)

    print(f"Analyzing {len(auctions)} auctions...")
    analyzed_ids = []

    for i, auction in enumerate(auctions):
        print(f"[{i + 1}/{len(auctions)}] {auction['title'][:50]}...")

        # Determine if vehicle or item
        is_vehicle = (
            auction.get("category", "").lower() == "vehicles"
            or auction.get("vehicle_year") is not None
            or any(
                word in auction.get("title", "").lower()
                for word in ["car", "truck", "van", "suv", "vehicle", "ford", "chevy", "toyota", "honda"]
            )
        )

        if is_vehicle:
            analysis = analyzer.analyze_vehicle(auction, detailed=detailed)
            # Clamp profit_potential_pct to avoid DB overflow (DECIMAL(5,2) max is 999.99)
            profit_pct = min(999.99, max(-999.99, analysis.profit_potential_pct))
            analysis_data = {
                "model_used": analyzer.config.detailed_model if detailed else analyzer.config.quick_model,
                "is_drivable": analysis.is_drivable,
                "is_road_legal": analysis.is_road_legal,
                "condition_score": analysis.condition_score,
                "condition_summary": analysis.condition_summary,
                "issues_found": json.dumps(analysis.issues_found),
                "estimated_repair_cost": analysis.estimated_repair_cost,
                "estimated_market_value": analysis.estimated_market_value,
                "profit_potential": analysis.profit_potential,
                "profit_potential_pct": profit_pct,
                "overall_score": analysis.overall_score,
                "recommendation": analysis.recommendation,
                "recommendation_reason": analysis.recommendation_reason,
                "raw_response": analysis.raw_response,
            }
        else:
            analysis = analyzer.analyze_item(auction)
            analysis_data = {
                "model_used": analyzer.config.quick_model,
                "item_quality_score": analysis.item_quality_score,
                "item_summary": analysis.condition_summary,
                "condition_score": analysis.condition_score,
                "condition_summary": analysis.condition_summary,
                "issues_found": json.dumps(analysis.issues_found),
                "overall_score": analysis.overall_score,
                "recommendation": analysis.recommendation,
                "recommendation_reason": analysis.recommendation_reason,
                "raw_response": analysis.raw_response,
            }

        db.save_analysis(auction["id"], analysis_data)
        analyzed_ids.append(auction["id"])

        # Show quick result
        rec = analysis_data.get("recommendation", "unknown")
        score = analysis_data.get("overall_score", 0)
        print(f"    -> {rec.upper()} (score: {score}/100)")

    return analyzed_ids

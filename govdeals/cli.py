"""Command-line interface for GovDeals Auction Hunter."""

import os
import sys
import json
import webbrowser
from datetime import datetime, timedelta
from typing import Optional

import click
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.markdown import Markdown
from tabulate import tabulate

from .config import get_config, CONFIG_FILE
from .database import Database, init_database
from .scraper import GovDealsScraper, scrape_and_store
from .analyzer import OllamaAnalyzer, analyze_and_store


console = Console()


def get_db():
    """Get database instance."""
    return Database()


def get_scraper():
    """Get scraper instance."""
    return GovDealsScraper()


def get_analyzer():
    """Get analyzer instance."""
    return OllamaAnalyzer()


@click.group()
@click.version_option(version="0.1.0")
def cli():
    """GovDeals Auction Hunter - Find deals on government surplus auctions."""
    pass


# ============================================================================
# Database commands
# ============================================================================


@cli.command()
def init():
    """Initialize the database schema."""
    console.print("[bold blue]Initializing database...[/bold blue]")
    try:
        init_database()
        console.print("[bold green]Database initialized successfully![/bold green]")
        console.print(f"Config file: {CONFIG_FILE}")
    except Exception as e:
        console.print(f"[bold red]Error: {e}[/bold red]")
        sys.exit(1)


@cli.command("clear-analyses")
@click.option("--all", "clear_all", is_flag=True, help="Clear ALL analyses")
@click.option("--auction-ids", help="Clear specific auction IDs (comma-separated or range)")
@click.confirmation_option(prompt="Are you sure you want to clear AI analyses?")
def clear_analyses(clear_all, auction_ids):
    """Clear AI analyses to re-run them with updated prompts.

    Examples:
        govdeals clear-analyses --all
        govdeals clear-analyses --auction-ids "1,2,3,5-10"
    """
    db = get_db()
    try:
        with db.cursor() as cursor:
            if clear_all:
                cursor.execute("DELETE FROM ai_analysis")
                count = cursor.rowcount
                console.print(f"[green]Cleared {count} analyses.[/green]")
            elif auction_ids:
                ids = parse_ids(auction_ids)
                if ids:
                    placeholders = ",".join(["%s"] * len(ids))
                    cursor.execute(f"DELETE FROM ai_analysis WHERE auction_id IN ({placeholders})", ids)
                    count = cursor.rowcount
                    console.print(f"[green]Cleared {count} analyses.[/green]")
            else:
                console.print("[yellow]Specify --all or --auction-ids[/yellow]")
    finally:
        db.close()


@cli.command()
def migrate():
    """Run database migrations to add new columns."""
    db = get_db()
    console.print("[bold blue]Running database migrations...[/bold blue]")
    try:
        with db.cursor() as cursor:
            # Check and add has_reserve column
            cursor.execute("""
                SELECT COUNT(*) as cnt FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE()
                AND TABLE_NAME = 'auctions'
                AND COLUMN_NAME = 'has_reserve'
            """)
            if cursor.fetchone()["cnt"] == 0:
                cursor.execute("ALTER TABLE auctions ADD COLUMN has_reserve BOOLEAN DEFAULT FALSE")
                console.print("  Added: has_reserve column")

            # Check and add reserve_met column
            cursor.execute("""
                SELECT COUNT(*) as cnt FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE()
                AND TABLE_NAME = 'auctions'
                AND COLUMN_NAME = 'reserve_met'
            """)
            if cursor.fetchone()["cnt"] == 0:
                cursor.execute("ALTER TABLE auctions ADD COLUMN reserve_met BOOLEAN DEFAULT TRUE")
                console.print("  Added: reserve_met column")

            # Check and add ignored column
            cursor.execute("""
                SELECT COUNT(*) as cnt FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE()
                AND TABLE_NAME = 'auctions'
                AND COLUMN_NAME = 'ignored'
            """)
            if cursor.fetchone()["cnt"] == 0:
                cursor.execute("ALTER TABLE auctions ADD COLUMN ignored BOOLEAN DEFAULT FALSE")
                console.print("  Added: ignored column")

            # Check and add ignore_reason column
            cursor.execute("""
                SELECT COUNT(*) as cnt FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE()
                AND TABLE_NAME = 'auctions'
                AND COLUMN_NAME = 'ignore_reason'
            """)
            if cursor.fetchone()["cnt"] == 0:
                cursor.execute("ALTER TABLE auctions ADD COLUMN ignore_reason VARCHAR(255)")
                console.print("  Added: ignore_reason column")

        console.print("[bold green]Migrations complete![/bold green]")
    except Exception as e:
        console.print(f"[bold red]Error: {e}[/bold red]")
    finally:
        db.close()


@cli.command()
@click.option("--dry-run", is_flag=True, help="Show what would be deleted without deleting")
def dedupe(dry_run):
    """Find and remove duplicate auctions (keeping the first one)."""
    db = get_db()
    try:
        with db.cursor() as cursor:
            # Find duplicates by govdeals_id
            cursor.execute("""
                SELECT govdeals_id, GROUP_CONCAT(id ORDER BY id) as ids, COUNT(*) as cnt
                FROM auctions
                GROUP BY govdeals_id
                HAVING cnt > 1
            """)
            duplicates = cursor.fetchall()

            if not duplicates:
                console.print("[green]No duplicates found![/green]")
                return

            console.print(f"[yellow]Found {len(duplicates)} sets of duplicate auctions.[/yellow]\n")

            total_to_delete = 0
            ids_to_delete = []

            for dup in duplicates:
                id_list = [int(x) for x in dup["ids"].split(",")]
                keep_id = id_list[0]
                delete_ids = id_list[1:]
                total_to_delete += len(delete_ids)
                ids_to_delete.extend(delete_ids)

                console.print(f"  {dup['govdeals_id']}: keeping #{keep_id}, {'would delete' if dry_run else 'deleting'} {delete_ids}")

            if dry_run:
                console.print(f"\n[yellow]Dry run: would delete {total_to_delete} duplicate records.[/yellow]")
            else:
                # Delete the duplicates
                if ids_to_delete:
                    placeholders = ",".join(["%s"] * len(ids_to_delete))
                    cursor.execute(f"DELETE FROM auctions WHERE id IN ({placeholders})", ids_to_delete)
                    console.print(f"\n[green]Deleted {total_to_delete} duplicate records.[/green]")

    except Exception as e:
        console.print(f"[bold red]Error: {e}[/bold red]")
        import traceback
        traceback.print_exc()
    finally:
        db.close()


# ============================================================================
# Search commands
# ============================================================================


@cli.command()
@click.argument("keywords", default="")
@click.option("--local", is_flag=True, help="Search local area only")
@click.option("--vehicles", is_flag=True, help="Search vehicles nationwide")
@click.option("--category", "-c", default="", help="Category to search")
@click.option("--max-price", type=float, help="Maximum price filter")
@click.option("--min-price", type=float, help="Minimum price filter")
@click.option("--limit", "-n", default=50, help="Maximum results to fetch")
@click.option("--details/--no-details", default=True, help="Fetch full details for each auction")
@click.option("--radius", type=int, help="Search radius in miles (local only)")
def search(keywords, local, vehicles, category, max_price, min_price, limit, details, radius):
    """Search for auctions.

    Examples:
        govdeals search "computer" --local
        govdeals search "ford f150" --vehicles --max-price 10000
        govdeals search --category electronics --local
    """
    db = get_db()
    scraper = get_scraper()

    try:
        if local:
            console.print(f"[blue]Searching local auctions within {radius or 50} miles...[/blue]")
            if radius:
                scraper.user_config.local_radius = radius
            listings = scraper.search_local(
                keywords=keywords,
                category=category,
                max_results=limit,
            )
        elif vehicles:
            console.print("[blue]Searching vehicles nationwide...[/blue]")
            listings = scraper.search_vehicles_nationwide(
                keywords=keywords,
                min_price=min_price,
                max_price=max_price,
                max_results=limit,
            )
        else:
            console.print("[blue]Searching all auctions...[/blue]")
            listings = scraper.search(
                keywords=keywords,
                category=category,
                max_results=limit,
            )

        if not listings:
            console.print("[yellow]No listings found.[/yellow]")
            return

        console.print(f"\n[green]Found {len(listings)} listings.[/green]\n")

        # Store in database
        auction_ids = []
        for listing in listings:
            if details:
                detail = scraper.get_auction_details(listing.url)
                if detail:
                    data = scraper.details_to_dict(detail)
                else:
                    data = scraper.listing_to_dict(listing)
            else:
                data = scraper.listing_to_dict(listing)

            auction_id = db.upsert_auction(data)
            auction_ids.append(auction_id)

        # Display results
        _display_auctions(db.get_auctions(limit=limit), db)

        console.print(f"\n[dim]Stored {len(auction_ids)} auctions. Use 'govdeals show <id>' for details.[/dim]")

    except Exception as e:
        console.print(f"[bold red]Error: {e}[/bold red]")
        import traceback
        traceback.print_exc()
    finally:
        db.close()


# ============================================================================
# Auction viewing commands
# ============================================================================


@cli.command()
@click.argument("auction_id", type=int)
def show(auction_id):
    """Show details for an auction."""
    db = get_db()
    try:
        auction = db.get_auction(auction_id=auction_id)
        if not auction:
            console.print(f"[red]Auction #{auction_id} not found.[/red]")
            return

        _display_auction_detail(auction, db)
    finally:
        db.close()


@cli.command(name="open")
@click.argument("auction_ids", required=True)
def open_auction(auction_ids):
    """Open auction(s) in web browser. Accepts multiple IDs.

    Examples:
        govdeals open 5
        govdeals open "10,11,12,13,14"
        govdeals open "5-10"
    """
    db = get_db()
    try:
        ids = parse_ids(auction_ids)
        if not ids:
            console.print("[red]No valid auction IDs provided.[/red]")
            return

        opened = 0
        for aid in ids:
            auction = db.get_auction(auction_id=aid)
            if not auction:
                console.print(f"[yellow]Auction #{aid} not found.[/yellow]")
                continue

            url = auction["url"]
            console.print(f"[blue]Opening #{aid}: {auction['title'][:40]}...[/blue]")
            webbrowser.open(url)
            opened += 1

        console.print(f"[green]Opened {opened} auction(s).[/green]")
    finally:
        db.close()


@cli.command()
@click.option("--status", type=click.Choice(["active", "ended", "won", "lost"]), default="active")
@click.option("--category", "-c", help="Filter by category")
@click.option("--min-price", type=float, help="Minimum price")
@click.option("--max-price", type=float, help="Maximum price")
@click.option("--state", "-s", help="Filter by state (e.g., CO, WY)")
@click.option("--local", "local_only", is_flag=True, help="Only show nearby states (CO, WY, NE, KS, NM, UT)")
@click.option("--include-ignored", is_flag=True, help="Include ignored auctions")
@click.option("--limit", "-n", default=50, help="Number of results")
def list(status, category, min_price, max_price, state, local_only, include_ignored, limit):
    """List auctions in database."""
    db = get_db()
    try:
        states = None
        if local_only:
            states = ["CO", "WY", "NE", "KS", "NM", "UT"]

        auctions = db.get_auctions(
            status=status,
            category=category,
            min_price=min_price,
            max_price=max_price,
            state=state,
            states=states,
            include_ignored=include_ignored,
            limit=limit,
        )
        if not auctions:
            console.print("[yellow]No auctions found matching criteria.[/yellow]")
            return

        _display_auctions(auctions, db)
    finally:
        db.close()


# ============================================================================
# Ignore/Delete commands
# ============================================================================


def parse_ids(ids_str: str) -> list:
    """Parse a comma/space separated list of IDs or ranges like '1,2,5-10'."""
    ids = []
    for part in ids_str.replace(",", " ").split():
        part = part.strip()
        if "-" in part and not part.startswith("-"):
            try:
                start, end = part.split("-", 1)
                ids.extend(range(int(start), int(end) + 1))
            except ValueError:
                continue
        else:
            try:
                ids.append(int(part))
            except ValueError:
                continue
    return ids


@cli.command()
@click.argument("auction_ids", required=True)
@click.option("--reason", "-r", help="Reason for ignoring")
def ignore(auction_ids, reason):
    """Ignore auctions (hide from lists). Accepts multiple IDs.

    Examples:
        govdeals ignore 5
        govdeals ignore "1,2,3,5-10"
        govdeals ignore "18 19 20" --reason "not interested"
    """
    db = get_db()
    try:
        ids = parse_ids(auction_ids)
        if not ids:
            console.print("[red]No valid auction IDs provided.[/red]")
            return

        count = db.ignore_auctions(ids, reason)
        console.print(f"[green]Ignored {count} auction(s).[/green]")
    finally:
        db.close()


@cli.command()
@click.argument("auction_ids", required=True)
def unignore(auction_ids):
    """Un-ignore auctions (show them in lists again).

    Examples:
        govdeals unignore 5
        govdeals unignore "1,2,3"
    """
    db = get_db()
    try:
        ids = parse_ids(auction_ids)
        count = 0
        for aid in ids:
            if db.unignore_auction(aid):
                count += 1
        console.print(f"[green]Un-ignored {count} auction(s).[/green]")
    finally:
        db.close()


@cli.command()
@click.argument("auction_ids", required=True)
@click.option("--force", "-f", is_flag=True, help="Skip confirmation")
def delete(auction_ids, force):
    """Permanently delete auctions from database.

    Examples:
        govdeals delete 5
        govdeals delete "1,2,3,5-10" --force
    """
    db = get_db()
    try:
        ids = parse_ids(auction_ids)
        if not ids:
            console.print("[red]No valid auction IDs provided.[/red]")
            return

        if not force:
            console.print(f"[yellow]About to delete {len(ids)} auction(s): {ids[:10]}{'...' if len(ids) > 10 else ''}[/yellow]")
            if not click.confirm("Are you sure?"):
                console.print("[dim]Cancelled.[/dim]")
                return

        count = db.delete_auctions(ids)
        console.print(f"[green]Deleted {count} auction(s).[/green]")
    finally:
        db.close()


@cli.command()
@click.option("--limit", "-n", default=50, help="Number of results")
def ignored(limit):
    """List ignored auctions."""
    db = get_db()
    try:
        auctions = db.get_ignored_auctions(limit=limit)
        if not auctions:
            console.print("[yellow]No ignored auctions.[/yellow]")
            return

        console.print(f"[bold]Ignored Auctions ({len(auctions)}):[/bold]\n")
        _display_auctions(auctions, db)
    finally:
        db.close()


# ============================================================================
# Watch commands
# ============================================================================


@cli.command()
@click.argument("auction_ids", required=False)
@click.option("--all", "watch_all", is_flag=True, help="Watch all unignored, unwatched auctions")
@click.option("--max-bid", type=float, help="Maximum bid amount")
@click.option("--snipe", is_flag=True, help="Enable sniping for this auction")
@click.option("--snipe-seconds", type=int, default=30, help="Seconds before end to snipe")
@click.option("--snipe-amount", type=float, help="Amount to bid when sniping")
@click.option("--notes", help="Notes about this auction")
@click.option("--priority", type=click.Choice(["low", "medium", "high"]), default="medium")
def watch(auction_ids, watch_all, max_bid, snipe, snipe_seconds, snipe_amount, notes, priority):
    """Add auction(s) to your watch list.

    Examples:
        govdeals watch 5
        govdeals watch "10,11,12"
        govdeals watch --all  # Watch all unignored, unwatched auctions
    """
    db = get_db()
    try:
        if watch_all:
            # Get all unignored, active auctions that aren't already watched
            auctions = db.get_auctions(status="active", include_ignored=False, limit=500)
            watched = {w["auction_id"] for w in db.get_watched_auctions()}
            to_watch = [a for a in auctions if a["id"] not in watched]

            if not to_watch:
                console.print("[yellow]No unwatched auctions to add.[/yellow]")
                return

            count = 0
            for auction in to_watch:
                db.watch_auction(
                    auction_id=auction["id"],
                    max_bid=max_bid,
                    snipe_enabled=snipe,
                    snipe_seconds=snipe_seconds,
                    snipe_amount=snipe_amount,
                    notes=notes,
                    priority=priority,
                )
                count += 1
            console.print(f"[green]Added {count} auction(s) to watch list.[/green]")
        elif auction_ids:
            ids = parse_ids(auction_ids)
            if not ids:
                console.print("[red]No valid auction IDs provided.[/red]")
                return

            count = 0
            for aid in ids:
                auction = db.get_auction(auction_id=aid)
                if not auction:
                    console.print(f"[yellow]Auction #{aid} not found.[/yellow]")
                    continue

                db.watch_auction(
                    auction_id=aid,
                    max_bid=max_bid,
                    snipe_enabled=snipe,
                    snipe_seconds=snipe_seconds,
                    snipe_amount=snipe_amount,
                    notes=notes,
                    priority=priority,
                )
                console.print(f"[green]Now watching #{aid}: {auction['title'][:40]}[/green]")
                count += 1

            if snipe and count > 0:
                console.print(f"[yellow]Snipe enabled: ${snipe_amount or max_bid} at {snipe_seconds}s before end[/yellow]")
        else:
            console.print("[yellow]Specify auction IDs or use --all[/yellow]")
    finally:
        db.close()


@cli.command()
@click.argument("auction_id", type=int)
def unwatch(auction_id):
    """Remove an auction from your watch list."""
    db = get_db()
    try:
        if db.unwatch_auction(auction_id):
            console.print(f"[green]Removed auction #{auction_id} from watch list.[/green]")
        else:
            console.print(f"[yellow]Auction #{auction_id} was not in watch list.[/yellow]")
    finally:
        db.close()


@cli.command()
def watched():
    """List watched auctions."""
    db = get_db()
    try:
        auctions = db.get_watched_auctions()
        if not auctions:
            console.print("[yellow]No watched auctions.[/yellow]")
            return

        table = Table(title="Watched Auctions")
        table.add_column("ID", style="cyan")
        table.add_column("Title", style="white")
        table.add_column("Price", style="green")
        table.add_column("Bids", style="yellow")
        table.add_column("Ends", style="magenta")
        table.add_column("Snipe", style="red")
        table.add_column("Priority", style="blue")

        for a in auctions:
            ends = a.get("auction_end")
            if ends:
                time_left = _format_time_remaining(ends)
            else:
                time_left = "Unknown"

            snipe_status = ""
            if a.get("snipe_enabled"):
                snipe_status = f"${a.get('snipe_amount', 0):,.0f}@{a.get('snipe_seconds_before', 30)}s"

            table.add_row(
                str(a["auction_id"]),
                a["title"][:40],
                f"${a.get('current_price', 0):,.0f}",
                str(a.get("bid_count", 0)),
                time_left,
                snipe_status,
                a.get("priority", "medium"),
            )

        console.print(table)
    finally:
        db.close()


# ============================================================================
# Analysis commands
# ============================================================================


@cli.command()
@click.argument("auction_id", type=int, required=False)
@click.option("--watched", "analyze_watched", is_flag=True, help="Analyze all watched auctions")
@click.option("--unanalyzed", is_flag=True, help="Analyze all unanalyzed auctions")
@click.option("--vehicles", is_flag=True, help="Analyze vehicle auctions only")
@click.option("--detailed", is_flag=True, help="Use detailed (slower) model")
@click.option("--limit", "-n", default=50, help="Max auctions to analyze")
def analyze(auction_id, analyze_watched, unanalyzed, vehicles, detailed, limit):
    """Run AI analysis on auctions.

    Examples:
        govdeals analyze 123              # Analyze specific auction
        govdeals analyze --watched        # Analyze all watched
        govdeals analyze --unanalyzed     # Analyze unanalyzed auctions
        govdeals analyze --vehicles       # Analyze vehicle auctions
    """
    db = get_db()
    analyzer = get_analyzer()

    try:
        if auction_id:
            auction_ids = [auction_id]
        elif analyze_watched:
            watched_list = db.get_watched_auctions()
            auction_ids = [w["auction_id"] for w in watched_list]
            console.print(f"[blue]Analyzing {len(auction_ids)} watched auctions...[/blue]")
        elif unanalyzed or vehicles:
            category = "vehicles" if vehicles else None
            auctions = db.get_unanalyzed_auctions(category=category, limit=limit)
            auction_ids = [a["id"] for a in auctions]
            console.print(f"[blue]Analyzing {len(auction_ids)} unanalyzed auctions...[/blue]")
        else:
            console.print("[yellow]Specify an auction ID or use --watched/--unanalyzed/--vehicles[/yellow]")
            return

        if not auction_ids:
            console.print("[yellow]No auctions to analyze.[/yellow]")
            return

        analyzed = analyze_and_store(db, analyzer, auction_ids=auction_ids, detailed=detailed)
        console.print(f"\n[green]Analyzed {len(analyzed)} auctions.[/green]")

        # Show results for single auction
        if auction_id:
            auction = db.get_auction(auction_id=auction_id)
            if auction:
                _display_auction_detail(auction, db)

    except Exception as e:
        console.print(f"[bold red]Error: {e}[/bold red]")
        import traceback
        traceback.print_exc()
    finally:
        db.close()


# ============================================================================
# Report commands
# ============================================================================


@cli.command()
@click.option("--vehicles", is_flag=True, help="Generate vehicle report")
@click.option("--local", "local_report", is_flag=True, help="Generate local items report")
@click.option("--top", type=int, default=10, help="Number of top picks")
@click.option("--html", "output_html", is_flag=True, help="Generate HTML output")
@click.option("--output", "-o", type=click.Path(), help="Output file path")
def report(vehicles, local_report, top, output_html, output):
    """Generate top picks report.

    Examples:
        govdeals report --vehicles --top 10
        govdeals report --vehicles --html -o report.html
    """
    db = get_db()
    analyzer = get_analyzer()

    try:
        # Get auctions with analysis
        if vehicles:
            auctions = db.get_active_vehicle_auctions()
            report_type = "vehicles"
        else:
            auctions = db.get_auctions(status="active", limit=500)
            report_type = "all"

        console.print(f"[blue]Found {len(auctions)} auctions for report.[/blue]")

        # Combine auction data with analysis
        auctions_with_analysis = []
        for auction in auctions:
            analysis = db.get_analysis(auction["id"])
            if analysis:
                auctions_with_analysis.append({
                    "auction": auction,
                    "analysis": analysis,
                })

        if not auctions_with_analysis:
            console.print("[yellow]No analyzed auctions found. Run 'govdeals analyze' first.[/yellow]")
            return

        console.print(f"[blue]Generating top {top} report from {len(auctions_with_analysis)} analyzed auctions...[/blue]")

        # Generate top picks
        result = analyzer.generate_top_10_vehicles(auctions_with_analysis)

        # Display results
        console.print(f"\n[bold]Top {len(result['top_picks'])} Picks[/bold]\n")
        console.print(f"[italic]{result['summary']}[/italic]\n")

        for pick in result["top_picks"]:
            auction = pick["auction"]
            analysis = pick["analysis"]

            panel_content = f"""
**{auction['title']}**

Price: ${auction.get('current_price', 0):,.0f} | Bids: {auction.get('bid_count', 0)}
Location: {auction.get('seller_city', 'Unknown')}, {auction.get('seller_state', 'Unknown')}
Score: {analysis.get('overall_score', 0)}/100 | Recommendation: {analysis.get('recommendation', 'N/A').upper()}

Profit Potential: ${analysis.get('profit_potential', 0):,.0f} ({analysis.get('profit_potential_pct', 0):.0f}%)
Condition: {analysis.get('condition_score', 0)}/10

**Why Selected:** {pick.get('why_selected', 'Top score')}

[View Auction]({auction['url']})
"""
            console.print(Panel(
                Markdown(panel_content),
                title=f"#{pick['rank']}",
                border_style="green" if pick["rank"] <= 3 else "blue",
            ))

        # Generate HTML if requested
        if output_html:
            html_content = _generate_html_report(result, report_type)
            output_path = output or f"govdeals_top{top}_{datetime.now().strftime('%Y%m%d')}.html"
            with open(output_path, "w") as f:
                f.write(html_content)
            console.print(f"\n[green]HTML report saved to: {output_path}[/green]")

            # Save to database
            db.save_report({
                "report_type": report_type,
                "title": f"Top {top} {report_type.title()} - {datetime.now().strftime('%Y-%m-%d')}",
                "summary": result["summary"],
                "top_picks": json.dumps([p["auction"]["id"] for p in result["top_picks"]]),
                "html_output": html_content,
            })

    except Exception as e:
        console.print(f"[bold red]Error: {e}[/bold red]")
        import traceback
        traceback.print_exc()
    finally:
        db.close()


# ============================================================================
# Morning run - full pipeline
# ============================================================================


@cli.command("morning-run")
@click.option("--saved-searches/--no-saved-searches", default=True, help="Run all saved searches")
@click.option("--vehicles/--no-vehicles", default=False, help="Also scrape generic vehicles nationwide")
@click.option("--local/--no-local", default=False, help="Also scrape generic local auctions")
@click.option("--update/--no-update", "do_update", default=True, help="Update watched auction prices")
@click.option("--analyze/--no-analyze", "do_analyze", default=True, help="Run AI analysis")
@click.option("--report/--no-report", "do_report", default=True, help="Generate report")
@click.option("--html", "output_html", is_flag=True, default=True, help="Generate HTML report")
def morning_run(saved_searches, vehicles, local, do_update, do_analyze, do_report, output_html):
    """Run the full scrape -> analyze -> report pipeline.

    This is the main daily workflow command. By default it runs all your
    saved searches, then analyzes new auctions, and generates a report.

    Examples:
        govdeals morning-run                    # Run saved searches + analyze + report
        govdeals morning-run --vehicles         # Also add generic vehicle search
        govdeals morning-run --no-analyze       # Skip AI analysis
    """
    db = get_db()
    scraper = get_scraper()
    analyzer = get_analyzer()

    start_time = datetime.now()
    console.print(f"[bold blue]Starting morning run at {start_time.strftime('%H:%M:%S')}[/bold blue]\n")

    try:
        total_new = 0

        # Step 1: Run saved searches
        if saved_searches:
            searches_list = db.get_saved_searches(active_only=True)
            if searches_list:
                console.print(f"[bold]Step 1: Running {len(searches_list)} saved searches...[/bold]")
                for search in searches_list:
                    console.print(f"  Searching: {search['name']} ({search.get('keywords', 'all')})")

                    keywords = search.get("keywords", "") or ""
                    min_price = search.get("min_price")
                    max_price = search.get("max_price")
                    min_year = search.get("min_year")

                    if search["search_type"] == "local":
                        listings = scraper.search_local(
                            keywords=keywords,
                            category=search.get("category", ""),
                            max_results=50,
                        )
                    else:
                        listings = scraper.search_vehicles_nationwide(
                            keywords=keywords,
                            min_price=min_price,
                            max_price=max_price,
                            min_year=min_year or 2005,
                            max_results=50,
                        )

                    # Filter by price
                    if min_price is not None:
                        listings = [l for l in listings if l.current_price >= min_price]
                    if max_price is not None:
                        listings = [l for l in listings if l.current_price <= max_price]

                    new_count = 0
                    for listing in listings:
                        data = scraper.listing_to_dict(listing)
                        existing = db.get_auction(govdeals_id=data["govdeals_id"])
                        if not existing:
                            new_count += 1
                        db.upsert_auction(data)

                    console.print(f"    Found {len(listings)} ({new_count} new)")
                    total_new += new_count

                    # Update last_run_at
                    with db.cursor() as cursor:
                        cursor.execute(
                            "UPDATE saved_searches SET last_run_at = NOW() WHERE id = %s",
                            (search["id"],)
                        )

                console.print(f"[green]Saved searches complete: {total_new} new auctions[/green]\n")
            else:
                console.print("[yellow]No saved searches configured. Use 'govdeals searches create' to add some.[/yellow]\n")

        # Step 1b: Generic vehicle search (optional)
        if vehicles:
            console.print("[bold]Step 1b: Scraping vehicles nationwide...[/bold]")
            vehicle_ids = scrape_and_store(
                db, scraper,
                search_type="vehicles",
                max_results=200,
            )
            console.print(f"[green]Found {len(vehicle_ids)} vehicle auctions.[/green]\n")

        # Step 1c: Generic local search (optional)
        if local:
            console.print("[bold]Step 1c: Scraping local auctions...[/bold]")
            local_ids = scrape_and_store(
                db, scraper,
                search_type="local",
                max_results=100,
            )
            console.print(f"[green]Found {len(local_ids)} local auctions.[/green]\n")

        # Step 1d: Update watched auctions (refresh prices/status)
        if do_update:
            watched = db.get_watched_auctions()
            if watched:
                console.print(f"[bold]Step 1d: Updating {len(watched)} watched auctions...[/bold]")
                for w in watched:
                    auction = db.get_auction(auction_id=w["auction_id"])
                    if auction and auction.get("govdeals_id"):
                        # Re-search to get updated data
                        try:
                            listings, _ = scraper.search(keywords=auction["title"][:30], page_size=5)
                            for listing in listings:
                                if listing.govdeals_id == auction["govdeals_id"]:
                                    data = scraper.listing_to_dict(listing)
                                    db.upsert_auction(data)
                                    break
                        except Exception as e:
                            pass  # Skip silently on errors
                console.print(f"[green]Updated watched auctions.[/green]\n")

        # Step 2: Analyze
        if do_analyze:
            console.print("[bold]Step 2: Running AI analysis...[/bold]")
            unanalyzed = db.get_unanalyzed_auctions(limit=300)
            if unanalyzed:
                analyzed = analyze_and_store(
                    db, analyzer,
                    auction_ids=[a["id"] for a in unanalyzed],
                    detailed=False,
                )
                console.print(f"[green]Analyzed {len(analyzed)} auctions.[/green]\n")
            else:
                console.print("[yellow]No unanalyzed auctions found.[/yellow]\n")

        # Step 3: Report
        if do_report:
            console.print("[bold]Step 3: Generating reports...[/bold]")

            # Get all analyzed auctions
            auctions = db.get_active_vehicle_auctions()
            auctions_with_analysis = []
            for auction in auctions:
                analysis = db.get_analysis(auction["id"])
                if analysis:
                    auctions_with_analysis.append({
                        "auction": auction,
                        "analysis": analysis,
                    })

            if auctions_with_analysis:
                result = analyzer.generate_top_10_vehicles(auctions_with_analysis)

                # Display top 3 in console
                console.print(f"\n[bold]Top 3 Vehicle Deals:[/bold]")
                for pick in result["top_picks"][:3]:
                    auction = pick["auction"]
                    console.print(f"  {pick['rank']}. {auction['title'][:60]}")
                    console.print(f"     ${auction.get('current_price', 0):,.0f} - {pick.get('why_selected', '')[:80]}")

                # Generate HTML
                if output_html:
                    from pathlib import Path
                    reports_dir = Path.home() / ".govdeals" / "reports"
                    reports_dir.mkdir(parents=True, exist_ok=True)
                    html_content = _generate_html_report(result, "vehicles")
                    output_path = reports_dir / f"govdeals_morning_{datetime.now().strftime('%Y%m%d_%H%M')}.html"
                    with open(output_path, "w") as f:
                        f.write(html_content)
                    console.print(f"\n[green]Report saved: {output_path}[/green]")
                    console.print(f"[dim]Open with: xdg-open {output_path}[/dim]")

        # Done
        elapsed = datetime.now() - start_time
        console.print(f"\n[bold green]Morning run complete! Elapsed time: {elapsed}[/bold green]")

    except Exception as e:
        console.print(f"[bold red]Error during morning run: {e}[/bold red]")
        import traceback
        traceback.print_exc()
    finally:
        db.close()


# ============================================================================
# Update command
# ============================================================================


@cli.command()
@click.option("--watched", "update_watched", is_flag=True, help="Update watched auctions only")
@click.option("--all", "update_all", is_flag=True, help="Update all active auctions")
def update(update_watched, update_all):
    """Update auction data from website.

    Examples:
        govdeals update --watched
        govdeals update --all
    """
    db = get_db()
    scraper = get_scraper()

    try:
        if update_watched:
            watched = db.get_watched_auctions()
            auction_ids = [w["auction_id"] for w in watched]
            console.print(f"[blue]Updating {len(auction_ids)} watched auctions...[/blue]")
        elif update_all:
            auctions = db.get_auctions(status="active", limit=500)
            auction_ids = [a["id"] for a in auctions]
            console.print(f"[blue]Updating {len(auction_ids)} active auctions...[/blue]")
        else:
            console.print("[yellow]Specify --watched or --all[/yellow]")
            return

        updated = 0
        for i, aid in enumerate(auction_ids):
            auction = db.get_auction(auction_id=aid)
            if not auction:
                continue

            console.print(f"  [{i + 1}/{len(auction_ids)}] {auction['title'][:40]}...")

            details = scraper.get_auction_details(auction["url"])
            if details:
                db.upsert_auction(scraper.details_to_dict(details))
                updated += 1

        console.print(f"\n[green]Updated {updated} auctions.[/green]")

    except Exception as e:
        console.print(f"[bold red]Error: {e}[/bold red]")
    finally:
        db.close()


# ============================================================================
# Saved searches
# ============================================================================


@cli.group()
def searches():
    """Manage saved searches."""
    pass


@searches.command("list")
def list_searches():
    """List saved searches."""
    db = get_db()
    try:
        saved = db.get_saved_searches()
        if not saved:
            console.print("[yellow]No saved searches.[/yellow]")
            return

        table = Table(title="Saved Searches")
        table.add_column("ID", style="cyan")
        table.add_column("Name", style="white")
        table.add_column("Type", style="blue")
        table.add_column("Keywords", style="green")
        table.add_column("Price Range", style="yellow")
        table.add_column("Active", style="magenta")

        for s in saved:
            price_range = ""
            min_p = s.get("min_price") or 0
            max_p = s.get("max_price") or 999999
            if min_p or s.get("max_price"):
                price_range = f"${min_p:,.0f} - ${max_p:,.0f}"

            table.add_row(
                str(s["id"]),
                s["name"],
                s["search_type"],
                s.get("keywords", ""),
                price_range,
                "Yes" if s["is_active"] else "No",
            )

        console.print(table)
    finally:
        db.close()


@searches.command("create")
@click.argument("name")
@click.option("--type", "search_type", type=click.Choice(["local", "nationwide"]), required=True)
@click.option("--keywords", "-k", help="Search keywords")
@click.option("--category", "-c", help="Category filter")
@click.option("--min-price", type=float, help="Minimum price")
@click.option("--max-price", type=float, help="Maximum price")
@click.option("--min-year", type=int, help="Minimum year (vehicles)")
def create_search(name, search_type, keywords, category, min_price, max_price, min_year):
    """Create a saved search."""
    db = get_db()
    try:
        search_data = {
            "name": name,
            "search_type": search_type,
            "keywords": keywords,
            "category": category,
            "min_price": min_price,
            "max_price": max_price,
            "min_year": min_year,
        }
        search_id = db.create_saved_search(search_data)
        console.print(f"[green]Created saved search '{name}' (ID: {search_id})[/green]")
    finally:
        db.close()


@searches.command("delete")
@click.argument("search_id", type=int)
def delete_search(search_id):
    """Delete a saved search."""
    db = get_db()
    try:
        if db.delete_saved_search(search_id):
            console.print(f"[green]Deleted saved search #{search_id}[/green]")
        else:
            console.print(f"[yellow]Saved search #{search_id} not found.[/yellow]")
    finally:
        db.close()


@searches.command("run")
@click.argument("search_id", type=int, required=False)
@click.option("--all", "run_all", is_flag=True, help="Run all active saved searches")
@click.option("--limit", "-n", default=50, help="Max results per search")
def run_search(search_id, run_all, limit):
    """Run a saved search to fetch new auctions.

    Examples:
        govdeals searches run 1
        govdeals searches run --all
        govdeals searches run 3 --limit 100
    """
    db = get_db()
    scraper = get_scraper()

    try:
        if run_all:
            saved_searches = db.get_saved_searches(active_only=True)
            if not saved_searches:
                console.print("[yellow]No active saved searches.[/yellow]")
                return
        elif search_id:
            saved_searches = db.get_saved_searches(active_only=False)
            saved_searches = [s for s in saved_searches if s["id"] == search_id]
            if not saved_searches:
                console.print(f"[red]Saved search #{search_id} not found.[/red]")
                return
        else:
            console.print("[yellow]Specify a search ID or use --all[/yellow]")
            return

        total_found = 0

        for search in saved_searches:
            console.print(f"\n[bold blue]Running search: {search['name']}[/bold blue]")
            console.print(f"  Keywords: {search.get('keywords', '') or '(any)'}")
            console.print(f"  Type: {search['search_type']}")

            keywords = search.get("keywords", "") or ""
            min_price = search.get("min_price")
            max_price = search.get("max_price")
            min_year = search.get("min_year")

            if search["search_type"] == "local":
                listings = scraper.search_local(
                    keywords=keywords,
                    category=search.get("category", ""),
                    max_results=limit,
                )
            else:  # nationwide (vehicles)
                listings = scraper.search_vehicles_nationwide(
                    keywords=keywords,
                    min_price=min_price,
                    max_price=max_price,
                    min_year=min_year or 2005,
                    max_results=limit,
                )

            # Filter by price if specified
            if min_price is not None:
                listings = [l for l in listings if l.current_price >= min_price]
            if max_price is not None:
                listings = [l for l in listings if l.current_price <= max_price]

            console.print(f"  Found {len(listings)} listings")

            # Store in database
            new_count = 0
            for listing in listings:
                data = scraper.listing_to_dict(listing)
                # Check if it already exists
                existing = db.get_auction(govdeals_id=data["govdeals_id"])
                if not existing:
                    new_count += 1
                db.upsert_auction(data)

            console.print(f"  [green]Stored {len(listings)} auctions ({new_count} new)[/green]")
            total_found += len(listings)

            # Update last_run_at
            with db.cursor() as cursor:
                cursor.execute(
                    "UPDATE saved_searches SET last_run_at = NOW() WHERE id = %s",
                    (search["id"],)
                )

        console.print(f"\n[bold green]Total: {total_found} auctions from {len(saved_searches)} search(es)[/bold green]")

    except Exception as e:
        console.print(f"[bold red]Error: {e}[/bold red]")
        import traceback
        traceback.print_exc()
    finally:
        db.close()


# ============================================================================
# Helper functions
# ============================================================================


def _display_auctions(auctions, db=None):
    """Display a list of auctions in a table."""
    table = Table()
    table.add_column("ID", style="cyan", width=5)
    table.add_column("Title", style="white", width=38)
    table.add_column("Price", style="green", width=9)
    table.add_column("Bids", style="yellow", width=4)
    table.add_column("Ends", style="magenta", width=10)
    table.add_column("Miles", style="blue", width=6)
    table.add_column("Cat", style="dim", width=4)
    table.add_column("Score", style="cyan", width=5)
    table.add_column("Rsv", style="red", width=3)

    for a in auctions:
        ends = a.get("auction_end")
        time_left = _format_time_remaining(ends) if ends else "?"

        # Distance in miles
        dist = a.get("distance_miles")
        miles_str = f"{dist:.0f}" if dist else "?"

        # Category abbreviation
        cat = a.get("category", "")[:4] or "?"

        # Get score if we have db access
        score_str = "-"
        if db:
            analysis = db.get_analysis(a["id"])
            if analysis:
                score = analysis.get("overall_score", 0)
                score_str = f"{score}"

        # Reserve status
        rsv_str = ""
        if a.get("has_reserve"):
            rsv_str = "✓" if a.get("reserve_met") else "✗"

        # Price with reserve indicator
        price = a.get("current_price", 0) or 0
        price_str = f"${price:,.0f}"

        # Bid count
        bids = a.get("bid_count") or 0

        table.add_row(
            str(a["id"]),
            a["title"][:36],
            price_str,
            str(bids),
            time_left,
            miles_str,
            cat,
            score_str,
            rsv_str,
        )

    console.print(table)


def _display_auction_detail(auction, db):
    """Display detailed auction information."""
    console.print(f"\n[bold]Auction #{auction['id']}: {auction['title']}[/bold]")
    console.print("=" * 70)

    # Basic info
    console.print(f"\nCurrent Price: [green]${auction.get('current_price', 0):,.2f}[/green] ({auction.get('bid_count', 0)} bids)")
    console.print(f"Location: {auction.get('seller_city', 'Unknown')}, {auction.get('seller_state', 'Unknown')}")

    ends = auction.get("auction_end")
    if ends:
        console.print(f"Ends: {ends} ({_format_time_remaining(ends)})")

    console.print(f"URL: {auction.get('url', 'N/A')}")

    # Vehicle info
    if auction.get("vehicle_year"):
        console.print(f"\n[bold]Vehicle Info:[/bold]")
        console.print(f"  Year: {auction.get('vehicle_year')}")
        console.print(f"  Make: {auction.get('vehicle_make', 'Unknown')}")
        console.print(f"  Model: {auction.get('vehicle_model', 'Unknown')}")
        if auction.get("vehicle_mileage"):
            console.print(f"  Mileage: {auction.get('vehicle_mileage'):,}")
        if auction.get("vehicle_vin"):
            console.print(f"  VIN: {auction.get('vehicle_vin')}")

    # Description
    desc = auction.get("description", "")
    if desc:
        console.print(f"\n[bold]Description:[/bold]")
        console.print(desc[:500] + ("..." if len(desc) > 500 else ""))

    # AI Analysis
    analysis = db.get_analysis(auction["id"])
    if analysis:
        console.print(f"\n[bold]AI Analysis:[/bold]")

        if analysis.get("is_drivable") is not None:
            drivable = "[green]Yes[/green]" if analysis["is_drivable"] else "[red]No[/red]"
            road_legal = "[green]Yes[/green]" if analysis.get("is_road_legal") else "[red]No[/red]"
            console.print(f"  Drivable: {drivable} | Road Legal: {road_legal}")

        console.print(f"  Condition: {analysis.get('condition_score', 'N/A')}/10")
        console.print(f"  Overall Score: {analysis.get('overall_score', 'N/A')}/100")
        console.print(f"  Recommendation: [bold]{analysis.get('recommendation', 'N/A').upper()}[/bold]")

        if analysis.get("profit_potential"):
            console.print(f"  Profit Potential: ${analysis['profit_potential']:,.0f} ({analysis.get('profit_potential_pct', 0):.0f}%)")

        if analysis.get("condition_summary"):
            console.print(f"\n  Summary: {analysis['condition_summary']}")

        if analysis.get("recommendation_reason"):
            console.print(f"  Reason: {analysis['recommendation_reason']}")

    console.print("")


def _format_time_remaining(end_time) -> str:
    """Format time remaining until auction end."""
    if isinstance(end_time, str):
        end_time = datetime.fromisoformat(end_time.replace("Z", "+00:00"))

    now = datetime.now()
    if hasattr(end_time, "tzinfo") and end_time.tzinfo:
        now = datetime.now(end_time.tzinfo)

    delta = end_time - now

    if delta.total_seconds() < 0:
        return "Ended"

    days = delta.days
    hours = delta.seconds // 3600
    minutes = (delta.seconds % 3600) // 60

    if days > 0:
        return f"{days}d {hours}h"
    elif hours > 0:
        return f"{hours}h {minutes}m"
    else:
        return f"{minutes}m"


def _generate_html_report(result, report_type):
    """Generate HTML report content."""
    picks_html = ""
    for pick in result["top_picks"]:
        auction = pick["auction"]
        analysis = pick["analysis"]

        picks_html += f"""
        <div class="pick rank-{pick['rank']}">
            <div class="rank">#{pick['rank']}</div>
            <div class="content">
                <h3><a href="{auction['url']}" target="_blank">{auction['title']}</a></h3>
                <div class="details">
                    <span class="price">${auction.get('current_price', 0):,.0f}</span>
                    <span class="bids">{auction.get('bid_count', 0)} bids</span>
                    <span class="location">{auction.get('seller_city', '')}, {auction.get('seller_state', '')}</span>
                    <span class="score">Score: {analysis.get('overall_score', 0)}/100</span>
                </div>
                <div class="analysis">
                    <p><strong>Profit Potential:</strong> ${analysis.get('profit_potential', 0):,.0f} ({analysis.get('profit_potential_pct', 0):.0f}%)</p>
                    <p><strong>Condition:</strong> {analysis.get('condition_score', 0)}/10 - {analysis.get('condition_summary', 'N/A')}</p>
                    <p><strong>Recommendation:</strong> <span class="rec-{analysis.get('recommendation', 'maybe')}">{analysis.get('recommendation', 'N/A').upper()}</span></p>
                </div>
                <div class="why">
                    <strong>Why Selected:</strong> {pick.get('why_selected', 'Top score')}
                </div>
            </div>
        </div>
        """

    html = f"""<!DOCTYPE html>
<html>
<head>
    <title>GovDeals Top {len(result['top_picks'])} {report_type.title()} - {datetime.now().strftime('%Y-%m-%d')}</title>
    <style>
        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Oxygen, Ubuntu, sans-serif;
            max-width: 900px;
            margin: 0 auto;
            padding: 20px;
            background: #f5f5f5;
        }}
        h1 {{
            color: #2c3e50;
            border-bottom: 3px solid #3498db;
            padding-bottom: 10px;
        }}
        .summary {{
            background: #fff;
            padding: 15px;
            border-radius: 8px;
            margin-bottom: 20px;
            border-left: 4px solid #3498db;
        }}
        .pick {{
            background: #fff;
            border-radius: 8px;
            padding: 20px;
            margin-bottom: 15px;
            display: flex;
            box-shadow: 0 2px 4px rgba(0,0,0,0.1);
        }}
        .pick.rank-1 {{ border-left: 5px solid #f1c40f; }}
        .pick.rank-2 {{ border-left: 5px solid #95a5a6; }}
        .pick.rank-3 {{ border-left: 5px solid #cd6133; }}
        .rank {{
            font-size: 24px;
            font-weight: bold;
            color: #3498db;
            min-width: 50px;
        }}
        .content {{ flex: 1; }}
        h3 {{ margin: 0 0 10px 0; }}
        h3 a {{ color: #2c3e50; text-decoration: none; }}
        h3 a:hover {{ color: #3498db; }}
        .details {{
            display: flex;
            gap: 20px;
            margin-bottom: 10px;
            flex-wrap: wrap;
        }}
        .details span {{
            background: #ecf0f1;
            padding: 4px 10px;
            border-radius: 4px;
            font-size: 14px;
        }}
        .price {{ background: #27ae60 !important; color: white; }}
        .score {{ background: #3498db !important; color: white; }}
        .analysis {{ margin: 10px 0; font-size: 14px; }}
        .analysis p {{ margin: 5px 0; }}
        .why {{
            background: #f8f9fa;
            padding: 10px;
            border-radius: 4px;
            font-size: 14px;
        }}
        .rec-strong_buy {{ color: #27ae60; font-weight: bold; }}
        .rec-buy {{ color: #2ecc71; }}
        .rec-maybe {{ color: #f39c12; }}
        .rec-pass {{ color: #e74c3c; }}
        .rec-avoid {{ color: #c0392b; font-weight: bold; }}
        .footer {{
            text-align: center;
            color: #7f8c8d;
            margin-top: 30px;
            font-size: 12px;
        }}
    </style>
</head>
<body>
    <h1>Top {len(result['top_picks'])} {report_type.title()} Deals</h1>
    <p style="color: #7f8c8d;">Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}</p>

    <div class="summary">
        <strong>Summary:</strong> {result['summary']}
    </div>

    {picks_html}

    <div class="footer">
        Generated by GovDeals Auction Hunter
    </div>
</body>
</html>"""

    return html


# ============================================================================
# Web UI command
# ============================================================================


@cli.command()
@click.option("--host", default="0.0.0.0", help="Host to bind to")
@click.option("--port", "-p", default=5000, help="Port to listen on")
@click.option("--debug", is_flag=True, help="Enable debug mode")
def web(host, port, debug):
    """Start the web UI server.

    Example:
        govdeals web
        govdeals web --port 8080
        govdeals web --debug
    """
    try:
        from .web import run_server
        console.print(f"[bold blue]Starting web UI at http://{host}:{port}[/bold blue]")
        console.print("[dim]Press Ctrl+C to stop[/dim]")
        run_server(host=host, port=port, debug=debug)
    except ImportError as e:
        console.print(f"[red]Error: Flask not installed. Run: pip install flask flask-cors[/red]")
        console.print(f"[dim]{e}[/dim]")


def main():
    """Main entry point."""
    cli()


if __name__ == "__main__":
    main()

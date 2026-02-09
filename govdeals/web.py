"""Simple web UI for GovDeals Auction Hunter."""

import json
from flask import Flask, render_template_string, jsonify, request
from flask_cors import CORS

from .database import Database
from .analyzer import OllamaAnalyzer, analyze_and_store

app = Flask(__name__)
CORS(app)

# Store analyzer instance
_analyzer = None


def get_db():
    return Database()


def get_analyzer():
    global _analyzer
    if _analyzer is None:
        _analyzer = OllamaAnalyzer()
    return _analyzer


# HTML Template with embedded CSS and JS
HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>GovDeals Auction Hunter</title>
    <style>
        * { box-sizing: border-box; margin: 0; padding: 0; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: #1a1a2e;
            color: #eee;
            padding: 20px;
        }
        h1 {
            color: #00d4ff;
            margin-bottom: 20px;
            display: flex;
            align-items: center;
            gap: 15px;
        }
        .stats {
            background: #16213e;
            padding: 10px 20px;
            border-radius: 8px;
            font-size: 14px;
            color: #888;
        }
        .stats span { color: #00d4ff; font-weight: bold; }
        .filters {
            display: flex;
            gap: 15px;
            margin-bottom: 20px;
            flex-wrap: wrap;
            align-items: center;
        }
        .filters label {
            display: flex;
            align-items: center;
            gap: 8px;
            font-size: 14px;
        }
        .filters select, .filters input {
            padding: 8px 12px;
            border-radius: 6px;
            border: 1px solid #333;
            background: #16213e;
            color: #eee;
            font-size: 14px;
        }
        .filters button {
            padding: 8px 16px;
            border-radius: 6px;
            border: none;
            background: #00d4ff;
            color: #000;
            font-weight: bold;
            cursor: pointer;
        }
        .filters button:hover { background: #00b8e6; }
        table {
            width: 100%;
            border-collapse: collapse;
            background: #16213e;
            border-radius: 8px;
            overflow: hidden;
        }
        th, td {
            padding: 12px 10px;
            text-align: left;
            border-bottom: 1px solid #333;
        }
        th {
            background: #0f3460;
            color: #00d4ff;
            font-weight: 600;
            position: sticky;
            top: 0;
        }
        tr:hover { background: #1f4068; }
        tr.ignored { opacity: 0.5; background: #2a1a1a; }
        tr.watched { background: #1a2a1a; }
        .title-cell {
            max-width: 350px;
        }
        .title-link {
            color: #eee;
            text-decoration: none;
            display: block;
        }
        .title-link:hover { color: #00d4ff; }
        .price { color: #4ade80; font-weight: bold; }
        .score {
            display: inline-block;
            padding: 4px 8px;
            border-radius: 4px;
            font-weight: bold;
            font-size: 12px;
        }
        .score-high { background: #166534; color: #4ade80; }
        .score-med { background: #854d0e; color: #fbbf24; }
        .score-low { background: #7f1d1d; color: #f87171; }
        .score-none { background: #333; color: #888; }
        .score[title], .rec[title] { cursor: help; }
        .reserve-not-met { color: #f87171; }
        .reserve-met { color: #4ade80; }
        /* Tooltip styles */
        .tooltip-container {
            position: relative;
            display: inline-block;
        }
        .tooltip-content {
            visibility: hidden;
            position: absolute;
            z-index: 100;
            bottom: 125%;
            left: 50%;
            transform: translateX(-50%);
            background: #1a1a2e;
            border: 1px solid #00d4ff;
            border-radius: 8px;
            padding: 12px;
            width: 300px;
            font-size: 12px;
            line-height: 1.5;
            box-shadow: 0 4px 12px rgba(0,0,0,0.5);
        }
        .tooltip-container:hover .tooltip-content {
            visibility: visible;
        }
        .tooltip-content::after {
            content: "";
            position: absolute;
            top: 100%;
            left: 50%;
            margin-left: -5px;
            border-width: 5px;
            border-style: solid;
            border-color: #00d4ff transparent transparent transparent;
        }
        .tooltip-content strong { color: #00d4ff; }
        .tooltip-content .profit-positive { color: #4ade80; }
        .tooltip-content .profit-negative { color: #f87171; }
        .btn-reanalyze { background: #9333ea; color: white; }
        .btn-reanalyze:hover { background: #7c3aed; }
        .actions {
            display: flex;
            gap: 5px;
        }
        .btn {
            padding: 6px 10px;
            border-radius: 4px;
            border: none;
            cursor: pointer;
            font-size: 12px;
            font-weight: 500;
            transition: all 0.2s;
        }
        .btn:disabled { opacity: 0.5; cursor: not-allowed; }
        .btn-open { background: #3b82f6; color: white; }
        .btn-open:hover { background: #2563eb; }
        .btn-watch { background: #22c55e; color: white; }
        .btn-watch:hover { background: #16a34a; }
        .btn-unwatch { background: #f97316; color: white; }
        .btn-unwatch:hover { background: #ea580c; }
        .btn-ignore { background: #ef4444; color: white; }
        .btn-ignore:hover { background: #dc2626; }
        .btn-unignore { background: #8b5cf6; color: white; }
        .btn-unignore:hover { background: #7c3aed; }
        .btn-analyze { background: #06b6d4; color: white; }
        .btn-analyze:hover { background: #0891b2; }
        .btn-analyze.analyzing { background: #666; }
        .loading {
            text-align: center;
            padding: 40px;
            color: #888;
        }
        .rec {
            font-size: 11px;
            padding: 2px 6px;
            border-radius: 3px;
            text-transform: uppercase;
        }
        .rec-strong_buy { background: #166534; color: #4ade80; }
        .rec-buy { background: #14532d; color: #86efac; }
        .rec-maybe { background: #854d0e; color: #fbbf24; }
        .rec-pass { background: #7f1d1d; color: #fca5a5; }
        .rec-avoid { background: #450a0a; color: #f87171; }
        .toast {
            position: fixed;
            bottom: 20px;
            right: 20px;
            padding: 12px 20px;
            background: #16213e;
            border: 1px solid #00d4ff;
            border-radius: 8px;
            color: #eee;
            z-index: 1000;
            animation: fadeIn 0.3s;
        }
        @keyframes fadeIn {
            from { opacity: 0; transform: translateY(20px); }
            to { opacity: 1; transform: translateY(0); }
        }
        .bulk-actions {
            display: flex;
            gap: 10px;
            margin-bottom: 15px;
            padding: 10px;
            background: #0f3460;
            border-radius: 8px;
        }
        .bulk-actions button {
            padding: 8px 16px;
        }
        .checkbox-cell {
            width: 30px;
        }
        .select-all {
            cursor: pointer;
        }
    </style>
</head>
<body>
    <h1>
        GovDeals Auction Hunter
        <div class="stats">
            <span id="total-count">0</span> auctions |
            <span id="watched-count">0</span> watched |
            <span id="analyzed-count">0</span> analyzed
        </div>
    </h1>

    <div class="filters">
        <label>
            Status:
            <select id="filter-status">
                <option value="active">Active</option>
                <option value="ended">Ended</option>
                <option value="">All</option>
            </select>
        </label>
        <label>
            Show:
            <select id="filter-show">
                <option value="unignored">Unignored</option>
                <option value="ignored">Ignored Only</option>
                <option value="watched">Watched Only</option>
                <option value="all">All</option>
            </select>
        </label>
        <label>
            Category:
            <select id="filter-category">
                <option value="">All</option>
                <option value="10">Automobiles</option>
                <option value="12">Trucks</option>
                <option value="88">SUVs</option>
                <option value="90">Vans</option>
            </select>
        </label>
        <label>
            Limit:
            <select id="filter-limit">
                <option value="25">25</option>
                <option value="50" selected>50</option>
                <option value="100">100</option>
                <option value="200">200</option>
            </select>
        </label>
        <button onclick="loadAuctions()">Refresh</button>
    </div>

    <div class="bulk-actions">
        <button class="btn btn-watch" onclick="bulkWatch()">Watch Selected</button>
        <button class="btn btn-ignore" onclick="bulkIgnore()">Ignore Selected</button>
        <button class="btn btn-analyze" onclick="bulkAnalyze()">Analyze Selected</button>
        <button class="btn btn-open" onclick="bulkOpen()">Open Selected</button>
    </div>

    <table>
        <thead>
            <tr>
                <th class="checkbox-cell"><input type="checkbox" class="select-all" onclick="toggleSelectAll(this)"></th>
                <th>ID</th>
                <th class="title-cell">Title</th>
                <th>Price</th>
                <th>Bids</th>
                <th>Ends</th>
                <th>Miles</th>
                <th>Score</th>
                <th>Rec</th>
                <th>Actions</th>
            </tr>
        </thead>
        <tbody id="auctions-body">
            <tr><td colspan="10" class="loading">Loading auctions...</td></tr>
        </tbody>
    </table>

    <div id="toast" class="toast" style="display: none;"></div>

    <script>
        let auctions = [];
        let watchedIds = new Set();

        async function loadAuctions() {
            const status = document.getElementById('filter-status').value;
            const show = document.getElementById('filter-show').value;
            const category = document.getElementById('filter-category').value;
            const limit = document.getElementById('filter-limit').value;

            const params = new URLSearchParams({
                status: status,
                show: show,
                category: category,
                limit: limit
            });

            try {
                const response = await fetch(`/api/auctions?${params}`);
                const data = await response.json();
                auctions = data.auctions;
                watchedIds = new Set(data.watched_ids);

                document.getElementById('total-count').textContent = data.total;
                document.getElementById('watched-count').textContent = data.watched_count;
                document.getElementById('analyzed-count').textContent = data.analyzed_count;

                renderAuctions();
            } catch (error) {
                console.error('Error loading auctions:', error);
                showToast('Error loading auctions');
            }
        }

        function renderAuctions() {
            const tbody = document.getElementById('auctions-body');

            if (auctions.length === 0) {
                tbody.innerHTML = '<tr><td colspan="10" class="loading">No auctions found</td></tr>';
                return;
            }

            tbody.innerHTML = auctions.map(a => {
                const isWatched = watchedIds.has(a.id);
                const isIgnored = a.ignored;
                const rowClass = isIgnored ? 'ignored' : (isWatched ? 'watched' : '');

                const scoreClass = a.score === null ? 'score-none' :
                    a.score >= 60 ? 'score-high' :
                    a.score >= 40 ? 'score-med' : 'score-low';

                const recClass = a.recommendation ? `rec-${a.recommendation}` : '';

                const reserveHtml = a.has_reserve ?
                    (a.reserve_met ?
                        '<span class="reserve-met" title="Reserve met">&#10003;</span>' :
                        '<span class="reserve-not-met" title="Reserve NOT met">&#10007;</span>') : '';

                // Build tooltip for score/recommendation
                let tooltipHtml = '';
                if (a.analysis) {
                    const profitClass = (a.analysis.profit_potential || 0) >= 0 ? 'profit-positive' : 'profit-negative';
                    tooltipHtml = `
                        <div class="tooltip-content">
                            <strong>AI Analysis</strong><br>
                            ${a.analysis.condition_summary || 'No summary'}<br><br>
                            <strong>Financials:</strong><br>
                            Market Value: $${(a.analysis.market_value || 0).toLocaleString()}<br>
                            Repair Cost: $${(a.analysis.repair_cost || 0).toLocaleString()}<br>
                            <span class="${profitClass}">Profit: $${(a.analysis.profit_potential || 0).toLocaleString()}</span><br><br>
                            <strong>Reason:</strong> ${a.analysis.reason || 'N/A'}
                        </div>
                    `;
                }

                // Score cell with tooltip
                const scoreCell = a.score !== null ? `
                    <div class="tooltip-container">
                        <span class="score ${scoreClass}">${a.score}</span>
                        ${tooltipHtml}
                    </div>
                ` : '<span class="score score-none">-</span>';

                // Rec cell with tooltip
                const recCell = a.recommendation ? `
                    <div class="tooltip-container">
                        <span class="rec ${recClass}">${a.recommendation}</span>
                        ${tooltipHtml}
                    </div>
                ` : '-';

                // Location/distance display
                const locationStr = a.state ? `${a.state}` : '?';
                const distanceStr = a.distance ? `${Math.round(a.distance)}mi` : '?';

                return `
                    <tr class="${rowClass}" data-id="${a.id}">
                        <td class="checkbox-cell">
                            <input type="checkbox" class="row-checkbox" data-id="${a.id}">
                        </td>
                        <td>${a.id}</td>
                        <td class="title-cell">
                            <a href="${a.url}" target="_blank" class="title-link" title="${a.title}">
                                ${a.title.substring(0, 50)}${a.title.length > 50 ? '...' : ''}
                            </a>
                        </td>
                        <td class="price">$${a.price.toLocaleString()} ${reserveHtml}</td>
                        <td>${a.bids}</td>
                        <td>${a.ends}</td>
                        <td title="${locationStr}">${distanceStr}</td>
                        <td>${scoreCell}</td>
                        <td>${recCell}</td>
                        <td class="actions">
                            <button class="btn btn-open" onclick="openAuction(${a.id}, '${a.url}')" title="Open in browser">Open</button>
                            ${isWatched ?
                                `<button class="btn btn-unwatch" onclick="unwatchAuction(${a.id})" title="Remove from watch list">Unwatch</button>` :
                                `<button class="btn btn-watch" onclick="watchAuction(${a.id})" title="Add to watch list">Watch</button>`
                            }
                            ${isIgnored ?
                                `<button class="btn btn-unignore" onclick="unignoreAuction(${a.id})" title="Show again">Unignore</button>` :
                                `<button class="btn btn-ignore" onclick="ignoreAuction(${a.id})" title="Hide from list">Ignore</button>`
                            }
                            <button class="btn ${a.score !== null ? 'btn-reanalyze' : 'btn-analyze'}" onclick="analyzeAuction(${a.id}, this)" title="${a.score !== null ? 'Re-run AI analysis' : 'Run AI analysis'}">
                                ${a.score !== null ? 'Re-analyze' : 'Analyze'}
                            </button>
                        </td>
                    </tr>
                `;
            }).join('');
        }

        function openAuction(id, url) {
            window.open(url, '_blank');
        }

        async function watchAuction(id) {
            try {
                await fetch(`/api/auctions/${id}/watch`, { method: 'POST' });
                watchedIds.add(id);
                renderAuctions();
                showToast(`Auction #${id} added to watch list`);
            } catch (error) {
                showToast('Error watching auction');
            }
        }

        async function unwatchAuction(id) {
            try {
                await fetch(`/api/auctions/${id}/unwatch`, { method: 'POST' });
                watchedIds.delete(id);
                renderAuctions();
                showToast(`Auction #${id} removed from watch list`);
            } catch (error) {
                showToast('Error unwatching auction');
            }
        }

        async function ignoreAuction(id) {
            try {
                await fetch(`/api/auctions/${id}/ignore`, { method: 'POST' });
                const auction = auctions.find(a => a.id === id);
                if (auction) auction.ignored = true;
                renderAuctions();
                showToast(`Auction #${id} ignored`);
            } catch (error) {
                showToast('Error ignoring auction');
            }
        }

        async function unignoreAuction(id) {
            try {
                await fetch(`/api/auctions/${id}/unignore`, { method: 'POST' });
                const auction = auctions.find(a => a.id === id);
                if (auction) auction.ignored = false;
                renderAuctions();
                showToast(`Auction #${id} unignored`);
            } catch (error) {
                showToast('Error unignoring auction');
            }
        }

        async function analyzeAuction(id, btn) {
            btn.textContent = 'Analyzing...';
            btn.classList.add('analyzing');
            btn.disabled = true;

            try {
                const response = await fetch(`/api/auctions/${id}/analyze`, { method: 'POST' });
                const data = await response.json();

                const auction = auctions.find(a => a.id === id);
                if (auction && data.analysis) {
                    auction.score = data.analysis.overall_score;
                    auction.recommendation = data.analysis.recommendation;
                }
                renderAuctions();
                showToast(`Auction #${id} analyzed: ${data.analysis?.recommendation || 'done'}`);
            } catch (error) {
                btn.textContent = 'Analyze';
                btn.classList.remove('analyzing');
                btn.disabled = false;
                showToast('Error analyzing auction');
            }
        }

        function getSelectedIds() {
            const checkboxes = document.querySelectorAll('.row-checkbox:checked');
            return Array.from(checkboxes).map(cb => parseInt(cb.dataset.id));
        }

        function toggleSelectAll(checkbox) {
            const checkboxes = document.querySelectorAll('.row-checkbox');
            checkboxes.forEach(cb => cb.checked = checkbox.checked);
        }

        async function bulkWatch() {
            const ids = getSelectedIds();
            if (ids.length === 0) { showToast('No auctions selected'); return; }

            for (const id of ids) {
                await fetch(`/api/auctions/${id}/watch`, { method: 'POST' });
                watchedIds.add(id);
            }
            renderAuctions();
            showToast(`Watched ${ids.length} auctions`);
        }

        async function bulkIgnore() {
            const ids = getSelectedIds();
            if (ids.length === 0) { showToast('No auctions selected'); return; }

            for (const id of ids) {
                await fetch(`/api/auctions/${id}/ignore`, { method: 'POST' });
                const auction = auctions.find(a => a.id === id);
                if (auction) auction.ignored = true;
            }
            renderAuctions();
            showToast(`Ignored ${ids.length} auctions`);
        }

        async function bulkOpen() {
            const ids = getSelectedIds();
            if (ids.length === 0) { showToast('No auctions selected'); return; }

            ids.forEach(id => {
                const auction = auctions.find(a => a.id === id);
                if (auction) window.open(auction.url, '_blank');
            });
        }

        async function bulkAnalyze() {
            const ids = getSelectedIds();
            if (ids.length === 0) { showToast('No auctions selected'); return; }

            showToast(`Analyzing ${ids.length} auctions... (this may take a while)`);

            for (const id of ids) {
                try {
                    const response = await fetch(`/api/auctions/${id}/analyze`, { method: 'POST' });
                    const data = await response.json();
                    const auction = auctions.find(a => a.id === id);
                    if (auction && data.analysis) {
                        auction.score = data.analysis.overall_score;
                        auction.recommendation = data.analysis.recommendation;
                    }
                    renderAuctions();
                } catch (error) {
                    console.error(`Error analyzing ${id}:`, error);
                }
            }
            showToast(`Analyzed ${ids.length} auctions`);
        }

        function showToast(message) {
            const toast = document.getElementById('toast');
            toast.textContent = message;
            toast.style.display = 'block';
            setTimeout(() => { toast.style.display = 'none'; }, 3000);
        }

        // Load auctions on page load
        loadAuctions();

        // Auto-refresh every 60 seconds
        setInterval(loadAuctions, 60000);
    </script>
</body>
</html>
"""


@app.route('/')
def index():
    """Serve the main page."""
    return render_template_string(HTML_TEMPLATE)


@app.route('/api/auctions')
def get_auctions():
    """Get auctions with filters."""
    db = get_db()
    try:
        status = request.args.get('status', 'active')
        show = request.args.get('show', 'unignored')
        category = request.args.get('category', '')
        limit = int(request.args.get('limit', 50))

        # Determine filters
        include_ignored = show in ('ignored', 'all')

        if show == 'watched':
            # Get watched auctions
            watched = db.get_watched_auctions()
            auction_ids = [w['auction_id'] for w in watched]
            auctions = [db.get_auction(auction_id=aid) for aid in auction_ids]
            auctions = [a for a in auctions if a]
        elif show == 'ignored':
            auctions = db.get_ignored_auctions(limit=limit)
        else:
            auctions = db.get_auctions(
                status=status if status else None,
                category=category if category else None,
                include_ignored=include_ignored,
                limit=limit,
            )

        # Get watched IDs
        watched_auctions = db.get_watched_auctions()
        watched_ids = [w['auction_id'] for w in watched_auctions]

        # Get analysis for each auction
        result = []
        analyzed_count = 0
        for a in auctions:
            analysis = db.get_analysis(a['id'])
            score = None
            recommendation = None
            analysis_data = None
            if analysis:
                score = analysis.get('overall_score')
                recommendation = analysis.get('recommendation')
                analyzed_count += 1
                # Include full analysis data for tooltips
                analysis_data = {
                    'condition_summary': analysis.get('condition_summary', ''),
                    'market_value': float(analysis.get('estimated_market_value', 0) or 0),
                    'repair_cost': float(analysis.get('estimated_repair_cost', 0) or 0),
                    'profit_potential': float(analysis.get('profit_potential', 0) or 0),
                    'reason': analysis.get('recommendation_reason', ''),
                    'is_drivable': analysis.get('is_drivable'),
                    'is_road_legal': analysis.get('is_road_legal'),
                }

            # Format end time
            ends = a.get('auction_end')
            if ends:
                from datetime import datetime
                if isinstance(ends, str):
                    ends = datetime.fromisoformat(ends.replace('Z', '+00:00'))
                now = datetime.now()
                if hasattr(ends, 'tzinfo') and ends.tzinfo:
                    now = datetime.now(ends.tzinfo)
                delta = ends - now
                if delta.total_seconds() < 0:
                    ends_str = 'Ended'
                elif delta.days > 0:
                    ends_str = f'{delta.days}d {delta.seconds // 3600}h'
                elif delta.seconds >= 3600:
                    ends_str = f'{delta.seconds // 3600}h {(delta.seconds % 3600) // 60}m'
                else:
                    ends_str = f'{delta.seconds // 60}m'
            else:
                ends_str = '?'

            result.append({
                'id': a['id'],
                'title': a['title'],
                'url': a['url'],
                'price': float(a.get('current_price', 0) or 0),
                'bids': a.get('bid_count', 0) or 0,
                'ends': ends_str,
                'distance': float(a.get('distance_miles', 0) or 0),
                'category': a.get('category', ''),
                'state': a.get('seller_state', ''),
                'ignored': bool(a.get('ignored')),
                'has_reserve': bool(a.get('has_reserve')),
                'analysis': analysis_data,
                'reserve_met': bool(a.get('reserve_met', True)),
                'score': score,
                'recommendation': recommendation,
            })

        # Get counts
        all_auctions = db.get_auctions(status='active', include_ignored=True, limit=1000)
        total = len(all_auctions)

        return jsonify({
            'auctions': result,
            'watched_ids': watched_ids,
            'total': total,
            'watched_count': len(watched_ids),
            'analyzed_count': analyzed_count,
        })
    finally:
        db.close()


@app.route('/api/auctions/<int:auction_id>/watch', methods=['POST'])
def watch_auction(auction_id):
    """Add auction to watch list."""
    db = get_db()
    try:
        db.watch_auction(auction_id=auction_id)
        return jsonify({'success': True})
    finally:
        db.close()


@app.route('/api/auctions/<int:auction_id>/unwatch', methods=['POST'])
def unwatch_auction(auction_id):
    """Remove auction from watch list."""
    db = get_db()
    try:
        db.unwatch_auction(auction_id=auction_id)
        return jsonify({'success': True})
    finally:
        db.close()


@app.route('/api/auctions/<int:auction_id>/ignore', methods=['POST'])
def ignore_auction(auction_id):
    """Ignore an auction."""
    db = get_db()
    try:
        reason = request.json.get('reason') if request.is_json else None
        db.ignore_auction(auction_id, reason)
        return jsonify({'success': True})
    finally:
        db.close()


@app.route('/api/auctions/<int:auction_id>/unignore', methods=['POST'])
def unignore_auction(auction_id):
    """Unignore an auction."""
    db = get_db()
    try:
        db.unignore_auction(auction_id)
        return jsonify({'success': True})
    finally:
        db.close()


@app.route('/api/auctions/<int:auction_id>/analyze', methods=['POST'])
def analyze_auction(auction_id):
    """Run AI analysis on an auction."""
    db = get_db()
    analyzer = get_analyzer()
    try:
        auction = db.get_auction(auction_id=auction_id)
        if not auction:
            return jsonify({'error': 'Auction not found'}), 404

        # Run analysis
        analyzed = analyze_and_store(db, analyzer, auction_ids=[auction_id], detailed=False)

        # Get the analysis result
        analysis = db.get_analysis(auction_id)

        return jsonify({
            'success': True,
            'analysis': {
                'overall_score': analysis.get('overall_score') if analysis else None,
                'recommendation': analysis.get('recommendation') if analysis else None,
                'condition_summary': analysis.get('condition_summary') if analysis else None,
            } if analysis else None
        })
    finally:
        db.close()


@app.route('/api/auctions/<int:auction_id>')
def get_auction_detail(auction_id):
    """Get detailed auction info."""
    db = get_db()
    try:
        auction = db.get_auction(auction_id=auction_id)
        if not auction:
            return jsonify({'error': 'Auction not found'}), 404

        analysis = db.get_analysis(auction_id)

        return jsonify({
            'auction': {
                'id': auction['id'],
                'title': auction['title'],
                'url': auction['url'],
                'description': auction.get('description', ''),
                'price': float(auction.get('current_price', 0) or 0),
                'bids': auction.get('bid_count', 0),
                'seller_city': auction.get('seller_city', ''),
                'seller_state': auction.get('seller_state', ''),
                'vehicle_year': auction.get('vehicle_year'),
                'vehicle_make': auction.get('vehicle_make'),
                'vehicle_model': auction.get('vehicle_model'),
            },
            'analysis': {
                'overall_score': analysis.get('overall_score'),
                'recommendation': analysis.get('recommendation'),
                'condition_summary': analysis.get('condition_summary'),
                'is_drivable': analysis.get('is_drivable'),
                'is_road_legal': analysis.get('is_road_legal'),
                'profit_potential': float(analysis.get('profit_potential', 0) or 0),
                'recommendation_reason': analysis.get('recommendation_reason'),
            } if analysis else None
        })
    finally:
        db.close()


def run_server(host='0.0.0.0', port=5000, debug=False):
    """Run the Flask development server."""
    print(f"Starting GovDeals web UI at http://{host}:{port}")
    app.run(host=host, port=port, debug=debug)


if __name__ == '__main__':
    run_server(debug=True)

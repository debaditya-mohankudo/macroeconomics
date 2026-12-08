# Stock Tracker MCP — Wyckoff-Driven Technical Analysis

A Claude-integrated stock tracker that monitors equity positions for Wyckoff accumulation/distribution structures, delivering only material changes (no noise).

**Architecture:**
- **Skill mode** (`/stock-tracker <slug>`): Full multi-step pipeline (price, news, delivery %, Wyckoff, fib, shareholding, earnings)
- **MCP server mode**: Exposes Wyckoff analyzer as real-time technical tool for Claude agents
- **Config-driven**: Add new stocks with a single JSON file, no code changes

---

## Quick Start

### 1. Clone & Setup

```bash
git clone <repo-url> ~/repos/stock-tracker-mcp
cd ~/repos/stock-tracker-mcp

# Create virtual environment (optional but recommended)
python3 -m venv venv
source venv/bin/activate
```

### 2. Link Wyckoff Analyzer

The stock-tracker relies on `wyckoff_accumulation_analyzer`. Either:

**Option A: Symlink existing analyzer**
```bash
ln -s ~/workspace/wyckoff_analyzer ~/repos/stock-tracker-mcp/wyckoff_analyzer
```

**Option B: Copy analyzer**
```bash
cp -r ~/workspace/wyckoff_analyzer ~/repos/stock-tracker-mcp/
```

### 3. Add to Claude Code

**For Skill mode** (manual `/stock-tracker` invocation):
```bash
ln -s ~/repos/stock-tracker-mcp/stock_tracker/skill.md ~/.claude/skills/stock-tracker.md
```

**For MCP server mode** (automated Claude integration):
Add to `~/.claude/settings.json`:
```json
{
  "mcpServers": {
    "wyckoff-analyzer": {
      "command": "python",
      "args": [
        "~/repos/stock-tracker-mcp/stock_tracker/mcp_server.py",
        "stdio"
      ]
    }
  }
}
```

---

## Directory Structure

```
stock-tracker-mcp/
├── stock_tracker/
│   ├── mcp_server.py          # MCP server (Wyckoff analyzer tool)
│   ├── skill.md               # Claude skill for /stock-tracker command
│   ├── configs/
│   │   ├── tcs.json           # Example: Accumulation watch (large-cap)
│   │   ├── happiest_minds.json # Example: Accumulation watch (small-cap)
│   │   ├── example.json       # Template for adding new stock
│   │   └── *.json             # One config per tracked stock
│   └── utils/
│       └── helpers.py         # Backfill, volume analysis, etc.
├── wyckoff_analyzer/
│   └── wyckoff_accumulation_analyzer.py  # Core analyzer (symlink or copy)
├── schema/
│   └── schema.sql             # SQLite database schema
├── docs/
│   ├── CONFIG_FORMAT.md       # Stock config specification
│   └── ARCHITECTURE.md        # Design & data flow
└── README.md (this file)
```

---

## Usage

### Skill Mode: CLI-like Tracking

```bash
# Run tracker for a stock
/stock-tracker tcs

# Run tracker for another stock
/stock-tracker happiest_minds
```

Output: Diffs only what changed since last run. No noise.

**Example output:**
```
TCS (Tata Consultancy Services) — 2026-08-05

Price: ₹2,460 (+0.0%)  Vol: 2.79M

[ALERT] Fib/Wyckoff confluence tested
  Close within 0.43% of 38.2% fib level, which sits 0.98% below Wyckoff AR high

[WATCH] Volume contracting (0.57x 20-day avg)
  Testing resistance on weak volume = weaker breakout signal

Wyckoff: Accumulation-A | Support ₹2,048.67 Resistance ₹2,495.0
Fib: 38.2% ₹2,470.70 (0.43% away, downtrend)
Delivery: 53.97% (+6.49pp vs 10d avg, sector-wide)

Next watch: Does price clear Rs2495 on >2x volume?
```

### MCP Server Mode: Claude Integration

Once configured, Claude can call Wyckoff analysis tools directly:

```python
# Claude agent can now use:
# - analyze_accumulation(ticker, period="1y")
# - get_support_resistance(ticker)
# - check_spring_or_sos(ticker)

result = analyze_accumulation("TCS.NS", period="1y")
# Returns: {phase, score, confidence, support, resistance, events}
```

---

## Adding a New Stock

1. **Analyze the chart first** — run Wyckoff analyzer manually, identify the structure
2. **Create config file** at `stock_tracker/configs/<slug>.json`:

```json
{
  "slug": "new_stock",
  "display_name": "New Stock Ltd",
  "yf_ticker": "NEWSTK.NS",
  "bse_scrip_code": "999999",
  "db_path": "~/project-companion/data/new_stock.db",
  "vault_note": "Stocks/NEWSTK_tracker",
  "wyckoff_period": "1y",
  "thesis_mode": "accumulation_watch",
  "sector": {
    "name": "IT Services",
    "cyclicality": "cyclical",
    "peer_tickers": ["INFY.NS", "HCLTECH.NS"],
    "benchmark_ticker": "^CNXIT",
    "cap_tier": "large",
    "cap_tier_benchmark_ticker": null
  },
  "news_queries": ["..."],
  "fib_confluence": {
    "fib_distance_pct": 1.0,
    "wyckoff_alignment_pct": 1.0,
    "require_both_methods": true
  },
  "delivery_pct": {
    "elevated_threshold_pp": 10.0,
    "require_confluence": true,
    "sector_peer_check": true
  },
  "price_alert_threshold": 3.0,
  "volume_spike_multiple": 2.0
}
```

3. **Run tracker**:
```bash
/stock-tracker new_stock
```

---

## Configuration Reference

### Stock Config Fields

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `slug` | string | ✅ | Unique identifier, used in `/stock-tracker <slug>` |
| `display_name` | string | ✅ | Human-readable name |
| `yf_ticker` | string | ✅ | Yahoo Finance symbol (e.g., "TCS.NS") |
| `bse_scrip_code` | string | ✅ | BSE scrip code for shareholding lookups |
| `db_path` | string | ✅ | Path to SQLite database (can use `~`) |
| `vault_note` | string | ✅ | Path in Obsidian vault for daily notes |
| `wyckoff_period` | string | ✅ | Lookback period ("1y", "6mo", etc.) |
| `thesis_mode` | string | ✅ | "accumulation_watch" or "distribution_watch" |
| `sector` | object | ❌ | Optional: peers, benchmark, cap tier |
| `news_queries` | array | ✅ | Web search queries for monitoring |
| `fib_confluence` | object | ✅ | Fibonacci alert thresholds |
| `delivery_pct` | object | ✅ | Delivery % alert thresholds |
| `price_alert_threshold` | number | ✅ | % move to trigger ALERT |
| `volume_spike_multiple` | number | ✅ | Volume multiplier for ALERT |

---

## Database

Each stock gets its own SQLite database (specified in config's `db_path`).

**Schema** (see `schema/schema.sql`):
- `price_history` — daily OHLCV + P/E, market cap
- `wyckoff_state` — phase, score, support/resistance
- `fib_levels` — retracement levels, confluence signals
- `delivery_data` — delivery %, sector peer alignment
- `news_events` — classified news (bullish/bearish/neutral)
- `shareholding` — quarterly FII/DII/promoter %
- `thesis_checkpoints` — dated record of thesis status
- `quarterly_results` — earnings, PAT, margins
- `analyst_forecasts` — consensus target, rating counts

**Backfill history:**
```bash
# 20+ days of price/volume
cd ~/repos/stock-tracker-mcp
uv run python -c "from stock_tracker.utils import backfill_history; backfill_history('TCS.NS', 30)"
```

---

## Skill Integration

The skill (`stock_tracker/skill.md`) handles:
1. Load config → DB init
2. Fetch live price (yfinance)
3. NSE delivery % archive
4. Web search for news
5. Wyckoff phase analysis
6. Fibonacci levels
7. Sector relative-strength
8. Shareholding trends
9. Earnings/analyst data
10. Flag evaluation
11. Thesis checkpoint update
12. Vault note append

**Key design:** Only logs what *changed* since last run. A flat day with no news = "No material change today" (one line output).

---

## Development

### Running MCP Server Locally

```bash
uv run python stock_tracker/mcp_server.py stdio
```

Then send JSON on stdin:
```json
{"tool": "analyze_accumulation", "args": {"ticker": "TCS.NS"}}
```

### Testing the Wyckoff Analyzer

```python
from wyckoff_analyzer.wyckoff_accumulation_analyzer import analyze

result = analyze("TCS.NS", period="1y")
print(result["phase"])  # e.g., "C" (Phase C)
print(result["score"])  # e.g., 75 (strong accumulation)
print(result["events"]["spring"])  # Spring event details
```

---

## Contributing

- Add new stocks via config files (no code needed)
- Threshold tuning: edit `stock_tracker/configs/<slug>.json`
- Wyckoff analyzer improvements: submit to upstream `~/workspace/wyckoff_analyzer`
- MCP server enhancements: extend `mcp_server.py` with new tool methods

---

## License

Internal use — Stock Tracker MCP

---

## References

- **Wyckoff Method**: Classic technical analysis framework for accumulation/distribution detection
- **Fibonacci Retracements**: Support/resistance levels derived from swing extremes
- **Delivery %** (NSE-specific): Real ownership change vs. intraday speculation
- **MCP (Model Context Protocol)**: Standard for extending Claude with custom tools

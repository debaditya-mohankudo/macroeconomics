-- Stock Tracker Database Schema
-- Identical across all tracked stocks, config-driven naming only

CREATE TABLE IF NOT EXISTS price_history (
    date TEXT PRIMARY KEY,
    open REAL,
    high REAL,
    low REAL,
    close REAL,
    volume INTEGER,
    pe_ratio REAL,
    market_cap REAL
);

CREATE TABLE IF NOT EXISTS news_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT,
    headline TEXT,
    source TEXT,
    url TEXT,
    category TEXT CHECK(category IN ('block_deal','promoter','product','earnings','macro','mna','other')),
    sentiment TEXT CHECK(sentiment IN ('bullish','bearish','neutral')),
    keywords TEXT
);

CREATE TABLE IF NOT EXISTS shareholding (
    quarter TEXT PRIMARY KEY,
    promoter_pct REAL,
    fii_pct REAL,
    dii_pct REAL,
    retail_pct REAL
);

CREATE TABLE IF NOT EXISTS wyckoff_state (
    date TEXT PRIMARY KEY,
    phase TEXT,
    score INTEGER,
    confidence INTEGER,
    support_level REAL,
    resistance_level REAL,
    notes TEXT
);

CREATE TABLE IF NOT EXISTS delivery_data (
    date TEXT PRIMARY KEY,
    qty_traded INTEGER,
    deliverable_qty INTEGER,
    delivery_pct REAL,
    avg_10d_delivery_pct REAL,
    delta_vs_avg_pp REAL,
    notes TEXT
);

CREATE TABLE IF NOT EXISTS fib_levels (
    date TEXT PRIMARY KEY,
    swing_high REAL,
    swing_low REAL,
    swing_high_date TEXT,
    swing_low_date TEXT,
    direction TEXT CHECK(direction IN ('uptrend','downtrend')),
    level_236 REAL,
    level_382 REAL,
    level_500 REAL,
    level_618 REAL,
    level_786 REAL,
    nearest_level TEXT,
    nearest_level_price REAL,
    distance_pct REAL,
    notes TEXT
);

CREATE TABLE IF NOT EXISTS thesis_checkpoints (
    date TEXT PRIMARY KEY,
    bull_case_intact INTEGER,
    watch_items TEXT,
    invalidation_trigger TEXT,
    confidence_score INTEGER,
    confidence_breakdown TEXT
);

CREATE TABLE IF NOT EXISTS quarterly_results (
    quarter TEXT PRIMARY KEY,
    report_date TEXT,
    revenue_cr REAL,
    revenue_est_cr REAL,
    pat_cr REAL,
    pat_est_cr REAL,
    ebitda_margin_pct REAL,
    eps REAL,
    yoy_revenue_pct REAL,
    yoy_pat_pct REAL,
    beat_miss TEXT,
    notes TEXT
);

CREATE TABLE IF NOT EXISTS analyst_forecasts (
    date TEXT PRIMARY KEY,
    target_price REAL,
    analyst_count INTEGER,
    buy_count INTEGER,
    hold_count INTEGER,
    sell_count INTEGER,
    next_earnings_date TEXT,
    fy_rev_est_cr REAL,
    fy_pat_est_cr REAL,
    source TEXT
);

CREATE TABLE IF NOT EXISTS sector_forecasts (
    quarter TEXT PRIMARY KEY,
    outlook TEXT CHECK(outlook IN ('bullish','bearish','neutral','mixed')),
    summary TEXT,
    sources TEXT
);

CREATE TABLE IF NOT EXISTS dma_levels (
    date TEXT PRIMARY KEY,
    close REAL,
    dma_10 REAL,
    dma_20 REAL,
    dma_50 REAL,
    dma_100 REAL,
    dma_200 REAL,
    price_vs_20 TEXT CHECK(price_vs_20 IN ('above','below')),
    price_vs_50 TEXT CHECK(price_vs_50 IN ('above','below')),
    price_vs_200 TEXT CHECK(price_vs_200 IN ('above','below')),
    gap_20_50_pct REAL,
    crossover_state TEXT CHECK(crossover_state IN ('golden_cross','death_cross','none')),
    notes TEXT
);

CREATE TABLE IF NOT EXISTS vpoc_state (
    date TEXT PRIMARY KEY,
    vpoc_price REAL,
    lookback_days INTEGER,
    bins INTEGER,
    poc_volume_share REAL,
    price_vs_vpoc TEXT CHECK(price_vs_vpoc IN ('above','below','at')),
    distance_pct REAL,
    confidence INTEGER,
    notes TEXT
);

-- Near-month F&O positioning for F&O-eligible configs only (cfg["fno"] == true).
-- One new row per run, like delivery_data -- a fresh daily data point, not a
-- recomputed "only if changed" state. Derived-value style (pcr_oi, not the raw
-- CE/PE OI totals it's computed from) matching delivery_data. Written by
-- update_fno(), a standalone step (never folded into update_run). buildup_label
-- is price-move sign x OI-change sign on the near-month stock future.
CREATE TABLE IF NOT EXISTS fno_data (
    date TEXT PRIMARY KEY,
    near_expiry TEXT,
    fut_oi INTEGER,
    fut_oi_chg_pct REAL,
    fut_close REAL,
    price_chg_pct REAL,
    buildup_label TEXT CHECK(buildup_label IN
        ('long_buildup','short_buildup','short_covering','long_unwinding','flat')),
    pcr_oi REAL,
    pcr_prev REAL,
    notes TEXT
);

-- US-listed analogue of delivery_data's *slot*, not its meaning: FINRA Reg SHO
-- daily short-sale volume (primary: api.finra.org regShoDaily, per-facility rows
-- summed per date; fallback: cdn.finra.org CNMSshvol<YYYYMMDD>.txt daily file). It is NOT short interest -- market-maker liquidity
-- provision is marked short, so a high short_pct is normal (ORCL's Aug-2026
-- pre-print range was 24-42%) -- there is no universal norm; the signal is a deviation from the stock's own average (a low
-- short_pct on a down day = selling came from long holders). Covers only
-- FINRA-reported (off-exchange/TRF) volume -- finra_share_pct records how
-- much of consolidated volume that is. One new row per session, like
-- delivery_data. avg_10d_short_pct / delta_vs_avg_pp stay NULL until 10 rows
-- exist (never fabricate a baseline). Kept separate from delivery_data so NSE
-- delivery % and US short-volume % never share a column.
CREATE TABLE IF NOT EXISTS short_volume (
    date TEXT PRIMARY KEY,
    short_volume INTEGER,
    short_exempt_volume INTEGER,
    finra_total_volume INTEGER,
    consolidated_volume INTEGER,
    short_pct REAL,
    finra_share_pct REAL,
    avg_10d_short_pct REAL,
    delta_vs_avg_pp REAL,
    markets TEXT,
    notes TEXT
);

-- Superseded elliott_wave_state (task:458854f3) -- table intentionally left
-- unmigrated on existing DBs; CREATE TABLE IF NOT EXISTS never touches it,
-- and it's simply no longer read or written.

-- Always-fresh intraday snapshot for "today's live number" -- decoupled from
-- the wyckoff_analyzer's historical OHLCV cache (which is fine being hours
-- stale, since a year of past bars barely changes). Single row per ticker,
-- overwritten on every fetch -- never accumulates history, that is
-- price_history's job. Exists so a live-price read never has to share
-- freshness policy with the much larger, legitimately-cacheable historical
-- fetch used for Wyckoff/fib.
CREATE TABLE IF NOT EXISTS live_quote (
    ticker TEXT PRIMARY KEY,
    date TEXT,
    open REAL,
    high REAL,
    low REAL,
    close REAL,
    volume INTEGER,
    pe_ratio REAL,
    market_cap REAL,
    fetched_at TEXT
);

-- Indexes for common queries
CREATE INDEX IF NOT EXISTS idx_price_date ON price_history(date DESC);
CREATE INDEX IF NOT EXISTS idx_news_date ON news_events(date DESC);
CREATE INDEX IF NOT EXISTS idx_wyckoff_date ON wyckoff_state(date DESC);
CREATE INDEX IF NOT EXISTS idx_delivery_date ON delivery_data(date DESC);
CREATE INDEX IF NOT EXISTS idx_fno_date ON fno_data(date DESC);
CREATE INDEX IF NOT EXISTS idx_short_volume_date ON short_volume(date DESC);

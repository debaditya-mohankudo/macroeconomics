-- Dedicated DB for ad-hoc index/ticker chart analysis (plot_sr_chart tool).
-- Separate from schema.sql (per-stock position tracker DBs) because this
-- covers indexes and one-off tickers that aren't tracked positions --
-- one shared DB across all of them, keyed by ticker.

-- interval is part of the key (not just ticker/date) so daily vs weekly
-- bars for the same ticker never collide -- also lets fetch_weekly_ohlc
-- find the last cached bar for a given ticker+interval and only download
-- the incremental delta since then, instead of re-fetching the whole period.
CREATE TABLE IF NOT EXISTS index_price_history (
    ticker TEXT,
    interval TEXT,
    date TEXT,
    open REAL,
    high REAL,
    low REAL,
    close REAL,
    volume INTEGER,
    PRIMARY KEY (ticker, interval, date)
);

-- Keyed by (ticker, period, interval, price) rather than analyzed_at: a
-- rerun over the same data (same ticker/period/interval producing the same
-- band) replaces the existing row instead of accumulating a duplicate.
-- analyzed_at is retained as a plain column recording the most recent run.
CREATE TABLE IF NOT EXISTS index_sr_levels (
    ticker TEXT,
    period TEXT,
    interval TEXT,
    analyzed_at TEXT,
    price REAL,
    role TEXT CHECK(role IN ('support','resistance')),
    band_low REAL,
    band_high REAL,
    touch_count INTEGER,
    PRIMARY KEY (ticker, period, interval, price)
);

-- Keyed by (ticker, period, interval): one current analysis per
-- ticker/period/interval combo, replaced on each rerun rather than
-- accumulating a row per timestamp.
CREATE TABLE IF NOT EXISTS index_chart_analysis (
    ticker TEXT,
    period TEXT,
    interval TEXT,
    analyzed_at TEXT,
    current_price REAL,
    narrative_md TEXT,
    image_path TEXT,
    PRIMARY KEY (ticker, period, interval)
);

CREATE INDEX IF NOT EXISTS idx_index_price_ticker_date ON index_price_history(ticker, date DESC);
CREATE INDEX IF NOT EXISTS idx_index_sr_ticker ON index_sr_levels(ticker, period, interval);

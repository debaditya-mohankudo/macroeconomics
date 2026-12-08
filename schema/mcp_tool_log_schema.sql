-- MCP tool calibration log (classifier_decisions).
-- Cross-cutting infra, not per-stock domain data -- kept in its own DB.

-- Calibration trail for classify_announcements: one row per classification
-- decision (inserted / duplicate / needs_review / invalid). Pooled here rather
-- than per-stock DBs so stated confidence can be calibrated across stocks.
-- human_override and price_ret_* stay NULL until filled in later.
CREATE TABLE IF NOT EXISTS classifier_decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL,
    url TEXT,
    headline TEXT,
    category TEXT,
    sentiment TEXT,
    thesis_effect TEXT,
    materiality TEXT,
    confidence REAL,
    outcome TEXT NOT NULL CHECK(outcome IN ('inserted', 'duplicate', 'needs_review', 'invalid')),
    problems TEXT,
    decided_at TEXT NOT NULL,
    human_override TEXT,
    price_ret_1d REAL,
    price_ret_5d REAL
);

CREATE INDEX IF NOT EXISTS idx_classifier_decisions_slug ON classifier_decisions(slug, decided_at DESC);

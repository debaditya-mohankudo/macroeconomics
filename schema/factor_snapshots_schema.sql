-- Dated factor-graph runs (scripts/factor_graph.py) plus the price outcomes
-- filled in later, so predicted beliefs can be calibrated against what the
-- stock actually did. One row per (slug, as_of, evidence, weights): re-running
-- the same evidence under the same weights is a no-op, a re-run with new
-- evidence under the same weights replaces that day's row (record_snapshot
-- deletes the stale one first), but a re-run under
-- different weights (e.g. a calibration fit's candidate table) inserts a new,
-- comparable row rather than being silently ignored. ret_* stay NULL until
-- enough trading days have passed. weights_json records the edge-confidence
-- weights in force, so a later refit can tell which model produced a row.
CREATE TABLE IF NOT EXISTS factor_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL,
    graph_file TEXT NOT NULL,
    as_of TEXT NOT NULL,
    created_at TEXT NOT NULL,
    target TEXT NOT NULL,
    p_baseline REAL NOT NULL,
    p_target REAL NOT NULL,
    bp_residual REAL,
    evidence_json TEXT NOT NULL,
    marginals_json TEXT NOT NULL,
    weights_json TEXT NOT NULL,
    base_price REAL,
    ret_1d REAL,
    ret_5d REAL,
    ret_20d REAL,
    outcome_filled_at TEXT,
    UNIQUE (slug, as_of, evidence_json, weights_json)
);

CREATE INDEX IF NOT EXISTS idx_factor_snapshots_slug ON factor_snapshots(slug, as_of DESC);

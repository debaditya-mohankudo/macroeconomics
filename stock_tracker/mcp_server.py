#!/usr/bin/env python3
"""
MCP (Model Context Protocol) server for Wyckoff accumulation analysis.

Exposes Wyckoff phase detection and support/resistance levels as MCP tools.
Integrates with the stock-tracker skill to provide real-time technical analysis.

Usage:
    python mcp_server.py
"""

import os
import sys

from mcp.server import MCPServer

# Add the repo root (for stock_tracker.utils) and wyckoff_analyzer to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'wyckoff_analyzer'))

from stock_tracker.utils.db_init import init_db, load_config, read_prior_state
from stock_tracker.utils.run_walker import next_step as _next_step
from stock_tracker.utils.update_run import update_run as _update_run
from stock_tracker.utils.update_run import update_delivery as _update_delivery
from stock_tracker.utils.update_run import update_fno as _update_fno
from stock_tracker.utils.update_run import update_short_volume as _update_short_volume
from stock_tracker.utils.update_run import backfill_short_volume as _backfill_short_volume
from stock_tracker.utils.update_run import US_EXCHANGES as _US_EXCHANGES
from stock_tracker.utils.update_run import nse_fno_symbol as _nse_fno_symbol
from stock_tracker.utils.update_run import sector_relative_strength as _sector_relative_strength
from stock_tracker.utils.update_run import signal_weight_table as _signal_weight_table
from stock_tracker.utils import announcement_classifier as _announcement_classifier
from stock_tracker.utils.chart_tools import plot_sr_chart as _plot_sr_chart

# analyze() is the stdout-safe wrapper from update_run: the raw analyzer prints
# progress to stdout, which corrupts the stdio JSON-RPC stream.
from stock_tracker.utils.update_run import analyze


mcp = MCPServer("wyckoff-analyzer")


ACCUMULATION_PHASE_LABELS = {
    "!": "Structure-Violated",
    "C?": "Accumulation-C-Unconfirmed",
    "?": "No-Pattern",
}

DISTRIBUTION_PHASE_LABELS = {
    "!": "Distribution-Invalidated",
    "?": "No-Distribution-Pattern",
}


def _phase_label(letter: str, bias: str) -> str:
    if bias == "distribution":
        return DISTRIBUTION_PHASE_LABELS.get(letter, f"Distribution-{letter}")
    return ACCUMULATION_PHASE_LABELS.get(letter, f"Accumulation-{letter}")


@mcp.tool()
def analyze_accumulation(ticker: str, period: str = "1y") -> dict:
    """
    Analyze Wyckoff structure, reconciled between accumulation and
    distribution readings.

    Args:
        ticker: NSE/BSE ticker symbol (e.g. "TCS.NS", "HAPPSTMNDS.NS")
        period: Lookback period for analysis (default "1y")

    Returns:
        dict with phase, score, confidence, support/resistance levels.
        phase/score/confidence reflect the reconciled verdict (accumulation
        or distribution, whichever climax is more recent); the losing side,
        if any, is reported separately under "superseded".
    """
    try:
        result = analyze(ticker, period=period)
        verdict = result.get("verdict") or {}
        bias = verdict.get("bias", "accumulation")

        if bias == "distribution":
            phase = verdict.get("phase", "?")
            score = verdict.get("score", 0)
            confidence = verdict.get("confidence", 0)
            phase_desc = verdict.get("desc", "")
        else:
            phase = result.get("phase", "?")
            score = result.get("score", 0)
            confidence = result.get("confidence", 0)
            phase_desc = result.get("phase_desc", "")
        phase_label = _phase_label(phase, bias)

        superseded = verdict.get("superseded")
        superseded_out = None
        if superseded:
            superseded_out = {
                "kind": superseded.get("kind"),
                "phase": _phase_label(superseded.get("phase"), superseded.get("kind")),
                "description": superseded.get("desc"),
                "score": superseded.get("score"),
                "date": superseded["date"].isoformat() if superseded.get("date") is not None else None,
                "note": superseded.get("note"),
            }

        events = result.get("events", {})
        sc = events.get("sc")
        ar = events.get("ar")

        support = round(sc["price_low"], 2) if sc else None
        resistance = round(ar["price_high"], 2) if ar else None

        event_notes = []
        if events.get("spring"):
            spring = events["spring"]
            event_notes.append(f"Spring on {spring['date'].date()}")
        if events.get("sos"):
            sos = events["sos"]
            event_notes.append(f"SOS on {sos['date'].date()}")
        if events.get("lps"):
            event_notes.append(f"{len(events['lps'])} LPS events")
        if events.get("buec"):
            event_notes.append(f"BUEC on {events['buec']['date'].date()}")

        return {
            "status": "success",
            "ticker": ticker,
            "bias": bias,
            "phase": phase_label,
            "phase_code": phase,
            "score": score,
            "confidence": confidence,
            "support_level": support,
            "resistance_level": resistance,
            "support_date": sc["date"].isoformat() if sc else None,
            "resistance_date": ar["date"].isoformat() if ar else None,
            "events": event_notes,
            "phase_description": phase_desc,
            "superseded": superseded_out,
            "report_file": result.get("report", None)
        }
    except Exception as e:
        return {
            "status": "error",
            "ticker": ticker,
            "error": str(e)
        }


@mcp.tool()
def get_support_resistance(ticker: str, period: str = "1y") -> dict:
    """
    Get current support and resistance levels.

    Args:
        ticker: NSE/BSE ticker symbol
        period: Lookback period

    Returns:
        dict with support and resistance prices/dates
    """
    try:
        result = analyze(ticker, period=period)
        events = result.get("events", {})

        sc = events.get("sc")
        ar = events.get("ar")

        return {
            "status": "success",
            "ticker": ticker,
            "support": {
                "price": round(sc["price_low"], 2) if sc else None,
                "date": sc["date"].isoformat() if sc else None,
                "volume_multiple": round(sc["vol_ratio"], 1) if sc else None,
                "type": "Selling Climax"
            },
            "resistance": {
                "price": round(ar["price_high"], 2) if ar else None,
                "date": ar["date"].isoformat() if ar else None,
                "type": "Automatic Rally"
            }
        }
    except Exception as e:
        return {
            "status": "error",
            "ticker": ticker,
            "error": str(e)
        }


@mcp.tool()
def plot_sr_chart(ticker: str, period: str = "3y", interval: str = "1wk") -> dict:
    """
    Draw an S/R-annotated weekly candlestick chart (terminal + saved image)
    and a textual price-action narrative for a ticker or index.

    Auto-detects support/resistance bands via swing-high/low clustering
    (not Wyckoff SC/AR event detection -- see get_support_resistance for that).
    Persists price history, detected levels, and the narrative to a dedicated
    chart_analysis.db, separate from per-stock position DBs.

    Args:
        ticker: NSE/BSE ticker or index symbol (e.g. "^CNXIT", "RELIANCE.NS")
        period: yfinance lookback period (default "3y")
        interval: yfinance bar interval (default "1wk")

    Returns:
        dict with current_price, phase, levels, narrative_md, image_path
    """
    try:
        return _plot_sr_chart(ticker, period=period, interval=interval)
    except Exception as e:
        return {
            "status": "error",
            "ticker": ticker,
            "error": str(e)
        }


@mcp.tool()
def check_spring_or_sos(ticker: str, period: str = "1y") -> dict:
    """
    Check for Spring or Sign-of-Strength events (key entry signals).

    Args:
        ticker: NSE/BSE ticker symbol
        period: Lookback period

    Returns:
        dict with Spring/SOS status and timing
    """
    try:
        result = analyze(ticker, period=period)
        events = result.get("events", {})

        spring = events.get("spring")
        sos = events.get("sos")

        signals = []
        if spring:
            signals.append({
                "type": "Spring",
                "date": spring["date"].isoformat(),
                "price_low": round(spring["price_low"], 2),
                "confidence": "High"
            })
        if sos:
            signals.append({
                "type": "Sign-of-Strength",
                "date": sos["date"].isoformat(),
                "price_close": round(sos["price_close"], 2),
                "confidence": "High"
            })

        return {
            "status": "success",
            "ticker": ticker,
            "signals_detected": len(signals),
            "signals": signals,
            "current_phase": result.get("phase_desc", "")
        }
    except Exception as e:
        return {
            "status": "error",
            "ticker": ticker,
            "error": str(e)
        }


@mcp.tool()
def db_init_state(slug: str) -> dict:
    """
    Bootstrap a tracked stock's DB (creating it from schema.sql if needed)
    and return its prior state for a /stock-tracker run.

    Args:
        slug: config name under stock_tracker/configs/<slug>.json (this repo)

    Returns:
        dict with the loaded config and the latest row from every table
        (price, wyckoff, fib, delivery, shareholding, news, checkpoint,
        quarterly results, analyst forecast).
    """
    try:
        cfg = load_config(slug)
        db = init_db(cfg["db_path"])
        state = read_prior_state(db)
        db.close()
        return {"status": "success", "config": cfg, **state}
    except Exception as e:
        return {"status": "error", "slug": slug, "error": str(e)}


@mcp.tool()
def next_step(slug: str, done: list[str] | None = None) -> dict:
    """
    Walk the stock-tracker process graph
    (.claude/skills/stock-tracker/stock-tracker-process-domain.json) for a run and
    return the next step to do. Gates (weekend/holiday, already covered,
    sector, F&O, knowledge graph, distribution trigger, forecast age, ...) are
    evaluated against the config + prior DB state; steps one MCP call covers
    together (update_run: steps 2/4/4a/4c/4d) count as done once any is done.

    Stateless: call it with the step ids finished so far (`done`), starting
    with none. Nothing is persisted.

    Args:
        slug: config name under stock_tracker/configs/<slug>.json
        done: step ids completed (or deliberately handled) this run,
            e.g. ["step_0", "step_1", "step_2"]

    Returns:
        trading_date: the session the run is for (a weekend/holiday/pre-open
            run resolves to the last real session, so it is not skipped);
            note explains it when it differs from the day the tool is called.
        next: the first pending/unresolved step (id, mcp_tool to call if any,
            doc_ref to read for the manual part, writes, gate details), or
            None when finished. state "unresolved" means a gate couldn't be
            decided mechanically (quarter staleness) -- decide it, then
            either do the step or add its id to `done`.
        pending, unresolved: step ids still open, in run order.
        skipped: skip reason -> the step ids it skips.
    """
    try:
        return _next_step(slug, done)
    except Exception as e:
        return {"status": "error", "slug": slug, "error": str(e)}


@mcp.tool()
def update_run(slug: str) -> dict:
    """
    Run the mechanical (deterministic) part of a /stock-tracker pass for a
    tracked stock: fetch live price, run the Wyckoff analyzer, compute fib
    retracement levels, compute 10/20/50/100/200-day moving averages, build
    a 50-bucket volume profile from the already-fetched OHLCV to find the
    VPOC (volume point of control) price level, and gather the
    mechanically-computable half of the Step 6b confidence signal table
    (fib x Wyckoff confluence, Wyckoff phase, DMA stacking/crossover,
    VPOC) -- writing price_history unconditionally and
    wyckoff_state/fib_levels/dma_levels/vpoc_state only when
    meaningfully changed from the prior row (per the stock-tracker skill's
    hard rules). The DMA check needs >=200 daily bars for a 200DMA reading
    and skips writing (returning an error in that sub-result) if even the
    20/50 windows can't be filled from the fetched history.

    Also fetches delivery % for NSE-listed configs (skill Step 2b's primary
    HTTP-archive path only -- writing delivery_data every run, since it's
    one new daily data point rather than a recomputed state) and runs the
    Step 6 diff/flag table against this run's computed values plus the
    prior-state row (see `flags` in the return -- ALERT/WATCH per the
    skill's table, mechanical rows only).

    Does NOT drive the NSE Safari live-quote fallback or the Security-wise
    Archives backfill UI (Step 2b's manual paths -- use those directly if
    the archive fetch errors), news, shareholding/quarterly/sector-forecast
    signals, the final confidence score/rationale (qualitative synthesis,
    not a formula -- see skill Step 6b), or thesis-checkpoint narrative --
    those stay manual/interactive steps. Also does NOT evaluate the flag
    rows that need external/manual data (new-news classification, promoter
    %/quarterly/analyst/sector-forecast deltas, the macro-benchmark FII/DII
    check) -- see `diff_and_flag()`'s docstring for the exact list.

    Args:
        slug: config name under stock_tracker/configs/<slug>.json (this repo)

    Returns:
        dict with the price row written; wyckoff/fib/dma/vpoc/
        delivery results plus whether each was actually written (False
        means unchanged from prior, insufficient history for dma, or a
        failed/skipped delivery fetch -- see delivery.result.error);
        confidence_signals, the deterministic signal table to fold into
        Step 6b's manual synthesis alongside shareholding/quarterly/
        sector-forecast/management inputs (score from each signal's
        thesis_lean, supports/against the config's thesis_mode, not the raw
        bullish/bearish lean -- see its score_direction); and flags, the Step 6
        ALERT/WATCH list this run's computed values trigger.
    """
    try:
        return _update_run(slug)
    except Exception as e:
        return {"status": "error", "slug": slug, "error": str(e)}


@mcp.tool()
def update_delivery(slug: str) -> dict:
    """
    Fetch and write today's delivery % for a tracked stock from NSE's daily
    MTO archive (skill Step 2b's primary HTTP-GET path only). Tries a plain
    urllib GET first, then retries once via the system `curl` binary if
    that fails -- NSE's Akamai edge has been observed to reject a urllib
    request outright for a file `curl` fetches fine on the same URL, same
    day (see `_fetch_via_curl`'s docstring in update_run.py), so a urllib
    failure alone doesn't mean the file isn't published yet. Writes
    delivery_data every run (a new daily data point, not a recomputed
    state -- no "unchanged" case to skip). Already covered by
    `update_run(slug)`'s single call for the normal daily pass; this
    standalone tool exists for re-fetching delivery % on its own (e.g.
    re-running after the archive file publishes later in the day) without
    re-running the rest of update_run.

    Does NOT fall back to the NSE Safari live-quote page or drive the
    Security-wise Archives backfill UI -- those stay the skill's manual
    fallback/backfill paths, for when both urllib and curl fail; call them
    directly if this errors with "no delivery row found" (archive not
    published yet) or a network error. Also errors for a BSE-only config
    (no `.NS` yf_ticker) -- no NSE delivery archive exists for those.

    Args:
        slug: config name under stock_tracker/configs/<slug>.json (this repo)

    Returns:
        dict with written (bool) and result -- qty_traded, deliverable_qty,
        delivery_pct, avg_10d_delivery_pct (None until >=1 prior row
        exists), delta_vs_avg_pp; or {"error": ...} in result if the fetch
        failed.
    """
    try:
        cfg = load_config(slug)
        db = init_db(cfg["db_path"])
        prior_rows = [
            r[0] for r in db.execute(
                "SELECT delivery_pct FROM delivery_data ORDER BY date DESC LIMIT 10"
            ).fetchall()
        ]
        result = _update_delivery(db, cfg["yf_ticker"], prior_rows)
        db.commit()
        db.close()
        return {"status": "success", "slug": slug, **result}
    except Exception as e:
        return {"status": "error", "slug": slug, "error": str(e)}


@mcp.tool()
def update_fno(slug: str) -> dict:
    """
    Fetch and write today's near-month F&O positioning for an F&O-eligible
    tracked stock from NSE's daily UDiFF F&O bhavcopy (skill Step 2c's
    primary HTTP-GET path only) -- a zipped CSV, published post-close, no
    session/auth. urllib GET first, then one `curl` retry on failure (same
    Akamai rationale as update_delivery; the zip is fetched binary-safe).
    Writes an fno_data row every run (a new daily data point, not a
    recomputed state).

    STANDALONE -- unlike delivery %, this is NOT part of update_run(slug)'s
    single daily call. The skill invokes it directly at Step 2c, and ONLY
    when the config has `"fno": true`. Everything else in a run
    (Wyckoff/fib/dma/vpoc via update_run, delivery %, news, sector,
    shareholding, the Step 6b synthesis and the thesis checkpoint) stays
    where it is.

    Errors (status "error", or written=false with an error in result) for:
    a config without `"fno": true`; a non-NSE config or an `nse_url` with no
    parseable `symbol=`; a symbol with no stock-futures row in the bhavcopy
    (not F&O-listed); or the file not being published yet
    (weekend/holiday/too early). The skill does NOT backfill or scrape a
    live option chain in those cases -- it just records that the F&O signal
    was unavailable that run.

    Args:
        slug: config name under stock_tracker/configs/<slug>.json (this repo)

    Returns:
        status "success" with written (bool) and result -- near_expiry,
        fut_oi, fut_oi_chg_pct, fut_close, price_chg_pct, buildup_label
        (long_buildup/short_buildup/short_covering/long_unwinding/flat),
        pcr_oi, pcr_prev (None until >=1 prior row) -- or status "error"
        with the reason. buildup_label is the near-month future's
        price-move sign x OI-change sign; interpreting it as "aggressive
        counter-thesis" vs routine is the skill's Step 2c judgment, and
        this signal can only ever drag the Step 6b score, never lift it.
    """
    try:
        cfg = load_config(slug)
        if not cfg.get("fno"):
            return {
                "status": "error",
                "slug": slug,
                "error": f"config {slug!r} is not F&O-eligible (no \"fno\": true); Step 2c is skipped",
            }
        symbol = _nse_fno_symbol(cfg)
        db = init_db(cfg["db_path"])
        prior_rows = [
            r[0] for r in db.execute(
                "SELECT pcr_oi FROM fno_data ORDER BY date DESC LIMIT 5"
            ).fetchall()
        ]
        result = _update_fno(db, symbol, prior_rows)
        db.commit()
        db.close()
        return {"status": "success", "slug": slug, "symbol": symbol, **result}
    except Exception as e:
        return {"status": "error", "slug": slug, "error": str(e)}


@mcp.tool()
def update_short_volume(slug: str, backfill_sessions: int = 0) -> dict:
    """
    Fetch and write FINRA Reg SHO daily short-sale volume for a US-listed
    (NYSE/NASDAQ) tracked stock into short_volume -- the US stand-in for the
    slot NSE delivery % fills (US exchanges publish no delivery figure).
    Source: FINRA's public Query API (regShoDaily, per-facility rows summed
    to the consolidated figure), with the cdn.finra.org daily file as a
    single-date fallback; data publishes ~6 PM ET. A backfill is ONE API
    range request -- the CDN blocks per-date bursts.

    NOT short interest: market-maker liquidity provision is marked short, so
    a high short_pct is routine (ORCL ran 24-42% in Aug 2026) -- the signal is a
    deviation from the stock's own trailing average (delta_vs_avg_pp).
    avg_10d_short_pct stays None until 10 prior rows exist. Context-only;
    not part of the Step 6b score.

    Already covered by `update_run(slug)` for the daily pass on US configs;
    this standalone tool re-fetches the latest session on its own, or with
    backfill_sessions > 0 backfills that many completed sessions oldest-first
    (session dates + consolidated volume from yfinance; price_history is not
    touched).

    Args:
        slug: config name under stock_tracker/configs/<slug>.json (this repo)
        backfill_sessions: 0 = latest completed session only; N = backfill
            the last N completed sessions

    Returns:
        status "success" with written + result (daily) or written count,
        rows and per-date errors (backfill); status "error" for a non-US
        config.
    """
    try:
        cfg = load_config(slug)
        if cfg.get("exchange") not in _US_EXCHANGES:
            return {
                "status": "error",
                "slug": slug,
                "error": f"config {slug!r} is not US-listed (exchange={cfg.get('exchange')!r}); use update_delivery",
            }
        db = init_db(cfg["db_path"])
        if backfill_sessions > 0:
            result = _backfill_short_volume(db, cfg["yf_ticker"], cfg["exchange"], backfill_sessions)
        else:
            result = _update_short_volume(db, cfg["yf_ticker"], cfg["exchange"])
        db.commit()
        db.close()
        return {"status": "success", "slug": slug, **result}
    except Exception as e:
        return {"status": "error", "slug": slug, "error": str(e)}


@mcp.tool()
def sector_relative_strength(slug: str) -> dict:
    """
    Sector/cap-tier relative-strength context (skill Step 3b): 6-month and
    3-month % change for the tracked stock, its sector peers, the sector
    benchmark index, and the cap-tier benchmark index if set -- one
    yf.download() batch call, no browsing. Read-only context: does not
    write to the DB and gets no ALERT/WATCH rule of its own -- it exists to
    calibrate how much weight to put on the Wyckoff/fib/delivery signals
    (a stock-specific move reads differently than a sector-wide one).

    Does NOT verify candidate benchmark/peer ticker availability on
    yfinance for a brand-new config's `sector` block -- that ad hoc probing
    (checking a candidate index actually has data, and that its
    `info["longName"]` matches what you expect -- some index tickers
    resolve to a different index than their name suggests) stays a manual/
    interactive step when adding a new sector block.

    Args:
        slug: config name under stock_tracker/configs/<slug>.json (this repo)

    Returns:
        {"skipped": True} if the config has no `sector` block. Otherwise
        dict with tickers (those that returned enough history), unavailable
        ({ticker: weekly_bars} for any peer/benchmark dropped for having <13
        weekly bars -- e.g. an index yfinance returns a single bar for),
        pct_6mo and pct_3mo (each {ticker: pct_change}, pct_3mo None if <13
        weekly bars). Raises if the tracked stock itself has no usable history.
    """
    try:
        cfg = load_config(slug)
        result = _sector_relative_strength(cfg)
        return {"status": "success", "slug": slug, **result}
    except Exception as e:
        return {"status": "error", "slug": slug, "error": str(e)}


@mcp.tool()
def signal_weight_table() -> dict:
    """
    Returns the stock-tracker skill's Step 6b "Weighted inputs" table
    (Signal / Weight / Bullish-lean reading) as a typed dict, verbatim from
    SKILL.md. This is the static reference table the manual confidence-score
    synthesis is judged against -- not per-run computed values. For the
    subset update_run() can compute mechanically each run (fib x Wyckoff
    confluence, wyckoff_phase, dma_stacking, vpoc), see update_run()'s
    `confidence_signals` field instead; those signal names match this
    table's keys but this tool takes no args and hits no network/DB.

    Returns:
        {"signals": {name: {"weight": str, "bullish_lean": str}}} covering
        all 12 Step 6b signals: delivery_vs_confluence, shareholding_inst_delta,
        fib_wyckoff_confluence, wyckoff_phase, quarterly_beat_miss,
        sector_relative_strength, dma_stacking, sector_forecast,
        price_extension, management_flags, vpoc, news_sentiment.
    """
    return _signal_weight_table()


@mcp.tool()
def classify_announcements(slug: str, items: list[dict] | None = None, threshold: float = 0.8) -> dict:
    """
    Skill Step 3's typed classification gate. The session agent supplies the
    labels; this tool validates them against the closed decision schema,
    inserts confident ones through the news dedup path, and logs every
    decision to classifier_decisions (mcp_tool_log.db) for later calibration.

    items: [{date, headline, source, url?, category, sentiment, thesis_effect,
    materiality, confidence}]. Pass none to just read the schema back. URLs
    already in the slug's news_seen log are skipped. Invalid items and items
    with confidence < threshold come back under needs_review and are neither
    inserted nor marked seen -- judge those yourself and resubmit.

    Returns {status, inserted, duplicates, needs_review, skipped_seen, schema}.
    """
    try:
        result = _announcement_classifier.classify_announcements(slug, items or [], threshold=threshold)
        return {"status": "success", **result, "schema": _announcement_classifier.schema()}
    except Exception as e:
        return {"status": "error", "error": str(e), "schema": _announcement_classifier.schema()}


if __name__ == "__main__":
    mcp.run(transport="stdio")

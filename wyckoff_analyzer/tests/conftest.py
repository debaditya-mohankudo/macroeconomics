"""Shared fixtures for the Wyckoff detector tests."""

from pathlib import Path

import pandas as pd
import pytest

import wyckoff_accumulation_analyzer as W

FIXTURE_DIR = Path(__file__).parent / "fixtures"


def load_ohlcv(name: str) -> pd.DataFrame:
    """
    Load a frozen OHLCV slice.

    Deliberately reads a committed CSV rather than .wyckoff_cache.db — the cache is
    gitignored, is rewritten on every --refresh, and its rows advance daily, so tests
    anchored to it would drift on their own.
    """
    path = FIXTURE_DIR / f"{name}.csv"
    df = pd.read_csv(path, index_col="Date", parse_dates=True)
    return df[["Open", "High", "Low", "Close", "Volume"]]


@pytest.fixture(scope="session")
def hm_raw() -> pd.DataFrame:
    """HAPPSTMNDS.NS, 2y, 526 bars ending 2026-07-27. Raw OHLCV."""
    return load_ohlcv("HAPPSTMNDS_NS_2y")


@pytest.fixture(scope="session")
def hm(hm_raw: pd.DataFrame) -> pd.DataFrame:
    """HAPPSTMNDS.NS with derived metric columns."""
    return W.compute_metrics(hm_raw)


@pytest.fixture(scope="session")
def hm_events(hm: pd.DataFrame) -> dict:
    """
    The accumulation chain wired exactly as analyze() wires it.

    Detectors are chained on full-precision values rather than the rounded module
    constants — derived percentages (break_pct, rally_pct) are sensitive to the
    difference, and this matches how production actually calls them.
    """
    sc = W.detect_sc(hm)
    ar = W.detect_ar(hm, sc["idx"])
    sts = W.detect_sts(hm, sc["idx"], ar["idx"], sc["price_low"], ar["price_high"])
    spring = W.detect_spring(hm, sc["price_low"], ar["price_high"], ar["idx"] + 1)
    sos = W.detect_sos(hm, ar["price_high"], spring["idx"] + 1)
    return {
        "sc": sc, "ps": W.detect_ps(hm, sc["idx"]), "ar": ar, "sts": sts,
        "spring": spring, "sos": sos, "lps": [], "buec": None,
        "phase_b": W.analyze_phase_b(hm, sc["idx"], ar["idx"], sts),
    }


@pytest.fixture(scope="session")
def hm_dist(hm: pd.DataFrame) -> dict:
    """
    The distribution chain as production actually runs it.

    Taken from run_detectors() rather than re-wired by hand, because since task
    c7937fbf the distribution search is bounded to the bars it may legitimately
    claim — a hand-wired full-frame chain would no longer match production.
    """
    return W.run_detectors(hm)["dist_events"]


@pytest.fixture(scope="session")
def hm_dist_unbounded(hm: pd.DataFrame) -> dict:
    """
    The distribution chain over the whole frame, ignoring reconciliation.

    Kept so tests can show what the bounding actually prevents.
    """
    bc = W.detect_bc(hm)
    dar = W.detect_dist_ar(hm, bc["idx"])
    sow = W.detect_sow(hm, bc["idx"], dar["price_low"])
    return {
        "bc": bc, "ar": dar,
        "uts": W.detect_uts(hm, bc["idx"], bc["price_high"]),
        "utad": W.detect_utad(hm, bc["idx"], bc["price_high"]),
        "sow": sow,
        "lpsy": W.detect_lpsy(hm, sow["idx"], dar["price_low"]) if sow else None,
    }

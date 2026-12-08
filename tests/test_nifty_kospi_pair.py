from stock_tracker.utils import krx
from stock_tracker.utils import nifty_kospi_pair as pair


def _snapshot(**over):
    """The 2026-11-06 readings, the first observed episode."""
    s = {
        "fii": {"net": -100_416, "min_net_10_sessions": -280_183},
        "brent_5d_pct": -16.4, "brent_last": 98.3,
        "sox_5d_pct": -12.2, "sox_off_low_pct": 4.2,
        "vix_5d_pct": 14.2, "nifty_5d_pct": 8.6,
        "korea_flows": [
            {"date": "2026-11-05", "kospi_pct": -5.28, "foreign_cash": -33_733, "foreign_fut": 14_570},
            {"date": "2026-11-06", "kospi_pct": -6.02, "foreign_cash": -26_892, "foreign_fut": 14_216},
        ],
        "hynix_hold": [("20261101", 48.77), ("20261102", 48.66), ("20261105", 48.27),
                       ("20261106", 48.04)],
    }
    s.update(over)
    return s


def test_num_parses_naver_strings():
    assert krx._num("+14,216") == 14216
    assert krx._num("-26,892") == -26892
    assert krx._num("48.04%") == 48.04


def test_episode_fires_all_entry_conditions():
    v = pair.evaluate(_snapshot())
    assert all(v["entry"].values()), v["entry"]
    assert v["entry_score"] == "5/5"


def test_entry_needs_a_deep_recent_short():
    # the short was covered to -100k today; it counts only if it was deep in the last 10 sessions
    v = pair.evaluate(_snapshot(fii={"net": -100_416, "min_net_10_sessions": -120_000}))
    assert not v["entry"]["fii_heavily_short_nifty"]


def test_episode_exit_only_vix_warning():
    ex = pair.evaluate(_snapshot())["exit"]
    assert ex["india_vix_rising_with_rally"]
    assert not any(v for k, v in ex.items() if k != "india_vix_rising_with_rally")


def test_foreign_buying_on_down_day_flags_kospi_floor():
    flows = [{"date": "2026-11-09", "kospi_pct": -1.0, "foreign_cash": 5_000, "foreign_fut": 0}]
    assert pair.evaluate(_snapshot(korea_flows=flows))["exit"]["foreign_buys_kospi_on_down_day"]


def test_hynix_hold_flat_counts_as_stopped_falling():
    hold = [("1", 48.0), ("2", 47.9), ("3", 48.0), ("4", 48.0)]
    assert pair.evaluate(_snapshot(hynix_hold=hold))["exit"]["hynix_foreign_hold_stopped_falling"]


def test_brent_rearm_and_spent_short():
    ex = pair.evaluate(_snapshot(brent_last=106.0,
                                 fii={"net": -40_000, "min_net_10_sessions": -90_000}))["exit"]
    assert ex["brent_rearmed"] and ex["nifty_short_fuel_spent"]


def test_spread_stats_sign_and_window():
    days = [f"2026-01-{i:02d}" for i in range(1, 31)]
    nifty = [(d, 100 + i) for i, d in enumerate(days)]
    kospi = [(d, 100.0) for d in days]
    st = pair.spread_stats(nifty, kospi)
    assert st["spread_5d"] > 0 and st["spread_20d"] > st["spread_5d"]
    assert st["sessions"] == 30


def test_ensure_flows_fetches_only_missing_dates(tmp_path):
    con = krx.store(tmp_path / "k.db")
    calls = []

    def fake(day_market):
        d, m = day_market
        calls.append(day_market)
        return (d, m, -100.0, 50.0, 50.0, "test", "2026-12-01T00:00:00+00:00") if m == "KOSPI" else \
               (d, m, 20.0, -10.0, -10.0, "test", "2026-12-01T00:00:00+00:00")

    assert krx.ensure_flows(con, ["2026-11-05", "2026-11-06"], fetch=fake) == 2
    assert krx.ensure_flows(con, ["2026-11-05", "2026-11-06", "2026-11-09"], fetch=fake) == 1
    assert [d for d, m in calls if m == "KOSPI"] == ["2026-11-05", "2026-11-06", "2026-11-09"]
    assert len(calls) == 6
    rows = krx.flows(con, ["2026-11-06"])
    assert rows == [{"date": "2026-11-06", "foreign_cash": -100.0, "inst_cash": 50.0,
                     "retail_cash": 50.0, "foreign_fut": 20.0}]


def test_ensure_flows_refetches_until_the_day_has_settled(tmp_path):
    con = krx.store(tmp_path / "k.db")

    def at(fetched_at, net):
        return lambda dm: (*dm, net, 0.0, 0.0, "test", fetched_at)

    day = ["2026-11-25"]
    krx.ensure_flows(con, day, fetch=at("2026-11-25T01:23:04+00:00", -1.0))   # mid-session
    assert krx.ensure_flows(con, day, fetch=at("2026-11-25T11:00:00+00:00", 2.0)) == 1
    assert krx.ensure_flows(con, day, fetch=at("2026-11-26T00:00:00+00:00", 3.0)) == 0
    assert krx.flows(con, day)[0]["foreign_cash"] == 2.0


def test_flows_skip_dates_not_stored(tmp_path):
    con = krx.store(tmp_path / "k.db")
    assert krx.flows(con, ["2026-11-06"]) == []


def test_hold_is_cut_at_as_of(tmp_path):
    con = krx.store(tmp_path / "k.db")
    con.executemany("INSERT INTO krx_foreign_hold VALUES (?,?,?,?,?,?,?)",
                    [(d, "000660", h, 0, 0, "t", "n") for d, h in
                     [("2026-11-04", 48.46), ("2026-11-05", 48.27), ("2026-11-06", 48.04)]])
    assert krx.hold(con, "000660", "2026-11-05") == [("2026-11-04", 48.46), ("2026-11-05", 48.27)]


def test_cli_error_is_one_json_object(capsys, monkeypatch):
    monkeypatch.setattr(krx, "kospi_closes", lambda: (_ for _ in ()).throw(OSError("offline")))
    assert krx.main(["--json", "index"]) == 1
    assert "offline" in capsys.readouterr().out

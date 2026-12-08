import json

from stock_tracker.utils import fii_dii


def _row(date, iso, fii_net, dii_net):
    return {
        "date": date, "date_iso": iso,
        "fii_buy": 10.0, "fii_sell": 10.0 - fii_net, "fii_net": fii_net,
        "dii_buy": 10.0, "dii_sell": 10.0 - dii_net, "dii_net": dii_net,
    }


def test_fold_merges_categories_into_one_row_per_date():
    items = [
        {"category": "DII", "date": "18-Sep-2026", "buyValue": "17310.04", "sellValue": "16290.35", "netValue": "1019.69"},
        {"category": "FII/FPI", "date": "18-Sep-2026", "buyValue": "38461.63", "sellValue": "37862.09", "netValue": "599.54"},
    ]
    (row,) = fii_dii._fold(items)
    assert row["date_iso"] == "2026-09-18"
    assert row["fii_net"] == 599.54 and row["dii_net"] == 1019.69
    assert row["fii_buy"] == 38461.63 and row["dii_sell"] == 16290.35


def test_fold_drops_a_date_missing_one_category():
    items = [{"category": "DII", "date": "18-Sep-2026", "buyValue": "1", "sellValue": "1", "netValue": "0"}]
    assert fii_dii._fold(items) == []


def test_upsert_is_idempotent_and_replaces_by_date(tmp_path):
    db = str(tmp_path / "fii_dii.db")
    fii_dii.upsert([_row("17-Sep-2026", "2026-09-17", -3208.76, 3617.75)], db)
    fii_dii.upsert([_row("17-Sep-2026", "2026-09-17", -100.0, 200.0)], db)
    (m,) = fii_dii.monthly_totals(db)
    assert m["sessions"] == 1 and m["fii_net"] == -100.0 and m["dii_net"] == 200.0


def test_monthly_totals_group_by_calendar_month(tmp_path):
    db = str(tmp_path / "fii_dii.db")
    fii_dii.upsert([
        _row("31-Aug-2026", "2026-08-31", -7985.88, 4588.88),
        _row("01-Sep-2026", "2026-09-01", 1143.38, 1846.94),
        _row("02-Sep-2026", "2026-09-02", 6688.37, 2812.98),
    ], db)
    aug, sep = fii_dii.monthly_totals(db)
    assert (aug["month"], aug["sessions"]) == ("2026-08", 1)
    assert (sep["month"], sep["sessions"]) == ("2026-09", 2)
    assert sep["fii_net"] == 7831.75 and sep["dii_net"] == 4659.92


def test_load_rows_json_derives_date_iso(tmp_path):
    p = tmp_path / "rows.json"
    p.write_text('[{"date": "02-Apr-2026", "fii_buy": 1, "fii_sell": 2, "fii_net": -1, '
                 '"dii_buy": 3, "dii_sell": 2, "dii_net": 1}]')
    (row,) = fii_dii.load_rows_json(str(p))
    assert row["date_iso"] == "2026-04-02"


_OI_CSV = '''""Participant wise Open Interest (no. of contracts) in Equity Derivatives as on Sep 28, 2026"",,,,,,,,,,,,,,
Client Type,Future Index Long,Future Index Short,Future Stock Long,Future Stock Short       ,Option Index Call Long,Option Index Put Long,Option Index Call Short,Option Index Put Short,Option Stock Call Long,Option Stock Put Long,Option Stock Call Short,Option Stock Put Short,Total Long Contracts      ,Total Short Contracts
FII,51567,371236,3537823,3026171,1143622,1439762,1390097,765968,205693,441687,498992,196250,6820153,6248714
TOTAL,498547,498547,8376952,8376952,7893153,5650925,7893153,5650925,4052888,2586499,4052888,2586499,29058964,29058964
'''


def test_parse_participant_oi_skips_title_and_header():
    rows = fii_dii.parse_participant_oi(_OI_CSV, "2026-09-28")
    assert [r["client_type"] for r in rows] == ["FII", "TOTAL"]
    assert rows[0]["fut_idx_long"] == 51567 and rows[0]["fut_idx_short"] == 371236
    assert rows[0]["total_short"] == 6248714


def test_upsert_participant_oi_replaces_by_date_and_type(tmp_path):
    import sqlite3
    db = str(tmp_path / "fii_dii.db")
    rows = fii_dii.parse_participant_oi(_OI_CSV, "2026-09-28")
    fii_dii.upsert_participant_oi(rows, db)
    fii_dii.upsert_participant_oi(rows, db)
    assert sqlite3.connect(db).execute("SELECT COUNT(*) FROM participant_oi").fetchone()[0] == 2


_FO_CSV = (
    "FinInstrmTp,TckrSymb,OpnIntrst,SttlmPric,UndrlygPric\n"
    "STF,ABC,100,10.0,9.5\nSTF,ABC,50,11.0,9.5\nSTO,ABC,999,1.0,9.5\nIDF,NIFTY,5,1.0,1.0\n"
)


def test_parse_stock_fut_oi_sums_expiries_and_drops_non_stock_futures():
    rows = fii_dii.parse_stock_fut_oi(_FO_CSV, "2026-10-05")
    assert rows == [{"date_iso": "2026-10-05", "symbol": "ABC", "oi": 150,
                     "notional_cr": 0.0, "und_price": 9.5}]


def test_label_covers_the_four_oi_price_states_and_flat():
    assert fii_dii._label(5, 2) == "long_buildup"
    assert fii_dii._label(5, -2) == "short_buildup"
    assert fii_dii._label(-5, 2) == "short_covering"
    assert fii_dii._label(-5, -2) == "long_unwinding"
    assert fii_dii._label(0.5, 0.1) == "flat"


def test_buildup_compares_last_two_sessions_and_sorts_by_oi_value(tmp_path):
    db = str(tmp_path / "f.db")
    row = lambda d, s, oi, n, px: {"date_iso": d, "symbol": s, "oi": oi, "notional_cr": n, "und_price": px}
    fii_dii.upsert_stock_fut_oi([row("2026-10-01", "A", 100, 10, 100), row("2026-10-01", "B", 100, 50, 100)], db)
    fii_dii.upsert_stock_fut_oi([row("2026-10-05", "A", 110, 12, 103), row("2026-10-05", "B", 90, 40, 97)], db)
    out = fii_dii.buildup(db)
    assert [(r["symbol"], r["label"]) for r in out] == [("B", "long_unwinding"), ("A", "long_buildup")]
    assert out[0]["d_notional_cr"] == -10.0
    assert fii_dii.buildup(str(tmp_path / "empty.db")) == []


def test_chain_walls_do_not_pool_expiries_sharing_a_snap_ts(tmp_path):
    db = str(tmp_path / "f.db")
    snap = "2026-10-13T15:40:00"
    row = lambda exp, k, ce, pe: {"snap_ts": snap, "symbol": "NIFTY", "expiry": exp, "strike": k,
                                  "spot": 22700.0, "ce_oi": ce, "pe_oi": pe,
                                  **{c: 1.0 for c in fii_dii._CHAIN_COLS if c not in ("ce_oi", "pe_oi")}}
    fii_dii.upsert_option_chain([row("2026-10-13", 22750.0, 300.0, 100.0),
                                 row("2026-10-19", 23000.0, 90.0, 80.0)], db_path=db)
    old = fii_dii.chain_walls(snap, "NIFTY", expiry="2026-10-13", db_path=db)
    new = fii_dii.chain_walls(snap, "NIFTY", expiry="2026-10-19", db_path=db)
    assert old["call_walls"][0][0] == 22750.0 and old["expiry"] == "2026-10-13"
    assert new["call_walls"][0][0] == 23000.0 and new["pcr_oi"] == round(80 / 90, 3)
    assert fii_dii.chain_walls(snap, "NIFTY", db_path=db)["expiry"] in {"2026-10-13", "2026-10-19"}


def test_capture_chain_api_stock_uses_equity_and_zeroes_missing_legs(monkeypatch):
    seen = {}

    def fake(js, msg):
        seen["js"] = js
        return json.dumps({"PAYTM": {"expiry": "23-Nov-2026", "snap_ts": "04-Nov-2026 09:40:32", "spot": 1723,
                                     "rows": [[1700, None, None, None, None, None, 5.0, 40.0, 3, 1, 840]]}})

    monkeypatch.setattr(fii_dii, "_safari_js", fake)
    rows = fii_dii.capture_chain_api("PAYTM")
    assert "'Equity'" in seen["js"] and '"BANKNIFTY"' in seen["js"] and '["PAYTM"]' in seen["js"]
    assert rows[0]["ce_oi"] == 0 and rows[0]["pe_oi"] == 840 and rows[0]["expiry"] == "2026-11-23"

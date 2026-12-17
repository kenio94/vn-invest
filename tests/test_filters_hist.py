"""Chỉ tiêu nhiều năm cho bộ lọc Peter Lynch / O'Neil / Buffett (12/2026)."""
import datetime as dt
import os
import tempfile
import unittest

from vninvest import config, db as dbm, jobs, metrics


def mkdb(nq=40, g=1.05, sector="non", np_dips=()):
    db = dbm.connect(os.path.join(tempfile.mkdtemp(), "h.db"))
    dbm.upsert_stocks(db, [dict(symbol="AAA", exchange="HOSE", name="Cty AAA", industry="", sector=sector, type="STOCK")])
    items, k0 = [], 2026 * 4 + 2 - (nq - 1)          # quý cuối = 2026Q3
    for i in range(nq):
        k = k0 + i
        p = f"{k // 4}Q{k % 4 + 1}"
        m = g ** i * (0.5 if i in np_dips else 1)
        vals = dict(revenue=1000e9 * g ** i, gross_profit=300e9 * g ** i, net_profit_parent=100e9 * m,
                    pretax_profit=130e9 * m, interest_expense=10e9, cfo=120e9 * g ** i, capex=-40e9 * g ** i,
                    equity_total=1000e9 * g ** i, nci=0, total_assets=2500e9 * g ** i, st_debt=100e9, lt_debt=200e9,
                    cash=500e9, st_invest=100e9, inventory=200e9 * g ** i, paid_in_capital=100e9,
                    current_assets=800e9, current_liab=400e9, total_liab=1500e9)
        items += [dict(period=p, key=key, value=v) for key, v in vals.items()]
    dbm.upsert_fin(db, "AAA", items)
    return db


class History(unittest.TestCase):
    def test_eps_cagr_5y_and_peg(self):
        db = mkdb()
        m = metrics.compute(db, "AAA", price=50000.0)
        self.assertEqual(m["eps_cagr_n"], 5)
        self.assertAlmostEqual(m["eps_cagr"], 1.05 ** 4 - 1, places=6)       # 5%/quý → (1,05^4 − 1)/năm
        self.assertAlmostEqual(m["peg"], m["pe"] / (m["eps_cagr"] * 100), places=9)

    def test_eps_cagr_falls_back_to_3y_and_no_1y(self):
        m = metrics.compute(mkdb(nq=16), "AAA", price=50000.0)
        self.assertEqual(m["eps_cagr_n"], 3)
        m = metrics.compute(mkdb(nq=10), "AAA", price=50000.0)
        self.assertIsNone(m["eps_cagr"])
        self.assertIsNone(m["peg"])                  # không dùng tăng trưởng 1 năm thay cho CAGR 3–5 năm

    def test_peg_not_for_shrinking_profit(self):
        m = metrics.compute(mkdb(g=0.98), "AAA", price=50000.0)
        self.assertLess(m["eps_cagr"], 0)
        self.assertIsNone(m["peg"])

    def test_lynch_net_cash_and_inventory(self):
        m = metrics.compute(mkdb(), "AAA", price=50000.0)
        self.assertAlmostEqual(m["net_cash"], 500e9 + 100e9 - 300e9)
        self.assertAlmostEqual(m["net_cash_mcap"], 300e9 / m["mcap"])
        self.assertAlmostEqual(m["pe_xcash"], (50000 - 300e9 / m["shares"]) / m["eps_ttm"], places=6)
        self.assertAlmostEqual(m["inv_gap"], 0.0, places=9)                    # tồn kho và doanh thu cùng tăng 5%/quý
        self.assertAlmostEqual(m["dio_chg"], 0.0, places=9)
        self.assertIsNotNone(m["dio"])

    def test_oneil_and_buffett_history(self):
        m = metrics.compute(mkdb(), "AAA", price=50000.0)
        for k in ("eps_g0", "eps_g1", "eps_g2"):
            self.assertAlmostEqual(m[k], 1.05 ** 4 - 1, places=6)
        self.assertEqual(m["rev_accel"], 0)                                     # tăng đều, không tăng tốc
        self.assertEqual(m["roe_n"], 5)
        self.assertEqual(m["np_n"], 10)
        self.assertEqual(m["np_down"], 0)
        self.assertAlmostEqual(m["np_cagr_l"], 1.05 ** 4 - 1, places=6)
        self.assertEqual(m["gm_trend"], 0)                                      # biên gộp đứng yên 30%: ổn định
        self.assertEqual(m["cf_n"], 5)
        self.assertAlmostEqual(m["fcf_np"], 0.8, places=6)
        self.assertAlmostEqual(m["capex_np"], 0.4, places=6)

    def test_profit_declines_counted(self):
        m = metrics.compute(mkdb(np_dips=(14, 15, 16, 17)), "AAA", price=50000.0)
        self.assertGreaterEqual(m["np_down"], 1)

    def test_financial_skips_inventory_and_cash(self):
        m = metrics.compute(mkdb(sector="bank"), "AAA", price=50000.0)
        for k in ("net_cash", "inv_gap", "dio", "gm_trend", "fcf_np"):
            self.assertIsNone(m[k], k)
        self.assertIsNotNone(m["roe_min"])

    def test_pe_avg_from_quarter_end_prices(self):
        db = mkdb()
        for qe in ("2026-09-30", "2026-06-30", "2026-03-31"):
            dbm.upsert_qpx(db, qe, {"AAA": 40000.0})
        m = metrics.compute(db, "AAA", price=50000.0)
        self.assertEqual(m["pe_avg_n"], 3)
        sh = 100e9 / 10000
        pes = [40000.0 / (sum(100e9 * 1.05 ** (39 - j - i) for i in range(4)) / sh) for j in range(3)]
        self.assertAlmostEqual(m["pe_avg"], sum(pes) / 3, places=6)

    def test_keys_appended_not_reordered(self):
        self.assertEqual(metrics.KEYS[:36][-1], "icr")
        self.assertEqual(metrics.KEYS.index("pe"), 10)


class FakeBulk:
    supports_bulk = True

    def __init__(self):
        self.calls = []

    def prices_by_date(self, d):
        self.calls.append(d)
        if dt.date.fromisoformat(d).day in (30, 31) and d.endswith("-12-31"):
            return {}                                    # giả lập ngày nghỉ cuối năm → lùi ngày
        return {f"S{i}": dict(close=1000.0 + i) for i in range(60)}

    def industries(self):
        return {"S1": ("Tài nguyên", "Kim loại công nghiệp")}


class Sync(unittest.TestCase):
    def test_qprices_once_per_quarter(self):
        db = dbm.connect(os.path.join(tempfile.mkdtemp(), "q.db"))
        p = FakeBulk()
        got, errs = jobs.sync_qprices(db, p, n=4)
        self.assertEqual((got, errs), (4, []))
        n1 = len(p.calls)
        self.assertEqual(jobs.sync_qprices(db, p, n=4), (0, []))               # đã có: không tải lại
        self.assertEqual(len(p.calls), n1)
        self.assertTrue(dbm.load_qpx(db, "S1"))

    def test_industries_table_survives_universe_refresh(self):
        db = dbm.connect(os.path.join(tempfile.mkdtemp(), "i.db"))
        self.assertEqual(jobs.sync_industries(db, FakeBulk()), 1)
        dbm.upsert_stocks(db, [dict(symbol="S1", exchange="HOSE", name="x", industry="", sector="non", type="STOCK")])
        self.assertEqual(dbm.industries(db)["S1"][1], "Kim loại công nghiệp")
        self.assertEqual(jobs.sync_industries(db, FakeBulk()), 0)              # chưa đến hạn làm mới


if __name__ == "__main__":
    unittest.main()

"""Kiểm thử lõi tính toán bằng dữ liệu tổng hợp (không cần mạng). Chạy: python -m unittest discover -s tests"""
import datetime as dt
import os
import tempfile
import unittest

from vninvest import config, db as dbm, fa, jobs, portfolio, scheduler, signals, ta, fin_map
from vninvest.providers import MockProvider


def mkdb():
    return dbm.connect(os.path.join(tempfile.mkdtemp(), "t.db"))


def bar(i, c, h=None, l=None, v=1e6, o=None):
    d = (dt.date(2024, 1, 1) + dt.timedelta(days=i)).isoformat()
    return dict(date=d, open=o or c, high=h or c, low=l or c, close=c, adj=1.0, volume=v, value=v * c,
                ref=None, ceil=None, floor=None)


class TA(unittest.TestCase):
    def test_sma_atr(self):
        self.assertEqual(ta.sma([1, 2, 3, 4], 2), 3.5)
        bars = [dict(high=11, low=9, close=10) for _ in range(30)]
        self.assertAlmostEqual(ta.atr(bars, 14), 2.0)       # TR = 2 mọi phiên

    def test_breakout_detected(self):
        bars = [bar(i, 100 + i * 0.1, h=100 + i * 0.1 + 0.5, l=100 + i * 0.1 - 0.5) for i in range(240)]
        top = max(b["high"] for b in bars[-41:])
        bars.append(bar(240, top * 1.03, h=top * 1.035, l=top * 1.0, o=top * 1.0, v=3e6))
        r = ta.analyze(bars)
        self.assertTrue(r["breakout"] and r["trend_ok"] and not r["extended"])
        self.assertGreater(r["vol_ratio"], 2.5)

    def test_downtrend_not_ok(self):
        bars = [bar(i, 200 - i * 0.3) for i in range(260)]
        r = ta.analyze(bars)
        self.assertFalse(r["trend_ok"])
        self.assertFalse(r["above_ma200"])


class FA(unittest.TestCase):
    def setUp(self):
        self.db = mkdb()
        dbm.upsert_fin(self.db, "AAA", self._fin())
        dbm.upsert_prices(self.db, "AAA", [bar(0, 50000)])

    @staticmethod
    def _fin():
        out = []
        for i in range(16):
            p = fa.shift("2026Q3", i - 15)
            q = int(p[5])
            g = 1.04 ** i
            rows = dict(revenue=1000 * g, gross_profit=300 * g, pretax_profit=140 * g, net_profit_parent=100 * g,
                        interest_expense=5, equity_total=1500 + 50 * i, nci=0, total_assets=3000 + 60 * i,
                        st_debt=200, lt_debt=100, cash=300, st_invest=0, inventory=400 * g, receivables=250 * g,
                        paid_in_capital=100000 * 10000 / 1000, cfo=90 * g * q, capex=-20 * q)   # lũy kế đơn giản
            out += [dict(period=p, key=k, value=float(v)) for k, v in rows.items()]
        return out

    def test_cumulative_cf_is_split(self):
        s = {"2026Q1": 10, "2026Q2": 25, "2026Q3": 45, "2026Q4": 70}
        self.assertEqual(fa.decumulate(s), {"2026Q1": 10, "2026Q2": 15, "2026Q3": 20, "2026Q4": 25})

    def test_ttm_and_ratios(self):
        r = fa.analyze(self.db, "AAA", 50000)
        self.assertEqual(r["period"], "2026Q3")
        by = {x["id"]: x for x in r["ratios"]}
        np_ttm = sum(100 * 1.04 ** i for i in range(12, 16))
        self.assertAlmostEqual(by[1]["detail"]["np_ttm"], np_ttm, 3)
        self.assertAlmostEqual(by[1]["detail"]["yoy"], 1.04 ** 4 - 1, 4)           # tăng 4%/quý
        self.assertGreaterEqual(by[1]["score"], 1)
        self.assertEqual(by[4]["detail"]["nde"], (300 - 300) / (1500 + 50 * 15))   # nợ ròng = 0
        self.assertIsNotNone(by[3]["detail"]["pe"])
        self.assertEqual(by[7]["score"], None if by[7]["status"] == "na" else by[7]["score"])

    def test_governance_needs_manual_flags(self):
        self.db.execute("INSERT INTO manual(symbol,audit_clean,related_ok,insider_ok) VALUES('AAA',1,1,1)")
        self.db.commit()
        r = fa.analyze(self.db, "AAA", 50000)
        self.assertEqual({x["id"]: x for x in r["ratios"]}[7]["score"], 2)
        self.db.execute("UPDATE manual SET audit_clean=0 WHERE symbol='AAA'")
        r = fa.analyze(self.db, "AAA", 50000)
        self.assertEqual({x["id"]: x for x in r["ratios"]}[7]["score"], 0)

    def test_bank_skips_nonfin_ratios(self):
        config.SECTOR["BBB"] = "bank"
        dbm.upsert_fin(self.db, "BBB", [x for x in self._fin() if x["key"] in
                                       ("net_profit_parent", "equity_total", "nci", "total_assets", "paid_in_capital")])
        r = fa.analyze(self.db, "BBB", 30000)
        st = {x["id"]: x["status"] for x in r["ratios"]}
        self.assertEqual((st[4], st[5], st[6]), ("na", "na", "na"))
        self.assertEqual(r["max_points"], 8)
        del config.SECTOR["BBB"]


class Mapping(unittest.TestCase):
    def test_vietnamese_names(self):
        self.assertEqual(fin_map.match("I. Doanh thu thuần về bán hàng và cung cấp dịch vụ")[0], "revenue")
        self.assertEqual(fin_map.match("Lợi nhuận sau thuế của công ty mẹ")[0], "net_profit_parent")
        self.assertEqual(fin_map.match("Lưu chuyển tiền thuần từ hoạt động kinh doanh")[0], "cfo")
        self.assertEqual(fin_map.match("1. Vay và nợ thuê tài chính ngắn hạn")[0], "st_debt")
        self.assertEqual(fin_map.match("Vốn góp của chủ sở hữu")[0], "paid_in_capital")
        self.assertIsNone(fin_map.match("Chi phí bán hàng")[0])


class Portfolio(unittest.TestCase):
    def test_avg_cost_realized_cash(self):
        db = mkdb()
        dbm.set_meta(db, "capital", 1_000_000_000)
        portfolio.add_trade(db, "2026-01-02", "AAA", "buy", 1000, 50000, fee=0)
        portfolio.add_trade(db, "2026-01-05", "AAA", "buy", 1000, 60000, fee=0)
        dbm.upsert_prices(db, "AAA", [bar(0, 66000)])
        p = portfolio.positions(db)
        pos = p["positions"][0]
        self.assertEqual(pos["avg_cost"], 55000)
        self.assertEqual(pos["pnl"], 2000 * 66000 - 110_000_000)
        portfolio.add_trade(db, "2026-01-10", "AAA", "sell", 1000, 65000, fee=0)
        p = portfolio.positions(db)
        self.assertEqual(p["realized"], 10_000_000)
        self.assertEqual(p["cash"], 1e9 - 110e6 + 65e6)
        with self.assertRaises(ValueError):
            portfolio.add_trade(db, "2026-01-11", "AAA", "sell", 5000, 65000)


class Pipeline(unittest.TestCase):
    def test_demo_pipeline_and_alerts(self):
        db = mkdb()
        prov = MockProvider()
        end = dt.date.today().isoformat()
        for s in config.UNIVERSE + [config.INDEX_SYMBOL]:
            dbm.upsert_prices(db, s, prov.prices(s, "2000-01-01", end))
            if s != config.INDEX_SYMBOL:
                dbm.upsert_fin(db, s, prov.financials(s))
        n = signals.run_signals(db)
        self.assertEqual(n, len(config.UNIVERSE))
        acts = {r["action"] for r in dbm.rows(db, "SELECT action FROM signals")}
        self.assertTrue(acts <= {"MUA_BREAKOUT", "MUA_NHIP_CHINH", "THEO_DOI", "TRANH"})
        for r in dbm.rows(db, "SELECT * FROM signals WHERE action LIKE 'MUA%'"):
            self.assertLess(r["stop"], r["entry"] * 0.97)
            self.assertGreater(r["target1"], r["entry"])
            self.assertEqual(r["size"] % 100, 0)
        # vị thế đang giữ chạm cắt lỗ phải sinh cảnh báo KHẨN
        last = dbm.bars(db, "FPT", 1)[0]
        portfolio.add_trade(db, last["date"], "FPT", "buy", 1000, last["close"] * 1.5, fee=0,
                            stop=last["close"] * 1.4)
        signals.run_signals(db)
        kinds = {r["kind"] for r in dbm.rows(db, "SELECT kind FROM alerts WHERE symbol='FPT'")}
        self.assertIn("EXIT_STOP", kinds)

    def test_scheduler_runs_once(self):
        db = mkdb()
        prov = MockProvider()
        now = dt.datetime(2026, 12, 10, 16, 0, tzinfo=jobs.VN)      # thứ Năm, sau 15:30
        ran = scheduler.tick(db, now, prov)
        self.assertIn("portfolio", ran)
        self.assertIn("eod", ran)
        self.assertEqual(scheduler.tick(db, now + dt.timedelta(minutes=5), prov), [])   # không chạy trùng


if __name__ == "__main__":
    unittest.main()

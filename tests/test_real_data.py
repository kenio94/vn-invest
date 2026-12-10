"""Kiểm thử bằng MẪU DỮ LIỆU THẬT lấy từ api-finfo.vndirect.com.vn ngày 10/12/2026 (thư mục tests/fixtures)."""
import json
import os
import unittest

from vninvest import config, db as dbm, fa, jobs
from vninvest.providers import VNDirectProvider

FX = os.path.join(os.path.dirname(__file__), "fixtures")


def load(name):
    with open(os.path.join(FX, name), encoding="utf-8") as f:
        return json.load(f)


class FixtureProvider(VNDirectProvider):
    """VNDirectProvider nhưng trả mẫu thật thay vì gọi mạng."""

    def __init__(self):
        pass

    def _get(self, url, params, tries=3):
        q = params.get("q", "")
        if url.endswith("/stocks"):
            return load("stocks.json")
        if url.endswith("/stock_prices"):
            if q.startswith("date:"):
                return load("prices_bulk.json")
            return load("prices_fpt.json")
        if url.endswith("/financial_statements"):
            sym = q.split("~")[0].split(":")[1]
            return load(f"fin_{sym}.json")
        raise AssertionError(url)


def mkdb():
    import tempfile
    return dbm.connect(os.path.join(tempfile.mkdtemp(), "t.db"))


class RealPrices(unittest.TestCase):
    def setUp(self):
        self.p = FixtureProvider()


    def test_list_stocks_parse(self):
        import vninvest.providers as pv
        rows = load("stocks.json")["data"]
        out = []
        for r in rows:
            fl = (r.get("floor") or "").upper()
            if fl in config.EXCHANGES:
                nm = r.get("companyName") or ""
                out.append((r["code"], fl, pv.guess_sector(nm, "")))
        d = {c: (f, s) for c, f, s in out}
        self.assertEqual(d["VCB"], ("HOSE", "bank"))
        self.assertEqual(d["SSI"][1], "sec")
        self.assertEqual(d["FPT"][1], "non")
        self.assertEqual({f for f, _ in d.values()} - {"HOSE", "HNX", "UPCOM"}, set())

    def test_bulk_prices_by_date(self):
        got = self.p.prices_by_date("2026-12-10")
        fpt = got["FPT"]
        self.assertEqual(fpt["date"], "2026-12-10")
        self.assertAlmostEqual(fpt["close"], 48300, delta=1)          # 48,3 nghìn đồng → 48.300 đồng
        self.assertAlmostEqual(fpt["ref"], 47400, delta=1)
        self.assertAlmostEqual(fpt["ceil"], 50700, delta=1)
        self.assertGreater(fpt["volume"], 1e5)
        self.assertGreater(fpt["value"], 1e9)                         # nmValue đã là đồng, không nhân lại
        self.assertTrue(all(b["close"] > 100 for b in got.values()))  # mọi mã đã quy đổi đơn vị

    def test_history(self):
        bars = self.p.prices("FPT", "2026-11-01", "2026-12-10")
        self.assertEqual(bars, sorted(bars, key=lambda b: b["date"]))
        b = {x["date"]: x for x in bars}["2026-11-20"]
        self.assertAlmostEqual(b["close"], 45000, delta=1)
        self.assertAlmostEqual(b["open"], 45600, delta=1)
        self.assertAlmostEqual(b["value"], 707159915000, delta=1)
        self.assertLess(b["adj"], 1.0)                                 # có điều chỉnh cổ tức → adClose < close


class RealFinancials(unittest.TestCase):
    def setUp(self):
        self.p = FixtureProvider()

    def by(self, sym):
        return {(i["period"], i["key"]): i["value"] for i in self.p.financials(sym)}

    def test_fpt_items(self):
        d = self.by("FPT")
        self.assertEqual(len({p for p, _ in d}), 15)                   # 2023Q1 … 2026Q3
        self.assertAlmostEqual(d[("2026Q3", "net_profit_parent")], 2723122579228, delta=1)
        self.assertAlmostEqual(d[("2026Q3", "revenue")], 13754159003395, delta=1)
        self.assertAlmostEqual(d[("2026Q3", "equity_total")], 44039381339841, delta=1)
        self.assertAlmostEqual(d[("2026Q3", "nci")], 1165791218519, delta=1)
        self.assertAlmostEqual(d[("2026Q3", "paid_in_capital")], 18857276480000, delta=1)
        self.assertAlmostEqual(d[("2026Q3", "st_debt")], 14316470885927, delta=1)
        self.assertAlmostEqual(d[("2026Q3", "interest_expense")], 220351898740, delta=1)
        self.assertAlmostEqual(d[("2026Q3", "capex")], -692317925096, delta=1)
        got = {k for p, k in d if p == "2026Q3"}
        allk = set(__import__("vninvest.fin_map", fromlist=["x"]).CODE_KEYS)
        extra = {"current_assets", "eps_reported", "div_paid"}   # mã bổ sung sau khi chụp mẫu
        self.assertEqual(got, allk - extra)

    def test_cash_flow_is_per_quarter_not_cumulative(self):
        d = self.by("FPT")
        self.assertLess(d[("2026Q1", "cfo")], 0)                       # Q1 âm, Q2 dương: không phải số lũy kế
        self.assertAlmostEqual(d[("2025Q1", "cfo")] + d[("2025Q2", "cfo")] + d[("2025Q3", "cfo")] + d[("2025Q4", "cfo")],
                               10136e9, delta=2e9)                     # tổng 4 quý = số cả năm 2025
        self.assertFalse(config.CF_CUMULATIVE)

    def test_bank_and_securities(self):
        v = self.by("VCB")
        self.assertAlmostEqual(v[("2026Q3", "net_profit_parent")], 9033302000000, delta=1)
        self.assertIn(("2026Q3", "total_assets"), v)
        self.assertNotIn(("2026Q3", "revenue"), v)                     # ngân hàng không có doanh thu thuần chuẩn
        s = self.by("SSI")
        self.assertAlmostEqual(s[("2026Q3", "net_profit_parent")], 1124923539033, delta=1)
        self.assertAlmostEqual(s[("2026Q3", "equity_total")], 39352489782405, delta=1)


class RealFA(unittest.TestCase):
    def build(self):
        db = mkdb()
        p = FixtureProvider()
        sts = []
        import vninvest.providers as pv
        for r in load("stocks.json")["data"]:
            nm = r.get("companyName") or ""
            sts.append(dict(symbol=r["code"], exchange=r["floor"], name=nm, industry="",
                            sector=pv.guess_sector(nm, ""), type="STOCK"))
        dbm.upsert_stocks(db, sts)
        for s in ("FPT", "VCB", "SSI"):
            dbm.upsert_fin(db, s, p.financials(s))
        dbm.upsert_prices(db, "FPT", p.prices("FPT", "2026-11-01", "2026-12-10"))
        return db

    def test_fpt_scores_with_real_numbers(self):
        db = self.build()
        r = fa.analyze(db, "FPT", price=48300)
        self.assertEqual(r["period"], "2026Q3")
        self.assertEqual(r["sector"], "non")
        self.assertEqual(len(r["ratios"]), 7)
        self.assertIsNotNone(r["pct"])
        cfo = next(x for x in r["ratios"] if x["id"] == 5)["detail"]["cfo"]
        self.assertAlmostEqual(cfo, 5060e9, delta=5e9)                 # 4 quý: 4108 - 2848 + 1702 + 2098 (tỷ)
        # LNST TTM ≈ 2510+2487+2568+2723 = 10.288 nghìn tỷ → P/E ≈ 48.300 / (10.288e12 / 1.8857e9)
        pe = next(x for x in r["ratios"] if x["id"] == 3)
        self.assertIn("P/E", pe["value"])

    def test_bank_and_securities_skip_ratios_4_to_6(self):
        db = self.build()
        for sym, sec in (("VCB", "bank"), ("SSI", "sec")):
            r = fa.analyze(db, sym, price=1000)
            self.assertEqual(r["sector"], sec)
            self.assertEqual(r["period"], "2026Q3")
            na = [x["id"] for x in r["ratios"] if x["status"] == "na"]
            self.assertTrue({4, 5, 6} <= set(na), (sym, na))


class SeedFlow(unittest.TestCase):
    def test_first_run_seeds_with_bulk_then_backfills_liquid_symbols_only(self):
        db = mkdb()

        class P(FixtureProvider):
            def __init__(self):
                self.hist = []

            def prices_by_date(self, date):
                got = super().prices_by_date("2026-12-10")
                return {c: dict(b, date=date) for c, b in got.items()}

            def prices(self, symbol, start, end):
                self.hist.append(symbol)
                return [dict(date="2026-01-02", ref=1, ceil=1, floor=1, open=1, high=1, low=1, close=1000, adj=1.0,
                             volume=1e6, value=1e9, ato_vol=None, atc_vol=None)]

        p = P()
        syms = [r["code"] for r in load("prices_bulk.json")["data"] if r["type"] == "STOCK"]
        jobs.bulk_prices(db, p, syms)
        liquid = {r["symbol"] for r in db.execute("SELECT symbol FROM prices GROUP BY symbol HAVING AVG(value) >= 3e9")}
        self.assertTrue(set(p.hist) >= {"FPT"})                        # FPT thanh khoản cao → có lịch sử
        self.assertLess(len(p.hist), len(syms) + 1)
        self.assertTrue(liquid)


if __name__ == "__main__":
    unittest.main()

"""Kiểm thử phễu toàn sàn, báo cáo, nhập danh mục, tải giá theo ngày, sao lưu, token, lịch sáng/cuối ngày."""
import datetime as dt
import os
import sqlite3
import tempfile
import unittest

from vninvest import config, db as dbm, jobs, portfolio, report, scheduler, screen, signals, web
from vninvest.providers import MockProvider, Provider


def mkdb():
    return dbm.connect(os.path.join(tempfile.mkdtemp(), "t.db"))


def load_demo(db):
    prov = MockProvider()
    end = dt.date.today().isoformat()
    st = prov.list_stocks()
    dbm.upsert_stocks(db, st)
    for s in st:
        dbm.upsert_prices(db, s["symbol"], prov.prices(s["symbol"], "2000-01-01", end))
        dbm.upsert_fin(db, s["symbol"], prov.financials(s["symbol"]))
    dbm.upsert_prices(db, config.INDEX_SYMBOL, prov.prices(config.INDEX_SYMBOL, "2000-01-01", end))
    return prov


class Funnel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = mkdb()
        load_demo(cls.db)
        cls.f, _ = screen.run(cls.db)

    def test_funnel_is_monotonic_and_filters_thin_stocks(self):
        f = self.f
        self.assertEqual(f["universe"], 120)
        self.assertTrue(f["universe"] >= f["with_data"] >= f["liquid"] >= f["ta_pass"] >= f["fa_checked"]
                        >= f["fa_pass"] >= f["buy"])
        self.assertLess(f["liquid"], f["with_data"])          # mã UPCOM mẫu rất ít thanh khoản bị loại
        self.assertGreaterEqual(f["buy"], 1)

    def test_only_ta_candidates_get_signals(self):
        n = self.db.execute("SELECT COUNT(*) c FROM signals").fetchone()["c"]
        self.assertEqual(n, self.f["ta_pass"])                # không lưu tín hiệu cho cả 1.600 mã

    def test_buy_signals_have_levels_and_all_seven_ratios(self):
        d = report.build(self.db)
        self.assertGreaterEqual(len(d["buy"]), 1)
        for it in d["buy"]:
            self.assertEqual(len(it["ratios"]), 7)
            self.assertLess(it["stop"], it["entry"])
            self.assertGreater(it["target1"], it["entry"])
            self.assertGreaterEqual(it["fa_pct"], config.FA["rating_watch"])
            self.assertIn(it["exchange"], config.EXCHANGES)

    def test_report_html_is_static_and_escapes(self):
        self.db.execute("UPDATE stocks SET name='<script>alert(1)</script>' WHERE symbol=?",
                        (report.build(self.db)["buy"][0]["symbol"],))
        page = report.render(report.build(self.db))
        self.assertNotIn("<script", page)                     # không có JavaScript, tên công ty bị escape
        self.assertIn("&lt;script&gt;", page)
        self.assertIn("Khuyến nghị mua", page)
        self.assertIn("viewport", page)


class Import(unittest.TestCase):
    def test_number_formats(self):
        P = portfolio.parse_number
        self.assertEqual(P("1.000"), 1000)
        self.assertEqual(P("1.234.567"), 1234567)
        self.assertEqual(P("1,234.5"), 1234.5)
        self.assertEqual(P("62,3"), 62.3)
        self.assertEqual(P("95500"), 95500)

    def test_parse_positions_variants(self):
        rows, bad = portfolio.parse_positions("FPT 1000 95500\nVNM;500;62,3\nlinh tinh\nHPG, 2.000, 27500")
        self.assertEqual(rows, [("FPT", 1000, 95500), ("VNM", 500, 62300), ("HPG", 2000, 27500)])
        self.assertEqual(bad, ["linh tinh"])
        rows, _ = portfolio.parse_positions("Mã CK\tTổng KL\tGiá vốn\tGiá TT\nFPT\t1.000\t95.500\t100.000")
        self.assertEqual(rows, [("FPT", 1000, 95500)])

    def test_import_replaces_previous_import_only(self):
        db = mkdb()
        portfolio.add_trade(db, "2026-01-02", "AAA", "buy", 100, 10000, fee=0)
        portfolio.import_positions(db, "FPT 1000 95500", capital=500_000_000)
        portfolio.import_positions(db, "VNM 500 62300")
        held = {p["symbol"] for p in portfolio.positions(db)["positions"]}
        self.assertEqual(held, {"AAA", "VNM"})
        with self.assertRaises(ValueError):
            portfolio.import_positions(db, "không có dữ liệu")


class FakeBulk(Provider):
    supports_bulk = True

    def __init__(self, empty=False):
        self.empty, self.calls = empty, []

    def prices_by_date(self, date):
        self.calls.append(date)
        if self.empty:
            return {}
        bar = lambda c: dict(date=date, ref=c, ceil=c * 1.07, floor=c * .93, open=c, high=c, low=c, close=c, adj=1.0,
                             volume=1e6, value=1e6 * c, ato_vol=None, atc_vol=None)
        return {f"S{i:03d}": bar(10000 + i) for i in range(80)} | {"OUT": bar(5)}


class Bulk(unittest.TestCase):
    def test_bulk_fills_only_universe(self):
        db = mkdb()
        prov = FakeBulk()
        n = jobs.bulk_prices(db, prov, [f"S{i:03d}" for i in range(80)], years=0)
        self.assertGreater(n, 0)
        self.assertEqual(db.execute("SELECT COUNT(*) c FROM prices WHERE symbol='OUT'").fetchone()["c"], 0)

    def test_bulk_failure_falls_back_and_is_remembered(self):
        db = mkdb()
        desc, errs = jobs.update_prices(db, FakeBulk(empty=True), [])
        self.assertTrue(errs and "chuyển sang từng mã" in errs[0])
        self.assertEqual(dbm.get_meta(db, "bulk_disabled"), jobs.today().isoformat())


class Intraday(unittest.TestCase):
    def setUp(self):
        self.old = config.OUT_DIR
        config.OUT_DIR = tempfile.mkdtemp()

    def tearDown(self):
        config.OUT_DIR = self.old

    def test_intraday_registered(self):
        self.assertIn("intraday", jobs.JOBS)

    def test_intraday_writes_today_bar_without_fin_sync(self):
        db = mkdb()
        dbm.upsert_stocks(db, [dict(symbol=f"S{i:03d}", exchange="HOSE", name="x", industry="", sector="", type="STOCK") for i in range(80)])
        prov = FakeBulk()
        called = []
        orig = jobs.sync_fin_bulk
        jobs.sync_fin_bulk = lambda *a, **k: called.append(1) or (0, 0, [])
        try:
            jobs.job_intraday(db, prov)
        finally:
            jobs.sync_fin_bulk = orig
        self.assertEqual(prov.calls, [jobs.today().isoformat()])
        self.assertEqual(db.execute("SELECT COUNT(*) c FROM prices WHERE date=? AND symbol LIKE 'S%'", (jobs.today().isoformat(),)).fetchone()["c"], 80)
        self.assertEqual(called, [])                                     # không tải BCTC trong lượt trong phiên
        self.assertTrue(dbm.get_meta(db, "last_intraday_run"))

    def test_intraday_holiday_does_not_fail(self):
        db = mkdb()
        dbm.upsert_stocks(db, [dict(symbol="S000", exchange="HOSE", name="x", industry="", sector="", type="STOCK")])
        self.assertIn(jobs.job_intraday(db, FakeBulk(empty=True)), ("ok", "warn", "error"))

    def test_intraday_with_mock_provider(self):
        db = mkdb()
        load_demo(db)
        self.assertIn(jobs.job_intraday(db, MockProvider()), ("ok", "warn"))


class Ops(unittest.TestCase):
    def test_backup_is_valid_sqlite_and_rotates(self):
        db = mkdb()
        dbm.set_meta(db, "k", "v")
        d = tempfile.mkdtemp()
        for i in range(10):
            open(os.path.join(d, f"vninvest-2020010{i}.db"), "w").close()
        path = dbm.backup(db, d, keep=3)
        self.assertEqual(sqlite3.connect(path).execute("SELECT value FROM meta WHERE key='k'").fetchone()[0], "v")
        self.assertEqual(len([x for x in os.listdir(d) if x.endswith(".db")]), 3)

    def test_token_guard(self):
        config.TOKEN = "bimat"
        try:
            c = web.create_app(mkdb()).test_client()
            self.assertEqual(c.get("/api/status").status_code, 401)
            self.assertEqual(c.get("/api/status?token=sai").status_code, 401)
            self.assertEqual(c.get("/api/status?token=bimat").status_code, 200)
            self.assertEqual(c.get("/api/status").status_code, 200)          # cookie được nhớ
        finally:
            config.TOKEN = ""

    def test_scheduler_morning_vs_eod_and_no_duplicates(self):
        old = config.OUT_DIR
        config.OUT_DIR = tempfile.mkdtemp()
        try:
            db, prov = mkdb(), MockProvider()
            at = lambda h, m=0: dt.datetime(2026, 12, 10, h, m, tzinfo=jobs.VN)      # thứ Năm
            self.assertIn("morning", scheduler.tick(db, at(9), prov))
            self.assertNotIn("morning", scheduler.tick(db, at(9, 5), prov))
            self.assertIn("eod", scheduler.tick(db, at(16), prov))
            self.assertNotIn("eod", scheduler.tick(db, at(16, 5), prov))
            self.assertEqual(scheduler.tick(db, dt.datetime(2026, 12, 12, 9, tzinfo=jobs.VN), prov)
                             .count("morning"), 0)                                   # thứ Bảy: không chạy
            self.assertTrue(os.path.exists(os.path.join(config.OUT_DIR, "bao-cao.html")))
            self.assertTrue(any(x.startswith("vninvest-") for x in os.listdir(os.path.join(config.OUT_DIR, "backup"))))
        finally:
            config.OUT_DIR = old

    def test_expected_session_skips_weekend_and_waits_for_close(self):
        at = lambda d, h, m=0: dt.datetime(2026, 12, d, h, m, tzinfo=jobs.VN)
        self.assertEqual(jobs.expected_session(at(10, 9)), "2026-12-09")      # Thứ Năm sáng: phiên hôm qua
        self.assertEqual(jobs.expected_session(at(10, 16)), "2026-12-10")     # sau 15:30: phiên hôm nay
        self.assertEqual(jobs.expected_session(at(12, 10)), "2026-12-11")     # Thứ Bảy: về Thứ Sáu


if __name__ == "__main__":
    unittest.main()

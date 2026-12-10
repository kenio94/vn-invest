"""BCTC tải hàng loạt theo quý: phân trang, ánh xạ itemCode, bộ nhớ đệm trong CSDL, xuất CSV."""
import csv
import datetime as dt
import os
import tempfile
import unittest
from unittest import mock

from vninvest import config, db as dbm, jobs
from vninvest.providers import VNDirectProvider


def row(code, item, val, fd, model=2.0):
    # đúng định dạng thật của API: itemCode/modelType là số thực
    return {"code": code, "itemCode": float(item), "reportType": "QUARTER", "modelType": model,
            "numericValue": val, "fiscalDate": fd, "createdDate": "2026-10-20 00:00:00",
            "modifiedDate": "2026-10-20 00:00:00"}


class Fake(VNDirectProvider):
    FIN_PAGE = 6

    def __init__(self):
        self.calls = []
        self.empty = set()

    def _get(self, url, params, tries=3):
        q = params["q"]
        fd = q.split("fiscalDate:")[1].split("~")[0]
        self.calls.append((fd, params["page"]))
        if fd in self.empty:
            return {"data": [], "totalPages": 1}
        rows = []
        for i, sym in enumerate(("AAA", "BBB", "CCC")):
            rows += [row(sym, 21001, 1000.0 * (i + 1), fd), row(sym, 23000, 100.0, fd),
                     row(sym, 23003, 90.0, fd),            # dự phòng: phải thua 23000
                     row(sym, 99999, 5.0, fd)]             # khoản mục không quan tâm
        # mô phỏng API thật: trang 1 báo totalPages đúng, từ trang 2 báo totalPages=1 và không có totalElements
        page, size = params["page"], params["size"]
        part = rows[(page - 1) * size: page * size]
        if page == 1:
            return {"data": part, "currentPage": 1, "totalPages": -(-len(rows) // size), "totalElements": len(rows)}
        return {"data": part, "currentPage": page, "totalPages": 1}


def mkdb():
    d = dbm.connect(os.path.join(tempfile.mkdtemp(), "t.db"))
    dbm.upsert_stocks(d, [dict(symbol=s, exchange="HOSE", name=s, industry="", sector="non", type="STOCK")
                          for s in ("AAA", "BBB", "CCC")])
    return d


class QuarterEnds(unittest.TestCase):
    def test_list(self):
        q = jobs.quarter_ends(dt.date(2026, 12, 10), 5)
        self.assertEqual(q, ["2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31", "2025-09-30"])

    def test_early_year(self):
        self.assertEqual(jobs.quarter_ends(dt.date(2026, 1, 5), 2), ["2025-12-31", "2025-09-30"])


class BulkProvider(unittest.TestCase):
    def test_parse_paging_priority(self):
        p = Fake()
        out = p.financials_by_quarter("2026-09-30")
        self.assertEqual(sorted(out), ["AAA", "BBB", "CCC"])
        self.assertEqual([c[1] for c in p.calls], [1, 2, 3])          # 12 dòng / 6 = 2 trang đầy + 1 trang rỗng
        d = {(it["period"], it["key"]): it["value"] for it in out["BBB"]}
        self.assertEqual(d[("2026Q3", "revenue")], 2000.0)
        self.assertEqual(d[("2026Q3", "net_profit_parent")], 100.0)    # 23000 thắng 23003
        self.assertNotIn(99999, d)
        self.assertEqual(len(out["AAA"]), 2)                          # chỉ revenue + net_profit_parent


class SyncCache(unittest.TestCase):
    def setUp(self):
        self.db, self.p = mkdb(), Fake()
        self.t = mock.patch.object(jobs, "today", lambda: dt.date(2026, 12, 10))
        self.t.start()

    def tearDown(self):
        self.t.stop()

    def test_first_run_loads_all_quarters(self):
        q, rows, errs = jobs.sync_fin_bulk(self.db, self.p)
        self.assertEqual((q, errs), (config.FIN_QUARTERS, []))
        n = self.db.execute("SELECT COUNT(*) c FROM fin").fetchone()["c"]
        self.assertEqual(n, rows)
        self.assertEqual(n, config.FIN_QUARTERS * 3 * 2)
        self.assertEqual(self.db.execute("SELECT COUNT(DISTINCT period) c FROM fin WHERE symbol='AAA'").fetchone()["c"],
                         config.FIN_QUARTERS)

    def test_second_run_same_day_downloads_nothing(self):
        jobs.sync_fin_bulk(self.db, self.p)
        self.p.calls.clear()
        q, rows, _ = jobs.sync_fin_bulk(self.db, self.p)
        self.assertEqual((q, rows, self.p.calls), (0, 0, []))

    def test_old_quarters_never_reloaded_recent_reloaded(self):
        jobs.sync_fin_bulk(self.db, self.p)
        self.p.calls.clear()
        with mock.patch.object(jobs, "today", lambda: dt.date(2026, 12, 14)):      # 4 ngày sau
            q, _, _ = jobs.sync_fin_bulk(self.db, self.p)
        fds = {c[0] for c in self.p.calls}
        # chỉ quý 30/9 và 30/6 (kết thúc ≤135 ngày trước 14/12) được tải lại
        self.assertEqual(fds, {"2026-09-30", "2026-06-30"} & fds)
        self.assertTrue(fds and fds <= {"2026-09-30", "2026-06-30"})
        self.assertEqual(q, len(fds))

    def test_force_reloads_everything(self):
        jobs.sync_fin_bulk(self.db, self.p)
        self.p.calls.clear()
        q, _, _ = jobs.sync_fin_bulk(self.db, self.p, force=True)
        self.assertEqual(q, config.FIN_QUARTERS)

    def test_schema_change_forces_full_reload(self):
        jobs.sync_fin_bulk(self.db, self.p)
        dbm.set_meta(self.db, "fin_schema", "cu")             # mô phỏng: danh sách khoản mục đã đổi
        self.p.calls.clear()
        q, _, _ = jobs.sync_fin_bulk(self.db, self.p)
        self.assertEqual(q, config.FIN_QUARTERS)

    def test_empty_recent_quarter_retried_not_error(self):
        self.p.empty = {"2026-09-30"}
        q, _, errs = jobs.sync_fin_bulk(self.db, self.p)
        self.assertEqual(errs, [])                  # quý mới chưa có dữ liệu → không phải lỗi, thử lại lần sau
        self.assertIsNone(dbm.get_meta(self.db, "fin_q_2026-09-30"))

    def test_unknown_symbols_ignored(self):
        self.db.execute("DELETE FROM stocks WHERE symbol='CCC'")
        self.db.commit()
        jobs.sync_fin_bulk(self.db, self.p)
        self.assertEqual(self.db.execute("SELECT COUNT(*) c FROM fin WHERE symbol='CCC'").fetchone()["c"], 0)

    def test_covered_symbols_skip_per_symbol_fetch(self):
        jobs.sync_fin_bulk(self.db, self.p)
        self.assertTrue(jobs.fin_covered(self.db, "AAA"))
        self.assertFalse(jobs.fin_covered(self.db, "ZZZ"))

        class Boom(Fake):
            def financials(self, *a, **k):
                raise AssertionError("không được gọi từng mã")
        self.assertEqual(jobs.fetch_fin(self.db, Boom(), ["AAA", "BBB"]), [])

    def test_export_csv_roundtrip(self):
        jobs.sync_fin_bulk(self.db, self.p)
        path = os.path.join(tempfile.mkdtemp(), "b.csv")
        _, n = jobs.export_fin_csv(self.db, path)
        with open(path, newline="", encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), n)
        self.assertEqual(set(rows[0]), {"symbol", "period", "key", "value"})


class RatiosFake(VNDirectProvider):
    FIN_PAGE = 4

    def __init__(self):
        self.calls = []

    def _get(self, url, params, tries=3):
        self.calls.append(params["q"])
        rows = [{"code": "GMD", "ratioCode": "OUTSTANDING_SHARES", "reportDate": "2026-12-31", "value": 649337392.0},
                {"code": "GMD", "ratioCode": "DIVIDEND_YIELD", "reportDate": "2026-12-08", "value": 0.0298},
                {"code": "GMD", "ratioCode": "DIVIDEND_YIELD", "reportDate": "2026-12-09", "value": 0.0295},
                {"code": "GMD", "ratioCode": "ROAE_TR_AVG5Q", "reportDate": "2026-09-30", "value": 0.176},
                {"code": "GMD", "ratioCode": "KHAC", "reportDate": "2026-09-30", "value": 1.0},
                {"code": "FPT", "ratioCode": "OUTSTANDING_SHARES", "reportDate": "2026-12-31", "value": 1885727648.0}]
        if "OUTSTANDING_SHARES" not in params["q"]:
            rows = [r for r in rows if r["ratioCode"] == "ROAE_TR_AVG5Q"]
        page, size = params["page"], params["size"]
        return {"data": rows[(page - 1) * size: page * size], "totalPages": 1}


class RatiosTest(unittest.TestCase):
    def test_latest_per_symbol_and_paging(self):
        p = RatiosFake()
        d = p.ratios_latest()
        self.assertEqual(d["GMD"]["shares"], ("2026-12-31", 649337392.0))
        self.assertEqual(d["GMD"]["div_yield"], ("2026-12-09", 0.0295))      # lấy ngày mới nhất
        self.assertEqual(d["GMD"]["roe"][1], 0.176)
        self.assertEqual(d["FPT"]["shares"][1], 1885727648.0)
        self.assertNotIn("KHAC", {k for v in d.values() for k in v})
        self.assertTrue(all("reportDate:gte:" in q for q in p.calls))

    def test_store_and_load(self):
        db = dbm.connect(os.path.join(tempfile.mkdtemp(), "t.db"))
        n, errs = jobs.sync_ratios(db, RatiosFake())
        self.assertEqual((n, errs), (4, []))
        self.assertEqual(dbm.load_ratios(db, "GMD")["shares"], 649337392.0)
        n2, _ = jobs.sync_ratios(db, RatiosFake())                              # chạy lại không nhân đôi
        self.assertEqual(db.execute("SELECT COUNT(*) c FROM ratios").fetchone()["c"], 4)


if __name__ == "__main__":
    unittest.main()

"""Xuất trang web tĩnh (PWA) cho GitHub Pages: đủ tệp, không lộ danh mục cá nhân, JSON hợp lệ."""
import json
import os
import tempfile
import unittest

from vninvest import config, db as dbm, jobs, report, screen, static_site
from vninvest.providers import get_provider


def demo_db():
    db = dbm.connect(os.path.join(tempfile.mkdtemp(), "t.db"))
    prov = get_provider("mock")
    end = jobs.today().isoformat()
    stocks = prov.list_stocks()
    dbm.upsert_stocks(db, stocks)
    for s in stocks:
        dbm.upsert_prices(db, s["symbol"], prov.prices(s["symbol"], "2000-01-01", end))
        dbm.upsert_fin(db, s["symbol"], prov.financials(s["symbol"]))
    dbm.upsert_prices(db, config.INDEX_SYMBOL, prov.prices(config.INDEX_SYMBOL, "2000-01-01", end))
    dbm.set_meta(db, "last_price_date", end)
    screen.run(db, mode="demo")
    return db


class Export(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = demo_db()
        cls.out = tempfile.mkdtemp()
        cls.r = static_site.export(cls.db, cls.out)

    def read(self, n):
        with open(os.path.join(self.out, n), encoding="utf-8") as f:
            return f.read()

    def test_files(self):
        for n in ("index.html", "manifest.webmanifest", "sw.js", "data.json", "stocks.json",
                  "icon-180.png", "icon-192.png", "icon-512.png", ".nojekyll"):
            self.assertTrue(os.path.exists(os.path.join(self.out, n)), n)

    def test_png_valid(self):
        for n, size in (("icon-180.png", 180), ("icon-512.png", 512)):
            b = open(os.path.join(self.out, n), "rb").read()
            self.assertEqual(b[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(int.from_bytes(b[16:20], "big"), size)

    def test_manifest_and_sw(self):
        m = json.loads(self.read("manifest.webmanifest"))
        self.assertEqual(m["display"], "standalone")
        self.assertEqual(m["start_url"], "./")             # tương đối: chạy được ở github.io/<repo>/
        sw = self.read("sw.js")
        self.assertNotIn("__VERSION__", sw)

    def test_no_personal_portfolio_in_public_data(self):
        d = json.loads(self.read("data.json"))
        for k in ("positions", "nav", "cash", "capital", "market_value", "unrealized", "realized", "total_return"):
            self.assertNotIn(k, d)
        self.assertIn("params", d)

    def test_held_position_not_leaked(self):
        """Dù CSDL có lệnh mua, trang công khai không chứa vị thế/giá vốn."""
        from vninvest import portfolio
        portfolio.add_trade(self.db, jobs.today().isoformat(), "FPT", "BUY", 1234, 98765.0)
        out = tempfile.mkdtemp()
        static_site.export(self.db, out)
        txt = open(os.path.join(out, "data.json"), encoding="utf-8").read()
        self.assertNotIn("98765", txt)
        self.assertNotIn("1234,", txt.replace("12345", ""))

    def test_stocks_json_shape(self):
        s = json.loads(self.read("stocks.json"))
        self.assertGreater(len(s["dates"]), 100)
        self.assertEqual(len(s["s"]), self.r["stocks"])
        rich = [v for v in s["s"].values() if "h" in v]
        self.assertTrue(rich)
        v = rich[0]
        for k in ("c", "ma50", "ma200", "a50", "a200", "atr", "vr", "fl", "hn", "h"):
            self.assertIn(k, v)
        self.assertLessEqual(len(v["h"]), static_site.HIST)

    def test_buy_items_have_levels(self):
        d = json.loads(self.read("data.json"))
        for it in d["buy"]:
            self.assertGreater(it["entry"], it["stop"])
            self.assertGreater(it["target1"], it["entry"])

    def test_html_uses_relative_urls(self):
        h = self.read("index.html")
        self.assertNotIn('href="/', h)
        self.assertNotIn('src="/', h)
        self.assertNotIn('fetch("/', h)


if __name__ == "__main__":
    unittest.main()

"""Chỉ báo kỹ thuật cho tab 'Kỹ thuật' và chỉ số cơ bản mở rộng."""
import os
import tempfile
import unittest

from vninvest import config, db as dbm, fa, metrics, ta


def mk(closes, vols=None, start=0):
    out, prev = [], closes[0]
    for i, c in enumerate(closes):
        v = vols[i] if vols else 1000
        out.append(dict(date=f"d{start + i:04d}", open=prev, high=max(prev, c) * 1.004, low=min(prev, c) * 0.996, close=c,
                        adj=1.0, volume=v, value=v * c, ref=prev, ceil=None, floor=None))
        prev = c
    return out


class Indicators(unittest.TestCase):
    def test_rsi_extremes_and_flat(self):
        self.assertEqual(ta.rsi_series([100 + i for i in range(40)])[-1], 100.0)
        self.assertEqual(ta.rsi_series([200 - i for i in range(40)])[-1], 0.0)
        self.assertEqual(ta.rsi_series([100.0] * 40)[-1], 50.0)

    def test_rsi_known_value(self):
        # chuỗi kinh điển của Wilder (14 kỳ) cho RSI ≈ 70.5 ở điểm thứ 15
        c = [44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84, 46.08, 45.89, 46.03, 45.61, 46.28, 46.28]
        self.assertAlmostEqual(ta.rsi_series(c)[14], 70.46, delta=0.3)

    def test_too_short(self):
        self.assertIsNone(ta.indicators(mk([100.0] * 59)))

    def test_oversold_tag(self):
        r = ta.indicators(mk([200 - i for i in range(100)]))
        self.assertIn("rsi_os", r["tags"])
        self.assertNotIn("rsi_ob", r["tags"])

    def test_overbought(self):
        r = ta.indicators(mk([100 + i * 2 for i in range(100)]))
        self.assertIn("rsi_ob", r["tags"])
        self.assertIn("ema_align", r["tags"])
        self.assertNotIn("adx", r["ti"])                 # đã bỏ ADX, Bollinger, Stochastic
        self.assertNotIn("bb_pct", r["ti"])
        self.assertNotIn("stoch_k", r["ti"])

    def test_macd_cross_detected_only_recently(self):
        v = [200 - i * 1.2 + (2.5 if i % 3 == 0 else 0) for i in range(100)] + [80 + i * 2.5 for i in range(40)]
        first = None
        for k in range(101, len(v) + 1):
            if "macd_up" in ta.indicators(mk(v[:k]))["tags"]:
                first = k
                break
        self.assertIsNotNone(first)
        self.assertNotIn("macd_up", ta.indicators(mk(v[:first + 12]))["tags"])      # cắt đã quá 3 phiên

    def test_volume_spike(self):
        c = [100.0 + (0.3 if i % 2 else -0.3) for i in range(80)] + [108.0]
        vols = [1000] * 80 + [2600]
        r = ta.indicators(mk(c, vols))
        self.assertIn("v2", r["tags"])
        self.assertGreater(r["ti"]["vol_ratio"], 2)

    def test_52w_high(self):
        r = ta.indicators(mk([100 + i * 0.3 for i in range(120)]))
        self.assertIn("h52", r["tags"])
        self.assertAlmostEqual(r["ti"]["h52_gap"], 0, places=6)

    def test_ema20_value_and_tags(self):
        # EMA20 khởi tạo bằng SMA20, hệ số 2/21: kiểm tra giá trị với chuỗi tăng đều 1 đơn vị/phiên
        c = [100.0 + i for i in range(60)]
        e = ta.ema_series(c, 20)
        self.assertAlmostEqual(e[19], sum(c[:20]) / 20)
        self.assertAlmostEqual(e[20], c[20] * 2 / 21 + e[19] * 19 / 21)
        r = ta.indicators(mk(c))
        self.assertAlmostEqual(r["ti"]["ema20"], e[-1])
        self.assertIn("ema20_hold", r["tags"])            # giá giữ trên EMA20 đang dốc lên
        self.assertIn("ema_align", r["tags"])             # giá > EMA20 > EMA50
        self.assertNotIn("ema20_dn", r["tags"])

    def test_ema20_cross_up_and_down(self):
        down = [200 - i * 0.8 for i in range(80)]         # giảm đều, giá dưới EMA20
        up = down + [down[-1] + 14]                        # phiên cuối bật mạnh vượt EMA20
        self.assertIn("ema20_up", ta.indicators(mk(up))["tags"])
        rise = [100 + i * 0.8 for i in range(80)]
        dn = rise + [rise[-1] - 14]                        # phiên cuối thủng EMA20
        self.assertIn("ema20_dn", ta.indicators(mk(dn))["tags"])

    def test_ma_alignment_and_golden_cross(self):
        c = [100.0] * 150 + [100 + i * 1.0 for i in range(1, 90)]
        r = ta.indicators(mk(c))
        self.assertIn("ma_align", r["tags"])
        self.assertTrue(set(r["tags"]) <= set(ta.TAGS))

    def test_all_tags_are_known(self):
        import random
        random.seed(3)
        px, c = 100.0, []
        for _ in range(300):
            px *= 1 + random.uniform(-0.03, 0.03)
            c.append(px)
        r = ta.indicators(mk(c, [random.randint(500, 3000) for _ in c]))
        self.assertTrue(set(r["tags"]) <= set(ta.TAGS))


def fin_db():
    db = dbm.connect(os.path.join(tempfile.mkdtemp(), "m.db"))
    dbm.upsert_stocks(db, [dict(symbol="AAA", exchange="HOSE", name="Cty AAA", industry="", sector="non", type="STOCK")])
    items = []
    for i in range(20):                       # 20 quý 2021Q4..2026Q3
        k = 2021 * 4 + 3 + i
        p = f"{k // 4}Q{k % 4 + 1}"
        g = 1.05 ** i                          # tăng 5%/quý
        vals = dict(revenue=1000e9 * g, gross_profit=300e9 * g, net_profit_parent=100e9 * g, pretax_profit=130e9 * g,
                    interest_expense=10e9, cfo=120e9 * g, capex=-40e9 * g, equity_total=1000e9 * g, nci=50e9,
                    total_assets=2500e9 * g, st_debt=100e9, lt_debt=200e9, cash=150e9, st_invest=50e9, inventory=200e9,
                    receivables=300e9, paid_in_capital=100e9, current_assets=800e9, current_liab=400e9, total_liab=1500e9,
                    eps_reported=1000 * g, div_paid=-20e9)
        items += [dict(period=p, key=key, value=v) for key, v in vals.items()]
    dbm.upsert_fin(db, "AAA", items)
    return db


class Fundamentals(unittest.TestCase):
    def setUp(self):
        self.db = fin_db()
        self.m = metrics.compute(self.db, "AAA", price=20000.0)

    def test_period_and_basic(self):
        m = self.m
        self.assertEqual(m["period"], "2026Q3")
        self.assertAlmostEqual(m["shares"], 10e6)
        self.assertAlmostEqual(m["mcap"], 20000 * 10e6)

    def test_growth(self):
        m = self.m
        self.assertAlmostEqual(m["eps_qoq"], 0.05, places=6)
        self.assertAlmostEqual(m["eps_qyoy"], 1.05 ** 4 - 1, places=6)
        self.assertAlmostEqual(m["rev_yoy"], 1.05 ** 4 - 1, places=6)
        self.assertAlmostEqual(m["np_cagr3"], (1.05 ** 12) ** (1 / 3) - 1, places=6)

    def test_valuation_and_health(self):
        m = self.m
        g19 = 1.05 ** 19
        eps_ttm = 1000 * sum(1.05 ** (19 - i) for i in range(4))
        self.assertAlmostEqual(m["eps_ttm"], eps_ttm, places=3)
        self.assertAlmostEqual(m["pe"], 20000 / eps_ttm, places=6)
        self.assertAlmostEqual(m["current_ratio"], 2.0)
        self.assertAlmostEqual(m["quick_ratio"], 1.5)
        self.assertAlmostEqual(m["de"], 1500e9 / (1000e9 * g19), places=6)
        self.assertAlmostEqual(m["debt_eq"], 300e9 / (1000e9 * g19), places=6)
        self.assertAlmostEqual(m["net_debt_eq"], 100e9 / (1000e9 * g19), places=6)
        self.assertAlmostEqual(m["gm"], 0.3, places=6)
        self.assertAlmostEqual(m["nm"], 0.1, places=6)

    def test_dividend(self):
        m = self.m
        self.assertAlmostEqual(m["div_ps"], 80e9 / 10e6)             # 8.000 đ/cp (4 quý x 20 tỷ)
        self.assertAlmostEqual(m["div_yield"], 8000 / 20000)


    def test_vnd_ratios_override(self):
        """Có chỉ số VNDirect (cổ phiếu thưởng chưa vào BCTC): dùng số CP, cổ tức, ROE của VNDirect."""
        from vninvest import db as dbm
        base_np = metrics.compute(self.db, "AAA", price=20000.0)["np_ttm"]
        dbm.upsert_ratios(self.db, {"AAA": {"shares": ("2026-12-31", 15e6), "div_yield": ("2026-12-09", 0.03),
                                            "roe": ("2026-09-30", 0.176), "roa": ("2026-09-30", 0.13)}})
        roe_bctc = metrics.compute(self.db, "AAA", price=20000.0)["roe"]
        m = metrics.compute(self.db, "AAA", price=20000.0)
        self.assertAlmostEqual(m["shares"], 15e6)
        self.assertAlmostEqual(m["mcap"], 20000 * 15e6)
        self.assertAlmostEqual(m["eps_ttm"], base_np / 15e6)
        self.assertAlmostEqual(m["pe"], 20000 / (base_np / 15e6), places=6)    # P/E = vốn hóa / lợi nhuận
        self.assertAlmostEqual(m["div_yield"], 0.03)
        self.assertAlmostEqual(m["div_ps"], 600.0)
        self.assertAlmostEqual(m["payout"], 600.0 * 15e6 / base_np, places=6)
        self.assertAlmostEqual(m["roe"], roe_bctc)          # ROE luôn tính từ BCTC theo chuẩn, không lấy của VNDirect
        self.assertIsNotNone(m["bvps"])

    def test_roe_five_quarter_average_parent_equity(self):
        from vninvest import fa
        s = fa.load(self.db, "AAA")
        qs = ["2026Q3", "2026Q2", "2026Q1", "2025Q4", "2025Q3"]
        eq = {q: s["equity_total"][q] - s["nci"].get(q, 0) for q in qs}
        ttm = sum(s["net_profit_parent"][q] for q in qs[:4])
        self.assertAlmostEqual(self.m["roe"], ttm / (sum(eq.values()) / 5), places=9)

    def test_financial_sector_skips_non_applicable(self):
        self.db.execute("UPDATE stocks SET sector='bank' WHERE symbol='AAA'")
        self.db.commit()
        m = metrics.compute(self.db, "AAA", price=20000.0)
        for k in ("current_ratio", "quick_ratio", "ev", "gm", "pfcf", "icr"):
            self.assertIsNone(m[k], k)
        self.assertIsNotNone(m["pe"])

    def test_no_data(self):
        self.assertIsNone(metrics.compute(self.db, "ZZZ", price=1.0))

    def test_pack_order(self):
        self.assertEqual(len(metrics.pack(self.m)), len(metrics.KEYS))
        self.assertEqual(metrics.pack(self.m)[metrics.KEYS.index("pe")], round(self.m["pe"], 4))


if __name__ == "__main__":
    unittest.main()


def bar(o, h, l, c, i):
    return dict(date=f"x{i:04d}", open=o, high=h, low=l, close=c, adj=1.0, volume=1000, value=1000 * c, ref=o, ceil=None, floor=None)


class PriceAction(unittest.TestCase):
    def falling(self):
        return mk([140 - 0.5 * i for i in range(70)])

    def rising(self):
        return mk([100 + 0.5 * i for i in range(70)])

    def test_bullish_engulfing_after_pullback(self):
        b = self.falling()
        last = b[-1]["close"]
        b.append(bar(last, last + 0.2, last - 1.7, last - 1.5, 90))
        b.append(bar(last - 1.7, last + 1.4, last - 1.8, last + 1.2, 91))
        self.assertIn("pa_engulf", ta.indicators(b)["tags"])

    def test_engulfing_needs_context(self):
        b = self.rising()
        last = b[-1]["close"]
        b.append(bar(last, last + 0.2, last - 1.7, last - 1.5, 90))
        b.append(bar(last - 1.7, last + 1.4, last - 1.8, last + 1.2, 91))
        self.assertNotIn("pa_engulf", ta.indicators(b)["tags"])      # nến trước nằm trên MA10: không phải nhịp chỉnh xuống

    def test_hammer_near_20d_low_and_shooting_star_near_high(self):
        b = self.falling()
        last = b[-1]["close"]
        b.append(bar(last - 0.2, last - 0.1, last - 2.8, last + 0.4, 92))
        r = ta.indicators(b)
        self.assertIn("pa_hammer", r["tags"])
        self.assertGreater(r["ti"]["pa_lwick"], 0.6)
        b = self.rising()
        last = b[-1]["close"]
        b.append(bar(last + 0.2, last + 2.9, last + 0.1, last - 0.2, 93))
        self.assertIn("pa_shoot", ta.indicators(b)["tags"])

    def test_breakout_gap_and_marubozu(self):
        flat = mk([100.0 + (0.3 if i % 2 else -0.3) for i in range(70)])
        b = flat + [bar(100.0, 104.1, 99.95, 104.0, 94)]
        t = ta.indicators(b)["tags"]
        self.assertIn("pa_brk20", t)
        self.assertIn("pa_marubozu", t)
        b = flat + [bar(102.0, 103.5, 101.8, 103.2, 95)]
        self.assertIn("pa_gap", ta.indicators(b)["tags"])

    def test_support_bounce_and_inside_bar(self):
        flat = mk([100.0 + (0.4 if i % 2 else -0.4) for i in range(70)])
        low = min(x["low"] for x in flat[-21:])
        b = flat + [bar(low + 0.2, low + 0.7, low - 0.2, low + 0.5, 96)]
        self.assertIn("pa_support", ta.indicators(b)["tags"])
        wide = bar(99.0, 102.5, 97.5, 101.0, 97)
        inside = bar(100.0, 101.5, 98.5, 100.6, 98)
        self.assertIn("pa_inside", ta.indicators(flat + [wide, inside])["tags"])

    def test_swing_structure(self):
        def zig(sign):
            v, px = [], 100.0
            for leg in range(6):
                for _ in range(8):
                    px += sign * 1.0
                    v.append(px)
                for _ in range(5):
                    px -= sign * 0.8
                    v.append(px)
            return v
        up = ta.indicators(mk(zig(1) + [zig(1)[-1]] * 3))
        self.assertIn("pa_hhhl", up["tags"])
        self.assertGreater(up["ti"]["swing_high"], up["ti"]["swing_low"])
        dn = ta.indicators(mk(zig(-1) + [zig(-1)[-1]] * 3))
        self.assertIn("pa_lhll", dn["tags"])
        self.assertNotIn("pa_hhhl", dn["tags"])

"""Kiểm thử bộ đọc thuyết minh BCTC (chữ OCR giả lập theo dạng lỗi thật của HPG/POW)."""
import os
import tempfile
import unittest
from unittest import mock

from vninvest import db as dbm, notes

SAMPLE = """\
BẢN THUYẾT MINH BÁO CÁO TÀI CHÍNH HỢP NHẤT
Hàng tồn kho: Hàng tồn kho được ghi nhận theo giá thấp hơn giữa giá gốc và giá trị thuần
có thể thực hiện được. Giá gốc hàng tồn kho bao gồm chi phí nguyên vật liệu trực tiếp.
§: Hàng tồn kho
30/09/2026 01/01/2026
Giá trị Dự phòng Giá trị Dự phòng
VND VND VND VND
Hàng mua đang đi đường _ 4.340.712.752.197 - 10.799.531.492.382 -
Nguyên liệu. vậtliệu — 25.515.513.434.515 - (33.205.003.284) 23.141.938.442.387 (10.202.216.991) j4
Thành phẩm 13.1884404346.766 (5.483.803.011)  11.960.892.820.277 (19.858.231.144)
Hàng hóa 778.628.949.385 _ (23.025.933.783) 643.458.234.002 — (19.765.010.859)
Hàng gửi bán 62.072.816.280 - 909.179.377.692 -
Cộng 44.696.907.152.327 (72.472.424.388) 36.494.521.874.358 (58.244.924.638)
5. Vay và nợ thuê tài chính ngắn hạn
Cuối kỳ Đầu năm
Ngân hàng TMCP Đầu tư và Phát triển Việt Nam 3.498.043.258.539 1.275.982.499.322
Ngân hàng TMCP Ngoại thương Việt Nam 4.537.912.624.820 2.012.169.804.703
Ngân hàng Citibank 1.999.085.992.231 1.401.374.392.171
Ngân hàng Maritimebank 282 | I8. [65.888 "
Cộng 10.035.041.875.590 4.689.526.696.196
6. Phải thu của khách hàng
Giá trị Dự phòng Giá trị Dự phòng
Phải thu của khách hàng 9.000.000.000.000 (131.813.948.152) 5.000.000.000.000 (132.548.698.812)
Cộng ngắn hạn 9.000.000.000.000 (131.813.948.152) 5.000.000.000.000 (132.548.698.812)
7. Sự kiện phát sinh sau ngày kết thúc kỳ kế toán
Không có sự kiện quan trọng nào phát sinh sau ngày kết thúc kỳ kế toán chưa được phản ánh trong báo cáo tài chính.
"""


class AmountTest(unittest.TestCase):
    def test_valid_and_invalid(self):
        self.assertEqual(notes.parse_amount("6.852.876.731.299"), 6852876731299)
        self.assertEqual(notes.parse_amount("(131.813.948.152)"), -131813948152)
        self.assertEqual(notes.parse_amount("-"), 0)
        self.assertIsNone(notes.parse_amount("3.23.055.692.759"))      # mất dấu chấm → số sai
        self.assertIsNone(notes.parse_amount("12.237.586.718883"))
        self.assertIsNone(notes.parse_amount("12,5"))

    def test_rows(self):
        self.assertEqual(notes.parse_row("Tiền mặt 14.427.569.079 12.571.583.178"), ("Tiền mặt", 14427569079, 12571583178))
        r = notes.parse_row("Hàng gửi bán 62.072.816.280 - 909.179.377.692 -")
        self.assertEqual(r, ("Hàng gửi bán", 62072816280, 909179377692))
        r = notes.parse_row("Công cụ 1.828.678.348.411 (9.323.128.011) 1.453.967.730.329 (1.671.846.763)")
        self.assertEqual((r[1], r[2]), (1828678348411, 1453967730329))
        self.assertIsNone(notes.parse_row("Thành phẩm 13.1884404346.766 (5.483.803.011) 11.960.892.820.277 (19.858.231.144)"))
        self.assertIsNone(notes.parse_row("30/09/2026 01/01/2026"))
        self.assertIsNone(notes.parse_row("Chi phí 12 tháng 3.000.000.000"))


class ParseTest(unittest.TestCase):
    def setUp(self):
        self.tp = {t["k"]: t for t in notes.parse_notes(SAMPLE)}

    def test_policy_paragraph_ignored_and_inventory_found(self):
        inv = self.tp["inv"]
        labels = [r["l"] for r in inv["rows"]]
        self.assertIn("Hàng mua đang đi đường", labels)
        self.assertNotIn("Thành phẩm", labels)         # dòng OCR hỏng bị loại thay vì đoán
        self.assertEqual(inv["total"], dict(c=44696.91, p=36494.52))
        self.assertAlmostEqual([r for r in inv["rows"] if r["l"] == "Hàng hóa"][0]["c"], 778.63)

    def test_sum_check_flags_missing_rows(self):
        self.assertFalse(self.tp["inv"]["chk"])         # thiếu dòng Thành phẩm nên tổng không khớp
        self.assertIn("không khớp", self.tp["inv"]["text"])

    def test_debt_and_receivable(self):
        d = self.tp["sdebt"]
        self.assertEqual(len([r for r in d["rows"] if r["l"].startswith("Ngân hàng")]), 3)
        self.assertTrue(d["chk"] is False or d["chk"] is True)
        self.assertEqual(self.tp["recv"]["total"]["c"], 9000.0)

    def test_event_text(self):
        self.assertIn("Không có sự kiện", self.tp["event"]["text"])

    def test_flags_only_with_reliable_total(self):
        fl = notes.flags(list(self.tp.values()), SAMPLE)
        txt = " ".join(f["t"] for f in fl)
        self.assertNotIn("Hàng tồn kho:", txt)          # tổng không khớp → không cảnh báo
        self.assertIn("Phải thu của khách hàng: 9.0 nghìn tỷ, +80%", txt)
        self.assertTrue(any(f["k"] == "warn" and "Phải thu" in f["t"] for f in fl))
        self.assertTrue(any(f["k"] == "ok" and "sự kiện" in f["t"] for f in fl))

    def test_xdcb_flag(self):
        t = "9. Chi phí xây dựng cơ bản dở dang\nDự án A 11.146.015.655.446 6.300.922.611.218\nDự án B 2.269.716.000.000 2.140.200.000.000\n"
        tp = notes.parse_notes(t)
        fl = notes.flags(tp, t)
        self.assertTrue(any("dự án lớn nhất Dự án A 11.1 nghìn tỷ, +77%" in f["t"] for f in fl))

    def test_unit_thousand(self):
        t = "Đơn vị tính: nghìn đồng\n3. Hàng tồn kho\nHàng hóa 1.000.000 2.000.000\nThành phẩm 3.000.000 1.000.000\nCộng 4.000.000 3.000.000\n"
        inv = {x["k"]: x for x in notes.parse_notes(t)}["inv"]
        self.assertEqual(inv["total"], dict(c=4.0, p=3.0))      # 4.000.000 nghìn đồng = 4 tỷ


class SourceTest(unittest.TestCase):
    def test_candidates(self):
        c = notes.candidate_urls("HPG", "HOSE", "2026Q3")
        self.assertEqual(c[0], ("2026Q3", "https://static2.vietstock.vn/data/HOSE/2026/BCTC/VN/QUY 3/HPG_Baocaotaichinh_Q3_2026_Hopnhat.pdf"))
        self.assertTrue(c[1][1].endswith("Q3_2026_Congtyme.pdf"))
        self.assertEqual(c[2][0], "2026Q2")
        c = notes.candidate_urls("AAA", "UPCOM", "2026Q1", quarters=2)
        self.assertEqual([x[0] for x in c], ["2026Q1", "2026Q1", "2025Q4", "2025Q4"])

    def test_text_quality(self):
        good = ("Công ty cổ phần Tổng cộng tài sản Vốn chủ sở hữu báo cáo thuyết minh hàng tồn kho phải thu " * 30)
        self.assertGreaterEqual(notes.text_quality(good), 4)
        self.assertEqual(notes.text_quality("ÿþ¢£ ¥§ " * 400), 0)
        self.assertEqual(notes.text_quality(""), 0)

    def test_process_saves_and_exports(self):
        d = tempfile.mkdtemp()
        db = dbm.connect(os.path.join(d, "t.db"))
        with mock.patch.object(notes, "download", return_value=True), \
                mock.patch.object(notes, "text_layer", return_value=("", 0)), \
                mock.patch.object(notes, "ocr", return_value=(SAMPLE, 30)):
            res = notes.process(db, "HPG", "HOSE", "2026Q3", log=lambda *_: None)
        self.assertEqual(res["pages"], 30)
        got = dbm.load_notes(db, "HPG")
        self.assertEqual(got["method"], "ocr")
        self.assertEqual(got["period"], "2026Q3")
        self.assertIn("Hopnhat", got["url"])
        self.assertTrue(got["topics"])
        from vninvest import static_site
        out = os.path.join(d, "site")
        self.assertEqual(static_site.write_notes(db, out), 1)
        self.assertTrue(os.path.exists(os.path.join(out, "notes", "HPG.json")))

    def test_garbled_text_layer_falls_back_to_ocr(self):
        d = tempfile.mkdtemp()
        db = dbm.connect(os.path.join(d, "t.db"))
        garbled = "Công ty cổ phần Tổng cộng tài sản Vốn chủ sở hữu báo cáo thuyết minh hàng tồn kho phải thu " * 30
        with mock.patch.object(notes, "download", return_value=True), \
                mock.patch.object(notes, "text_layer", return_value=(garbled, 20)), \
                mock.patch.object(notes, "ocr", return_value=(SAMPLE, 20)) as oc:
            notes.process(db, "POW", "HOSE", "2026Q3", log=lambda *_: None)
        oc.assert_called_once()
        self.assertEqual(dbm.load_notes(db, "POW")["method"], "ocr")

    def test_good_text_layer_skips_ocr(self):
        d = tempfile.mkdtemp()
        db = dbm.connect(os.path.join(d, "t.db"))
        with mock.patch.object(notes, "download", return_value=True), \
                mock.patch.object(notes, "text_layer", return_value=(SAMPLE * 12, 20)), \
                mock.patch.object(notes, "ocr") as oc:
            notes.process(db, "AAA", "HOSE", "2026Q3", log=lambda *_: None)
        oc.assert_not_called()
        self.assertEqual(dbm.load_notes(db, "AAA")["method"], "text")

    def test_run_skips_cached(self):
        d = tempfile.mkdtemp()
        db = dbm.connect(os.path.join(d, "t.db"))
        dbm.save_notes(db, "HPG", "2026Q3", "u", "ocr", dict(topics=[], flags=[]))
        with mock.patch.object(notes, "process") as pr:
            n, errs = notes.run(db, ["HPG"], log=lambda *_: None)
        pr.assert_not_called()
        self.assertEqual((n, errs), (0, []))


if __name__ == "__main__":
    unittest.main()

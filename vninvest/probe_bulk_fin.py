"""Thử xem API BCTC của VNDirect có cho tải HÀNG LOẠT (nhiều mã / một quý) không, và có đủ khoản mục không.

Chạy:  python -m vninvest.probe_bulk_fin     -> ghi data/probe-bulk.txt
"""
import collections
import json
import os
import time

import requests

from . import fin_map

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, "data", "probe-bulk.txt")
URL = "https://api-finfo.vndirect.com.vn/v4/financial_statements"
H = {"User-Agent": "Mozilla/5.0 (vninvest personal tool)", "Accept": "application/json, text/plain, */*"}
ALL = ",".join(str(c) for c in fin_map.all_codes())
FD = "2026-09-30"

TESTS = [
    ("1. đủ 20 mã khoản mục, size 10000, các trang", f"reportType:QUARTER~fiscalDate:{FD}~itemCode:{ALL}", 10000, 3),
    ("2. đủ 20 mã khoản mục, size 5000, các trang", f"reportType:QUARTER~fiscalDate:{FD}~itemCode:{ALL}", 5000, 6),
    ("3. chỉ 23800 (LN trước thuế)", f"reportType:QUARTER~fiscalDate:{FD}~itemCode:23800", 5000, 1),
    ("4. chỉ 22510 (chi phí lãi vay)", f"reportType:QUARTER~fiscalDate:{FD}~itemCode:22510", 5000, 1),
    ("5. 23800 không có reportType", f"fiscalDate:{FD}~itemCode:23800", 5000, 1),
    ("6. 23800 của FPT,VNM,HPG", f"code:FPT,VNM,HPG~fiscalDate:{FD}~itemCode:23800", 5000, 1),
    ("7. nhóm 5 mã: 23800,23100,21001,23000,22510", f"reportType:QUARTER~fiscalDate:{FD}~itemCode:23800,23100,21001,23000,22510", 10000, 2),
]


def main():
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    lines, s = [], requests.Session()
    s.headers.update(H)
    for name, q, size, maxpages in TESTS:
        lines.append(f"== {name}\n   q={q[:150]}")
        page, pages, total = 1, 1, collections.Counter()
        while page <= min(pages, maxpages):
            t0 = time.time()
            try:
                r = s.get(URL, params={"q": q, "size": size, "page": page}, timeout=90)
                js = r.json()
                data = js.get("data", [])
                pages = int(js.get("totalPages") or 1)
                c = collections.Counter(int(d["itemCode"]) for d in data)
                total.update(c)
                lines.append(f"   trang {page}/{pages}: HTTP {r.status_code} · {time.time()-t0:.1f}s · {len(data)} dòng · "
                             f"tổng={js.get('totalElements')} · theo mã={dict(sorted(c.items()))}")
            except Exception as e:  # noqa: BLE001
                lines.append(f"   trang {page}: LỖI {type(e).__name__}: {str(e)[:150]}")
                break
            page += 1
        lines.append(f"   CỘNG: {dict(sorted(total.items()))}")
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\nxong\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()

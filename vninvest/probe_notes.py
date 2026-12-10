"""Thử tải BCTC PDF (có thuyết minh) từ kho tệp công khai của Vietstock và trích văn bản.

Chạy:  python -m vninvest.probe_notes HPG:HOSE VNM:HOSE POW:HOSE
"""
import sys
import urllib.parse

import requests

H = {"User-Agent": "Mozilla/5.0 (vninvest personal tool)"}


def urls(sym, ex, year, q):
    for kind in ("Hopnhat", "Congtyme"):
        yield f"https://static2.vietstock.vn/data/{ex}/{year}/BCTC/VN/QUY {q}/{sym}_Baocaotaichinh_Q{q}_{year}_{kind}.pdf"


def main():
    import io
    try:
        from pypdf import PdfReader
    except ImportError:
        PdfReader = None
    for a in sys.argv[1:]:
        sym, ex = a.split(":")
        for year, q in ((2026, 3), (2026, 2)):
            for u in urls(sym, ex, year, q):
                uq = urllib.parse.quote(u, safe=":/")
                try:
                    r = requests.get(uq, headers=H, timeout=90)
                except Exception as e:  # noqa: BLE001
                    print(f"{sym} {u}: LỖI {type(e).__name__}")
                    continue
                ct = r.headers.get("content-type", "")
                print(f"{sym} Q{q}/{year} {u.rsplit('/', 1)[1]}: HTTP {r.status_code} · {len(r.content)/1e6:.2f} MB · {ct}")
                if r.status_code == 200 and r.content[:4] == b"%PDF" and PdfReader:
                    rd = PdfReader(io.BytesIO(r.content))
                    n = len(rd.pages)
                    txt = "\n".join((rd.pages[i].extract_text() or "") for i in range(min(n, 60)))
                    print(f"   {n} trang · {len(txt)} ký tự trích được (60 trang đầu)")
                    for kw in ("THUYẾT MINH", "Thuyết minh", "Hàng tồn kho", "Phải thu", "Vay và nợ", "bên liên quan", "kiểm toán"):
                        print(f"   '{kw}': {txt.count(kw)} lần")
                    print("   ---- mẫu ----")
                    i = txt.find("Hàng tồn kho")
                    print("   " + txt[max(0, i - 100):i + 500].replace("\n", " | "))
                    break
            else:
                continue
            break


if __name__ == "__main__":
    main()

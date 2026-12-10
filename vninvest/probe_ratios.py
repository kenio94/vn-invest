"""Thử endpoint chỉ số (ratios) của VNDirect: số cổ phiếu lưu hành, vốn hóa, cổ tức, ROE... cho một mã và hàng loạt.

Chạy:  python -m vninvest.probe_ratios [MÃ]
"""
import json
import sys

import requests

H = {"User-Agent": "Mozilla/5.0 (vninvest personal tool)", "Accept": "application/json, text/plain, */*"}
RC = ("MARKETCAP,OUTSTANDING_SHARES,FREEFLOAT,BETA,PRICE_TO_EARNINGS,PRICE_TO_BOOK,DIVIDEND_YIELD,BVPS_CR,"
      "ROAE_TR_AVG5Q,ROAA_TR_AVG5Q,EPS_TR,NMVOLUME_AVG_CR_10D,PRICE_HIGHEST_CR_52W,PRICE_LOWEST_CR_52W")
BASE = "https://api-finfo.vndirect.com.vn/v4"


def show(name, url, params):
    try:
        r = requests.get(url, params=params, headers=H, timeout=60)
        txt = r.text
        try:
            js = r.json()
            data = js.get("data", [])
            print(f"== {name}: HTTP {r.status_code} · {len(data)} dòng · tổng={js.get('totalElements')} · trang={js.get('totalPages')}")
            for d in data[:20]:
                print("   ", json.dumps(d, ensure_ascii=False)[:300])
        except ValueError:
            print(f"== {name}: HTTP {r.status_code} · {txt[:300]}")
    except Exception as e:  # noqa: BLE001
        print(f"== {name}: LỖI {type(e).__name__}: {str(e)[:200]}")


def main():
    syms = [a.upper() for a in sys.argv[1:] if not a.startswith("-")] or ["GMD"]
    if len(syms) > 1 or "--ratios" in sys.argv:
        for sym in syms:
            show(f"A {sym}", f"{BASE}/ratios/latest", {"order": "reportDate", "where": f"code:{sym}", "filter": f"ratioCode:{RC}"})
        return
    sym = syms[0]
    show("G /ratios OUTSTANDING_SHARES theo ngày 2026-12-31 (hàng loạt)", f"{BASE}/ratios", {"q": "ratioCode:OUTSTANDING_SHARES~reportDate:2026-12-31", "size": 5})
    show("H /ratios nhiều chỉ số theo ngày 2026-12-09", f"{BASE}/ratios", {"q": "ratioCode:MARKETCAP,DIVIDEND_YIELD,PRICE_TO_EARNINGS,PRICE_TO_BOOK,BVPS_CR~reportDate:2026-12-09", "size": 5})
    show("I /ratios/latest where=code nhiều mã", f"{BASE}/ratios/latest", {"order": "reportDate", "where": "code:GMD,FPT,HPG", "filter": "ratioCode:OUTSTANDING_SHARES,DIVIDEND_YIELD,ROAE_TR_AVG5Q"})
    show("J /ratios ROAE theo quý 2026-09-30 (hàng loạt)", f"{BASE}/ratios", {"q": "ratioCode:ROAE_TR_AVG5Q,ROAA_TR_AVG5Q,EPS_TR~reportDate:2026-09-30", "size": 5})
    show("K /ratios ngày mới nhất gte", f"{BASE}/ratios", {"q": "ratioCode:OUTSTANDING_SHARES~reportDate:gte:2026-12-01", "size": 5})
    for name, q in (("L", "ratioCode:OUTSTANDING_SHARES~reportDate:2026-12-31"), ("M", "ratioCode:DIVIDEND_YIELD~reportDate:2026-12-09")):
        r = requests.get(f"{BASE}/ratios", params={"q": q, "size": 2000, "page": 2}, headers=H, timeout=60)
        js = r.json()
        print(f"== {name} trang 2 size 2000: HTTP {r.status_code} · {len(js.get('data', []))} dòng · tổng={js.get('totalElements')} · trang={js.get('totalPages')}")

if __name__ == "__main__":
    main()

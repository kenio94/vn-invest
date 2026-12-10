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
    sym = (sys.argv[1] if len(sys.argv) > 1 else "GMD").upper()
    show("A ratios/latest where=code", f"{BASE}/ratios/latest", {"order": "reportDate", "where": f"code:{sym}", "filter": f"ratioCode:{RC}"})
    show("B ratios/latest q=", f"{BASE}/ratios/latest", {"q": f"code:{sym}~ratioCode:{RC}", "size": 50})
    show("C ratios q=", f"{BASE}/ratios", {"q": f"code:{sym}~ratioCode:OUTSTANDING_SHARES,MARKETCAP,DIVIDEND_YIELD", "size": 10, "sort": "reportDate:desc"})
    show("D ratios/latest không mã (hàng loạt) OUTSTANDING_SHARES", f"{BASE}/ratios/latest",
         {"filter": "ratioCode:OUTSTANDING_SHARES", "order": "reportDate", "size": 3000})
    show("E ratios q= hàng loạt OUTSTANDING_SHARES", f"{BASE}/ratios/latest", {"q": "ratioCode:OUTSTANDING_SHARES", "size": 3000})
    show("F ratio_snapshot", f"{BASE}/ratios/snapshot", {"q": f"code:{sym}", "size": 5})


if __name__ == "__main__":
    main()

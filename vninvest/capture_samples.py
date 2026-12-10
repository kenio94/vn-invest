"""Tải mẫu dữ liệu thật từ api-finfo.vndirect.com.vn vào data/samples/ để kiểm tra cấu trúc.

Chạy:  python -m vninvest.capture_samples
"""
import json
import os
import time

import requests

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, "data", "samples")
BASE = "https://api-finfo.vndirect.com.vn/v4"
UA = "Mozilla/5.0 (vninvest personal tool)"
LOG = []


def log(*a):
    s = " ".join(str(x) for x in a)
    print(s)
    LOG.append(s)


def save(name, params_url, params):
    os.makedirs(OUT, exist_ok=True)
    try:
        r = requests.get(params_url, params=params, headers={"User-Agent": UA}, timeout=60)
        n = None
        try:
            js = r.json()
            n = len(js.get("data", [])) if isinstance(js, dict) and "data" in js else None
            if isinstance(js, dict):
                log(f"{name}: HTTP {r.status_code}, {len(r.text)} ký tự, data={n}, totalElements={js.get('totalElements')}")
            with open(os.path.join(OUT, name + ".json"), "w", encoding="utf-8") as f:
                json.dump(js, f, ensure_ascii=False)
        except Exception:  # noqa: BLE001
            log(f"{name}: HTTP {r.status_code}, không phải JSON: {r.text[:200]!r}")
    except Exception as e:  # noqa: BLE001
        log(f"{name}: LỖI {type(e).__name__} {str(e)[:150]}")
    time.sleep(0.5)


def main():
    save("stocks_all", f"{BASE}/stocks", {"q": "type:STOCK,IFC,ETF~status:listed", "size": 3000})
    save("stocks_listed_stock", f"{BASE}/stocks", {"q": "type:STOCK~status:listed~floor:HOSE,HNX,UPCOM", "size": 3000})
    save("prices_fpt", f"{BASE}/stock_prices", {"q": "code:FPT~date:gte:2026-11-20", "sort": "date", "size": 50})
    for d in ("2026-12-10", "2026-12-09"):
        save(f"prices_bulk_{d}", f"{BASE}/stock_prices", {"q": f"date:{d}", "size": 5000, "page": 1})
    save("prices_bulk_floor_hose", f"{BASE}/stock_prices", {"q": "date:2026-12-09~floor:HOSE", "size": 5000})
    save("prices_vnindex", f"{BASE}/stock_prices", {"q": "code:VNINDEX~date:gte:2026-11-20", "sort": "date", "size": 50})
    for sym in ("FPT", "VCB", "SSI"):
        save(f"fin_{sym}", f"{BASE}/financial_statements",
             {"q": f"code:{sym}~reportType:QUARTER~fiscalDate:gte:2023-01-01", "sort": "fiscalDate", "size": 20000})
    save("fin_FPT_year", f"{BASE}/financial_statements",
         {"q": "code:FPT~reportType:ANNUAL~fiscalDate:gte:2020-01-01", "size": 20000})
    save("models_1", f"{BASE}/financial_models", {"q": "modelType:1", "size": 2000})
    save("models_all", f"{BASE}/financial_models", {"q": "modelType:1,2,3,89", "size": 5000})
    save("models_fpt", f"{BASE}/financial_models", {"q": "codeList:FPT~modelType:1", "size": 2000})
    save("ratios_fpt", f"{BASE}/ratios", {"q": "code:FPT~itemCode:51003,51016,51001,51002,51004,51005", "size": 200})
    with open(os.path.join(OUT, "_log.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(LOG))


if __name__ == "__main__":
    main()

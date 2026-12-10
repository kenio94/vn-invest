"""Tải danh mục khoản mục BCTC (itemCode -> tên) cho mọi loại biểu mẫu vào data/samples/models_*.json."""
import json
import os

import requests

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, "data", "samples")
BASE = "https://api-finfo.vndirect.com.vn/v4/financial_models"
os.makedirs(OUT, exist_ok=True)
log = []
for mt in (89, 90, 91, 101, 102, 103, 201, 202, 203, 301, 302, 303):
    try:
        r = requests.get(BASE, params={"q": f"modelType:{mt}", "size": 1000},
                         headers={"User-Agent": "Mozilla/5.0 (vninvest personal tool)"}, timeout=90)
        js = r.json()
        rows = js.get("data", [])
        for x in rows:
            x.pop("codeList", None)
        with open(os.path.join(OUT, f"mdl_{mt}.json"), "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False)
        msg = f"modelType {mt}: HTTP {r.status_code}, {len(rows)} khoản mục"
    except Exception as e:  # noqa: BLE001
        msg = f"modelType {mt}: LỖI {type(e).__name__} {str(e)[:120]}"
    print(msg)
    log.append(msg)
with open(os.path.join(OUT, "_models_log.txt"), "w", encoding="utf-8") as f:
    f.write("\n".join(log))

"""Thử nhiều nguồn dữ liệu công khai và ghi kết quả vào data/probe-out.txt.

Chạy:  python -m vninvest.probe_sources
Mỗi nguồn: kiểm tra DNS, gọi thử, in mã HTTP, độ dài và đầu nội dung.
"""
import json
import os
import socket
import sys
import time
from urllib.parse import urlparse

import requests

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, "data", "probe-out.txt")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

NOW = int(time.time())
T0 = NOW - 40 * 86400
SYM = "FPT"


def vci_headers():
    return {"User-Agent": UA, "Accept": "application/json", "Content-Type": "application/json",
            "Referer": "https://trading.vietcap.com.vn/", "Origin": "https://trading.vietcap.com.vn"}


CANDIDATES = [
    # (tên, method, url, params, json-body, headers)
    ("VNDirect cũ finfo-api", "GET", "https://finfo-api.vndirect.com.vn/v4/stocks", {"size": 1}, None, None),
    ("VNDirect mới api-finfo", "GET", "https://api-finfo.vndirect.com.vn/v4/stocks",
     {"q": "type:STOCK~status:listed", "size": 3}, None, None),
    ("VNDirect api-finfo giá FPT", "GET", "https://api-finfo.vndirect.com.vn/v4/stock_prices",
     {"q": f"code:{SYM}", "sort": "date", "size": 3}, None, None),
    ("VNDirect api-finfo BCTC FPT", "GET", "https://api-finfo.vndirect.com.vn/v4/financial_statements",
     {"q": f"code:{SYM}~reportType:QUARTER~modelType:1,2,3", "size": 3}, None, None),
    ("VNDirect dchart", "GET", "https://dchart-api.vndirect.com.vn/dchart/history",
     {"symbol": SYM, "resolution": "D", "from": T0, "to": NOW}, None, None),
    ("Vietcap danh sách mã", "GET", "https://trading.vietcap.com.vn/api/price/symbols/getAll", None, None, vci_headers()),
    ("Vietcap giá nhiều mã", "POST", "https://trading.vietcap.com.vn/api/chart/OHLCChart/gap-chart", None,
     {"timeFrame": "ONE_DAY", "symbols": [SYM, "VNM"], "to": NOW, "countBack": 5}, vci_headers()),
    ("Vietcap GraphQL", "POST", "https://api.vietcap.com.vn/data-mt/graphql", None,
     {"query": "{__typename}"}, vci_headers()),
    ("TCBS giá FPT", "GET", "https://apipubaws.tcbs.com.vn/stock-insight/v1/stock/bars-long-term",
     {"ticker": SYM, "type": "stock", "resolution": "D", "from": T0, "to": NOW}, None, None),
    ("TCBS KQKD FPT", "GET", f"https://apipubaws.tcbs.com.vn/tcanalysis/v1/finance/{SYM}/incomestatement",
     {"yearly": 0, "isAll": "true"}, None, None),
    ("TCBS CĐKT FPT", "GET", f"https://apipubaws.tcbs.com.vn/tcanalysis/v1/finance/{SYM}/balancesheet",
     {"yearly": 0, "isAll": "true"}, None, None),
    ("TCBS LCTT FPT", "GET", f"https://apipubaws.tcbs.com.vn/tcanalysis/v1/finance/{SYM}/cashflow",
     {"yearly": 0, "isAll": "true"}, None, None),
    ("DNSE Entrade giá FPT", "GET", "https://services.entrade.com.vn/chart-api/v2/ohlcs/stock",
     {"symbol": SYM, "resolution": "1D", "from": T0, "to": NOW}, None, None),
    ("DNSE api giá FPT", "GET", "https://api.dnse.com.vn/chart-api/v2/ohlcs/stock",
     {"symbol": SYM, "resolution": "1D", "from": T0, "to": NOW}, None, None),
    ("VPS giá FPT", "GET", "https://histdatafeed.vps.com.vn/tradingview/history",
     {"symbol": SYM, "resolution": "1D", "from": T0, "to": NOW}, None, None),
    ("SSI iboard giá FPT", "GET", "https://iboard-api.ssi.com.vn/statistics/charts/history",
     {"symbol": SYM, "resolution": "1D", "from": T0, "to": NOW}, None, None),
    ("SSI iboard danh sách", "GET", "https://iboard-query.ssi.com.vn/stock/exchange/hose", None, None, None),
    ("FireAnt giá FPT", "GET", f"https://restv2.fireant.vn/symbols/{SYM}/historical-quotes",
     {"startDate": "2026-11-01", "endDate": "2026-12-10", "offset": 0, "limit": 5}, None, None),
    ("FireAnt danh sách", "GET", "https://restv2.fireant.vn/symbols", None, None, None),
    ("Yahoo FPT.VN", "GET", "https://query1.finance.yahoo.com/v8/finance/chart/FPT.VN",
     {"range": "1mo", "interval": "1d"}, None, None),
    ("Yahoo VN-Index", "GET", "https://query1.finance.yahoo.com/v8/finance/chart/%5EVNINDEX.VN",
     {"range": "1mo", "interval": "1d"}, None, None),
    ("CafeF giá lịch sử", "GET", "https://s.cafef.vn/Ajax/PageNew/DataHistory/PriceHistory.ashx",
     {"Symbol": SYM, "StartDate": "", "EndDate": "", "PageIndex": 1, "PageSize": 5}, None, None),
    ("Kiểm tra mạng: example.com", "GET", "https://example.com", None, None, None),
]


def run():
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    lines = []

    def p(*a):
        s = " ".join(str(x) for x in a)
        print(s)
        lines.append(s)

    p("Python", sys.version.split()[0], "| requests", requests.__version__, "|",
      time.strftime("%Y-%m-%d %H:%M:%S"))
    p("Proxy env:", {k: v for k, v in os.environ.items() if k.lower() in ("http_proxy", "https_proxy")} or "none")
    for name, method, url, params, body, headers in CANDIDATES:
        host = urlparse(url).hostname
        p("\n===", name, "|", method, url)
        try:
            ip = socket.gethostbyname(host)
        except Exception as e:  # noqa: BLE001
            p("  DNS: LỖI", type(e).__name__, "→ không phân giải được", host)
            continue
        p("  DNS ok", ip)
        try:
            h = {"User-Agent": UA, "Accept": "application/json,*/*"}
            if headers:
                h.update(headers)
            t = time.time()
            if method == "GET":
                r = requests.get(url, params=params, headers=h, timeout=20)
            else:
                r = requests.post(url, params=params, json=body, headers=h, timeout=20)
            txt = r.text or ""
            p(f"  HTTP {r.status_code} | {len(txt)} ký tự | {time.time() - t:.1f}s | {r.headers.get('content-type', '')}")
            p("  ", txt[:300].replace("\n", " "))
        except Exception as e:  # noqa: BLE001
            p("  LỖI gọi:", type(e).__name__, str(e)[:200])
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    p("\nĐã ghi:", OUT)


if __name__ == "__main__":
    run()

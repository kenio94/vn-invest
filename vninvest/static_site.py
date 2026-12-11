"""Xuất trang web tĩnh (PWA) để đặt lên GitHub Pages và cài vào điện thoại.

Máy chủ (GitHub Actions) chỉ biết thị trường, KHÔNG biết danh mục của bạn. Nó xuất:
  data.json   khuyến nghị mua / theo dõi, thị trường, phễu lọc
  stocks.json giá đóng cửa + chỉ số TA/FA của từng mã (để điện thoại tự tính lãi/lỗ và cảnh báo cho danh mục)
Danh mục (mã, khối lượng, giá vốn) chỉ nằm trong bộ nhớ của điện thoại (localStorage).
"""
import json
import os
import shutil
import struct
import time
import zlib

from . import config, db as dbm, fa, metrics, report, screen, ta

PWA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pwa")
HIST = 130                       # số phiên giá điều chỉnh gửi kèm để điện thoại tính trailing stop


def _r(x, n=4):
    return None if x is None else round(float(x), n)


def stock_metrics(db):
    """{mã: {...}} cho mọi mã có quote gần nhất; mã đủ lịch sử có thêm chỉ số TA/FA và chuỗi giá."""
    idx = dbm.bars(db, config.INDEX_SYMBOL, 300)
    names = {s["symbol"]: s for s in dbm.stock_list(db)}
    last = db.execute("SELECT MAX(date) d FROM prices WHERE symbol<>?", (config.INDEX_SYMBOL,)).fetchone()["d"]
    out, dates = {}, [b["date"] for b in idx][-HIST:]
    for r in db.execute("SELECT p.symbol,p.date,p.close,p.ref,p.floor,p.ceil FROM prices p JOIN "
                        "(SELECT symbol, MAX(date) d FROM prices WHERE symbol<>? GROUP BY symbol) m "
                        "ON m.symbol=p.symbol AND m.d=p.date", (config.INDEX_SYMBOL,)):
        s = r["symbol"]
        if s not in names or not last or r["date"] < _days_before(last, 10):
            continue
        ref = r["ref"]
        out[s] = dict(ex=names[s]["exchange"], n=(names[s]["name"] or "")[:60], c=_r(r["close"], 2), d=r["date"],
                      p=_r(r["close"] / ref - 1) if ref else None)
        if names[s]["industry"]:
            out[s]["ind"] = str(names[s]["industry"])[:40]
    for s in list(out):
        raw = dbm.bars(db, s, 420)
        ind = ta.indicators(raw, idx) if len(raw) >= ta.MIN_IND_BARS else None
        if ind:                                     # tab Kỹ thuật: chỉ báo + các điều kiện đạt
            out[s]["tg"] = ind["tags"]
            out[s]["ti"] = {k: (_r(v, 4) if abs(v) < 1000 else round(v)) for k, v in ind["ti"].items()
                            if isinstance(v, (int, float)) and not isinstance(v, bool) and v is not None}
            out[s]["lq"] = bool(ind["ti"]["liq_ok"])
        t = ta.analyze(raw, idx) if len(raw) >= screen.MIN_BARS else None
        if not t:
            continue
        f = fa.analyze(db, s, raw[-1]["close"])
        adj = [b["close"] * (b.get("adj") or 1) for b in raw][-HIST:]
        out[s].update(
            ma50=_r(t["ma50"], 1), ma200=_r(t["ma200"], 1), a50=t["above_ma50"], a200=t["above_ma200"],
            tr=t["trend_ok"], atr=_r(t["atr"], 1), vr=_r(t["vol_ratio"], 2), fl=t["at_floor"], ce=t["at_ceil"],
            liq=t["liquid_ok"], rs=_r(t["rs_63d"]), fa=_r(f["pct"], 3), fr=f["rating"], ff=(f["flags"] or [])[:3],
            h=[round(x, 1) for x in adj], hd=raw[-1]["date"], hn=len(adj))
    return out, dates


def fund_data(db, quotes):
    """Chỉ số cơ bản mở rộng cho mọi mã có BCTC: {keys, s: {mã: {p: kỳ, v: [giá trị theo keys]}}}."""
    out = {}
    for sym, q in quotes.items():
        try:
            m = metrics.compute(db, sym, price=q["c"], sector=fa.sector_of(db, sym))
        except Exception:  # noqa: BLE001  một mã lỗi không làm hỏng cả trang
            m = None
        if m:
            out[sym] = dict(p=m["period"], v=metrics.pack(m))
    return dict(keys=metrics.KEYS, s=out)


BCTC_KEYS = ["revenue", "gross_profit", "net_profit_parent", "pretax_profit", "interest_expense", "eps_reported",
             "cfo", "capex", "div_paid", "cash", "st_invest", "receivables", "inventory", "current_assets", "total_assets",
             "current_liab", "st_debt", "lt_debt", "total_liab", "equity_total", "nci", "paid_in_capital"]
BCTC_QUARTERS = 12


def bctc_series(db, symbol, quarters=BCTC_QUARTERS):
    """Chuỗi BCTC theo quý của một mã cho nút 'Phân tích BCTC': {sym, p: [kỳ cũ→mới], k: {khoản mục: [tỷ đồng]}}.
    Giá trị đổi sang tỷ đồng (EPS giữ nguyên đồng), thiếu = null."""
    s = fa.load(db, symbol)
    npar = s.get("net_profit_parent", {})
    if not npar:
        return None
    ps = sorted(npar, key=fa.pk)[-quarters:]
    k = {}
    for key in BCTC_KEYS:
        ser = s.get(key)
        if not ser:
            continue
        div_ = 1 if key == "eps_reported" else 1e9
        k[key] = [None if ser.get(p) is None else round(ser[p] / div_, 3 if key == "eps_reported" else 2) for p in ps]
    return dict(sym=symbol, sector=fa.sector_of(db, symbol), p=ps, k=k)


def write_bctc(db, outdir, symbols):
    d = os.path.join(outdir, "bctc")
    os.makedirs(d, exist_ok=True)
    n = 0
    for sym in symbols:
        try:
            b = bctc_series(db, sym)
        except Exception:  # noqa: BLE001
            b = None
        if b:
            with open(os.path.join(d, f"{sym}.json"), "w", encoding="utf-8") as f:
                json.dump(b, f, ensure_ascii=False, separators=(",", ":"))
            n += 1
    return n


def write_notes(db, outdir):
    d = os.path.join(outdir, "notes")
    os.makedirs(d, exist_ok=True)
    n = 0
    for r in db.execute("SELECT symbol FROM notes").fetchall():
        nt = dbm.load_notes(db, r["symbol"])
        if nt:
            with open(os.path.join(d, f"{r['symbol']}.json"), "w", encoding="utf-8") as f:
                json.dump(nt, f, ensure_ascii=False, separators=(",", ":"))
            n += 1
    return n


def write_insights(outdir):
    """Chép các bản phân tích do Claude viết (insights/*.json) lên trang web, kèm danh sách index.json."""
    src = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "insights")
    d = os.path.join(outdir, "insights")
    os.makedirs(d, exist_ok=True)
    idx = {}
    if os.path.isdir(src):
        for fn in sorted(os.listdir(src)):
            if not fn.endswith(".json") or fn == "index.json":
                continue
            try:
                with open(os.path.join(src, fn), encoding="utf-8") as f:
                    o = json.load(f)
            except Exception:  # noqa: BLE001
                continue
            shutil.copyfile(os.path.join(src, fn), os.path.join(d, fn))
            idx[fn[:-5]] = dict(period=o.get("period"), generated=o.get("generated"), rating=o.get("rating"))
    with open(os.path.join(d, "index.json"), "w", encoding="utf-8") as f:
        json.dump(idx, f, ensure_ascii=False, separators=(",", ":"))
    return len(idx)


def _days_before(date_str, n):
    import datetime as dt
    return (dt.date.fromisoformat(date_str) - dt.timedelta(days=n)).isoformat()


def build_data(db):
    d = report.build(db)
    for k in ("positions", "nav", "cash", "market_value", "capital", "total_return", "unrealized", "realized"):
        d.pop(k, None)                              # không đưa dữ liệu danh mục cá nhân ra trang công khai
    d["generated_iso"] = time.strftime("%Y-%m-%dT%H:%M:%S%z") or ""
    d["params"] = dict(risk=config.RISK_PER_TRADE, max_weight=config.MAX_WEIGHT, lot=config.LOT,
                       stop_min=config.TA["min_stop_pct"], stop_max=config.TA["max_stop_pct"],
                       rr1=config.TA["rr_target1"], trail=config.TA["trail_mult"], vol_break=config.TA["vol_breakout"],
                       fee_buy=config.FEE_BUY, fee_sell=config.FEE_SELL, tax=config.TAX_SELL, capital=config.CAPITAL)
    return d


# ------------------------------------------------------------ biểu tượng PNG (không cần Pillow)
def _png(size):
    """Biểu tượng nền xanh đậm + đường giá đi lên màu trắng/xanh lá. PNG RGB thuần, chỉ dùng zlib."""
    bg, fg, ac = (14, 42, 71), (255, 255, 255), (60, 200, 120)
    px = [[bg] * size for _ in range(size)]
    pts = [(0.18, 0.70), (0.38, 0.52), (0.52, 0.62), (0.82, 0.28)]

    def dot(x, y, r, col):
        for j in range(max(0, int(y - r)), min(size, int(y + r) + 1)):
            for i in range(max(0, int(x - r)), min(size, int(x + r) + 1)):
                if (i - x) ** 2 + (j - y) ** 2 <= r * r:
                    px[j][i] = col
    w = size * 0.035
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        n = int(size * 0.5)
        for k in range(n + 1):
            t = k / n
            dot((x0 + (x1 - x0) * t) * size, (y0 + (y1 - y0) * t) * size, w, ac if y1 < y0 else fg)
    for x, y in pts:
        dot(x * size, y * size, w * 1.6, fg)
    raw = b"".join(b"\x00" + b"".join(bytes(p) for p in row) for row in px)

    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def export(db, outdir):
    os.makedirs(outdir, exist_ok=True)
    for name in os.listdir(PWA_DIR):
        shutil.copy(os.path.join(PWA_DIR, name), os.path.join(outdir, name))
    for size in (180, 192, 512):
        with open(os.path.join(outdir, f"icon-{size}.png"), "wb") as f:
            f.write(_png(size))
    data = build_data(db)
    stocks, dates = stock_metrics(db)
    data["n_stocks"] = len(stocks)
    fund = fund_data(db, stocks)
    stamp = time.strftime("%Y%m%d%H%M%S")
    with open(os.path.join(outdir, "data.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"), default=str)
    with open(os.path.join(outdir, "stocks.json"), "w", encoding="utf-8") as f:
        json.dump(dict(dates=dates, s=stocks), f, ensure_ascii=False, separators=(",", ":"))
    with open(os.path.join(outdir, "fund.json"), "w", encoding="utf-8") as f:
        json.dump(fund, f, ensure_ascii=False, separators=(",", ":"))
    # phiên bản cho service worker: đổi mỗi lần xuất để điện thoại nhận bản mới
    p = os.path.join(outdir, "sw.js")
    with open(p, encoding="utf-8") as f:
        sw = f.read().replace("__VERSION__", stamp)
    with open(p, "w", encoding="utf-8") as f:
        f.write(sw)
    n_bctc = write_bctc(db, outdir, sorted(fund["s"]))
    n_notes = write_notes(db, outdir)
    n_ins = write_insights(outdir)
    open(os.path.join(outdir, ".nojekyll"), "w").close()
    sizes = {n: os.path.getsize(os.path.join(outdir, n)) for n in ("data.json", "stocks.json", "fund.json", "index.html")}
    return dict(outdir=outdir, stocks=len(stocks), sizes=sizes, bctc=n_bctc, notes=n_notes, insights=n_ins, buy=len(data["buy"]), watch=len(data["ta_only"]))

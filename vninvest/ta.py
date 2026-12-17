"""Phân tích kỹ thuật (TA): xu hướng, khối lượng, nền giá/điểm phá vỡ-hỗ trợ, sức mạnh tương đối, ATR.
Chỉ dùng giá điều chỉnh (adj) để cổ tức/chia tách không tạo ra khoảng gap giả.
"""
from . import config

T = config.TA


def adjust(bars):
    out = []
    for b in bars:
        f = b.get("adj") or 1.0
        out.append(dict(date=b["date"], open=b["open"] * f, high=b["high"] * f, low=b["low"] * f,
                        close=b["close"] * f, raw_close=b["close"], volume=b.get("volume") or 0,
                        value=b.get("value") or (b.get("volume") or 0) * b["close"],
                        floor=b.get("floor"), ceil=b.get("ceil"), ref=b.get("ref")))
    return out


def sma(vals, n, end=None):
    end = len(vals) if end is None else end
    if end < n:
        return None
    return sum(vals[end - n:end]) / n


def atr(bars, n=14):
    if len(bars) < n + 1:
        return None
    trs = []
    for i in range(1, len(bars)):
        h, l, pc = bars[i]["high"], bars[i]["low"], bars[i - 1]["close"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    a = sum(trs[:n]) / n
    for tr in trs[n:]:
        a = (a * (n - 1) + tr) / n
    return a


def analyze(raw_bars, index_bars=None):
    """Trả về dict các tín hiệu cho phiên cuối cùng. None nếu chưa đủ dữ liệu."""
    bars = adjust(raw_bars)
    if len(bars) < T["ma_slow"] + 25:
        return None
    c = [b["close"] for b in bars]
    v = [b["volume"] for b in bars]
    last, prev = bars[-1], bars[-2]
    ma50, ma200 = sma(c, T["ma_fast"]), sma(c, T["ma_slow"])
    ma200_prev = sma(c, T["ma_slow"], len(c) - 20)
    slope = (ma200 / ma200_prev - 1) if ma200_prev else 0
    out = dict(date=last["date"], close=last["raw_close"], adj_close=last["close"], ma50=ma50, ma200=ma200,
               ma200_slope=slope)

    # 1) xu hướng
    out["above_ma50"] = last["close"] > ma50
    out["above_ma200"] = last["close"] > ma200
    out["trend_ok"] = bool(last["close"] > ma200 and slope >= 0 and last["close"] > ma50)

    # 2) khối lượng và thanh khoản
    vavg = sma(v, 20, len(v) - 1)              # trung bình 20 phiên trước hôm nay
    out["vol"], out["vol_avg20"] = last["volume"], vavg
    out["vol_ratio"] = last["volume"] / vavg if vavg else None
    vals = [b["value"] for b in bars[-20:]]
    out["value_avg20"] = sum(vals) / len(vals)
    out["liquid_ok"] = out["value_avg20"] >= T["min_value_avg20"]
    n0 = len(bars) - 20
    up = sum(bars[i]["volume"] for i in range(n0, len(bars)) if bars[i]["close"] >= bars[i - 1]["close"])
    dn = sum(bars[i]["volume"] for i in range(n0, len(bars)) if bars[i]["close"] < bars[i - 1]["close"])
    out["updown_vol"] = up / dn if dn else None

    # 3) nền giá: phá vỡ đỉnh nền hoặc hồi về hỗ trợ
    lb = T["pivot_lookback"]
    pivot = max(b["high"] for b in bars[-lb - 1:-1])
    low_base = min(b["low"] for b in bars[-lb - 1:-1])
    out["pivot"], out["base_low"] = pivot, low_base
    out["breakout"] = bool(last["close"] > pivot and (out["vol_ratio"] or 0) >= T["vol_breakout"]
                           and last["close"] > last["open"])
    out["extended"] = bool(last["close"] > pivot * 1.05)       # đã vượt quá 5% đỉnh nền: không đuổi
    band = T["pullback_band"]
    near50 = abs(last["close"] / ma50 - 1) <= band
    bounce = last["close"] > last["open"] and last["close"] > prev["close"]
    out["pullback"] = bool(out["trend_ok"] and near50 and bounce and (out["vol_ratio"] or 0) >= 1.0)

    # 4) sức mạnh tương đối so với VN-Index
    n = T["rs_days"]
    rs = None
    if index_bars and len(index_bars) > n and len(bars) > n:
        idx = {b["date"]: b["close"] for b in index_bars}
        d0, d1 = bars[-1 - n]["date"], bars[-1]["date"]
        if d0 in idx and d1 in idx:
            rs = (c[-1] / c[-1 - n] - 1) - (idx[d1] / idx[d0] - 1)
        out["ret_63d"] = c[-1] / c[-1 - n] - 1
    out["rs_63d"] = rs
    out["rs_ok"] = rs is None or rs >= 0

    # ATR để đặt cắt lỗ
    a = atr(bars, T["atr_period"])
    out["atr"], out["atr_pct"] = a, (a / last["close"] if a else None)
    out["at_floor"] = bool(last["floor"] and last["raw_close"] <= last["floor"])
    out["at_ceil"] = bool(last["ceil"] and last["raw_close"] >= last["ceil"])
    out["change_pct"] = last["raw_close"] / (last["ref"] or prev["raw_close"]) - 1
    return out


# ====================================================================== bộ lọc kỹ thuật (tab "Kỹ thuật")
MIN_IND_BARS = 60          # đủ cho RSI/MACD/EMA; MA200 và nền giá cần nhiều hơn


def ema_series(vals, n):
    k = 2 / (n + 1)
    out, e = [], None
    for i, v in enumerate(vals):
        if i < n - 1:
            out.append(None)
            continue
        e = sum(vals[:n]) / n if i == n - 1 else v * k + e * (1 - k)
        out.append(e)
    return out


def rsi_series(c, n=14):
    """RSI Wilder."""
    out = [None] * len(c)
    if len(c) <= n:
        return out
    g = [max(c[i] - c[i - 1], 0) for i in range(1, len(c))]
    l = [max(c[i - 1] - c[i], 0) for i in range(1, len(c))]
    ag, al = sum(g[:n]) / n, sum(l[:n]) / n
    for i in range(n, len(c)):
        if i > n:
            ag = (ag * (n - 1) + g[i - 1]) / n
            al = (al * (n - 1) + l[i - 1]) / n
        out[i] = 50.0 if ag == 0 and al == 0 else 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    return out


def macd_series(c, fast=12, slow=26, sig=9):
    ef, es = ema_series(c, fast), ema_series(c, slow)
    macd = [a - b if a is not None and b is not None else None for a, b in zip(ef, es)]
    vals = [m for m in macd if m is not None]
    sg_core = ema_series(vals, sig)
    pad = len(macd) - len(vals)
    signal = [None] * pad + sg_core
    return macd, signal


def _crossed_up(a, b, look=3):
    """a cắt lên b trong `look` phiên gần nhất (a<=b trước đó, a>b sau)."""
    n = len(a)
    for i in range(n - look, n):
        if i >= 1 and None not in (a[i], b[i], a[i - 1], b[i - 1]) and a[i - 1] <= b[i - 1] and a[i] > b[i]:
            return True
    return False


def _crossed_dn(a, b, look=3):
    return _crossed_up(b, a, look)


# nhãn hiển thị phía giao diện nằm trong pwa/index.html; ở đây chỉ cần mã nhãn ổn định
TAGS = ["rsi_os", "rsi_up30", "rsi_str", "rsi_ob", "macd_up", "macd_pos", "macd_dn", "ema20_up", "ema20_hold", "ema20_dn",
        "ema_align", "ma_align", "gc", "px_ma50up",
        "dc", "pa_engulf", "pa_hammer", "pa_marubozu", "pa_brk20", "pa_support", "pa_hhhl", "pa_gap", "pa_inside",
        "pa_engulf_dn", "pa_shoot", "pa_lhll", "v2", "v15", "h52", "brk", "pb", "rs"]


def swing_points(h, l, k=3, look=70):
    """Đỉnh/đáy xoay (swing) xác nhận bằng k nến mỗi bên, trong `look` phiên gần nhất. Trả về (đỉnh, đáy) mới → cũ."""
    n = len(h)
    hs, ls = [], []
    for i in range(max(k, n - look), n - k):
        if h[i] == max(h[i - k:i + k + 1]) and h[i] > max(h[i - k:i]):
            hs.append((i, h[i]))
        if l[i] == min(l[i - k:i + k + 1]) and l[i] < min(l[i - k:i]):
            ls.append((i, l[i]))
    return hs[::-1], ls[::-1]


def price_action(o, h, l, c, ti):
    """Nhận diện price action ở phiên cuối. Ghi chỉ số vào ti, trả về danh sách tag.
    Mẫu nến đảo chiều chỉ tính khi có bối cảnh (đang chỉnh xuống / ở gần đáy hoặc đỉnh 20 phiên)."""
    n = len(c)
    tags = []
    if n < 30:
        return tags
    t, p = -1, -2
    rng = h[t] - l[t]
    body = abs(c[t] - o[t])
    up = h[t] - max(o[t], c[t])
    lo = min(o[t], c[t]) - l[t]
    if rng <= 0:
        return tags
    ti["pa_body"] = body / rng
    ti["pa_lwick"] = lo / rng
    ti["pa_uwick"] = up / rng
    green, red = c[t] > o[t], c[t] < o[t]
    pbody = abs(c[p] - o[p])
    sma10_prev = sum(c[-11:-1]) / 10
    low20, high20 = min(l[-21:-1]), max(h[-21:-1])
    pullback = c[p] < sma10_prev                      # nến trước nằm dưới MA10: đang chỉnh xuống
    rally = c[p] > sma10_prev
    atr_avg = sum(h[i] - l[i] for i in range(n - 15, n - 1)) / 14

    if green and c[p] < o[p] and o[t] <= c[p] and c[t] >= o[p] and body > pbody and pullback:
        tags.append("pa_engulf")                      # nhấn chìm tăng sau nhịp chỉnh
    if red and c[p] > o[p] and o[t] >= c[p] and c[t] <= o[p] and body > pbody and rally:
        tags.append("pa_engulf_dn")                   # nhấn chìm giảm sau nhịp tăng
    if body > 0 and lo >= 2 * body and up <= max(body * 0.5, rng * 0.1) and (c[t] - l[t]) / rng >= 0.6 and l[t] <= low20 * 1.03:
        tags.append("pa_hammer")                      # búa / pin bar tăng gần đáy 20 phiên
    if body > 0 and up >= 2 * body and lo <= max(body * 0.5, rng * 0.1) and (h[t] - c[t]) / rng >= 0.6 and h[t] >= high20 * 0.97:
        tags.append("pa_shoot")                       # sao băng / pin bar giảm gần đỉnh 20 phiên
    if green and body / rng >= 0.75 and atr_avg and rng >= 1.2 * atr_avg:
        tags.append("pa_marubozu")                    # nến xanh thân dài, gần như không bóng
    if c[t] > high20:
        tags.append("pa_brk20")                       # đóng cửa vượt đỉnh 20 phiên trước
    if l[t] <= low20 * 1.01 and green and lo >= body and c[t] > low20:
        tags.append("pa_support")                     # chạm hỗ trợ 20 phiên rồi bật lên, có râu dưới
    if green and o[t] > h[p] and c[t] > h[p]:
        tags.append("pa_gap")                         # gap tăng và đóng cửa giữ trên đỉnh nến trước
    if h[t] <= h[p] and l[t] >= l[p] and (h[p] - l[p]) >= atr_avg:
        tags.append("pa_inside")                      # nến nằm trong nến trước (nén giá)
    hs, ls = swing_points(h, l)
    if len(hs) >= 2 and len(ls) >= 2:
        ti["swing_high"], ti["swing_low"] = hs[0][1], ls[0][1]
        if hs[0][1] > hs[1][1] and ls[0][1] > ls[1][1]:
            tags.append("pa_hhhl")                    # đỉnh sau cao hơn, đáy sau cao hơn
        elif hs[0][1] < hs[1][1] and ls[0][1] < ls[1][1]:
            tags.append("pa_lhll")                    # đỉnh và đáy thấp dần
    elif hs and ls:
        ti["swing_high"], ti["swing_low"] = hs[0][1], ls[0][1]
    return tags


def indicators(raw_bars, index_bars=None):
    """Chỉ báo + các điều kiện (tag) cho tab Kỹ thuật. None nếu < 60 phiên."""
    bars = adjust(raw_bars)
    if len(bars) < MIN_IND_BARS:
        return None
    c = [b["close"] for b in bars]
    o = [b["open"] for b in bars]
    h = [b["high"] for b in bars]
    l = [b["low"] for b in bars]
    v = [b["volume"] for b in bars]
    n = len(c)
    px = c[-1]
    ti, tags = {}, []

    # RSI(14)
    rs_ = rsi_series(c)
    rsi, rsi_p = rs_[-1], rs_[-2]
    ti["rsi"] = rsi
    if rsi is not None:
        if rsi < 30:
            tags.append("rsi_os")
        if rsi_p is not None and any(x is not None and x < 30 for x in rs_[-4:-1]) and rsi >= 30:
            tags.append("rsi_up30")                       # vừa thoát vùng quá bán
        if 50 <= rsi <= 70:
            tags.append("rsi_str")
        if rsi > 70:
            tags.append("rsi_ob")

    # MACD(12,26,9)
    macd, sig = macd_series(c)
    if macd[-1] is not None and sig[-1] is not None:
        ti["macd"], ti["macd_sig"], ti["macd_hist"] = macd[-1], sig[-1], macd[-1] - sig[-1]
        if _crossed_up(macd, sig, 3):
            tags.append("macd_up")
        if _crossed_dn(macd, sig, 3):
            tags.append("macd_dn")
        hist_p = macd[-2] - sig[-2] if macd[-2] is not None and sig[-2] is not None else None
        if macd[-1] > 0 and ti["macd_hist"] > 0 and hist_p is not None and ti["macd_hist"] > hist_p:
            tags.append("macd_pos")                       # MACD trên 0 và động lượng đang tăng

    # EMA20 (hệ số 2/(20+1), khởi tạo bằng SMA 20 như TradingView/thư viện `ta`)
    e20 = ema_series(c, 20)
    e50 = ema_series(c, 50)
    if e20[-1] is not None:
        ti["ema20"] = e20[-1]
        ti["ema20_slope"] = e20[-1] / e20[-6] - 1 if e20[-6] else None   # độ dốc 5 phiên
        if e20[-2] is not None and c[-2] <= e20[-2] and px > e20[-1]:
            tags.append("ema20_up")                       # giá vừa cắt lên EMA20
        elif px > e20[-1] and (ti["ema20_slope"] or 0) > 0 and all(c[-i] >= (e20[-i] or 0) * 0.99 for i in range(1, 4)):
            tags.append("ema20_hold")                     # giá giữ trên EMA20 đang dốc lên
        if e20[-2] is not None and c[-2] >= e20[-2] and px < e20[-1]:
            tags.append("ema20_dn")                       # giá vừa thủng EMA20
        if e50[-1] is not None:
            ti["ema50"] = e50[-1]
            if px > e20[-1] > e50[-1]:
                tags.append("ema_align")                  # giá > EMA20 > EMA50

    # đường trung bình
    ma20, ma50, ma200 = sma(c, 20), sma(c, 50), sma(c, 200)
    ti["ma20"], ti["ma50"], ti["ma200"] = ma20, ma50, ma200
    if ma20 and ma50 and ma200 and px > ma20 > ma50 > ma200:
        tags.append("ma_align")
    if n >= 210:
        s50 = [sma(c, 50, i + 1) for i in range(n - 10, n)]
        s200 = [sma(c, 200, i + 1) for i in range(n - 10, n)]
        if _crossed_up(s50, s200, 10):
            tags.append("gc")                             # golden cross trong 10 phiên
        if _crossed_dn(s50, s200, 10):
            tags.append("dc")
    if ma50 and c[-2] <= sma(c, 50, n - 1) and px > ma50:
        tags.append("px_ma50up")                          # giá vừa cắt lên MA50

    # Price action: mẫu nến và cấu trúc đỉnh đáy (giá điều chỉnh)
    tags += price_action(o, h, l, c, ti)

    # khối lượng
    vavg = sma(v, 20, n - 1)
    vr = v[-1] / vavg if vavg else None
    ti["vol_ratio"] = vr
    rng = h[-1] - l[-1]                                   # vị trí giá đóng cửa trong biên độ ngày (0 = sát đáy, 1 = sát đỉnh)
    ti["clv"] = (c[-1] - l[-1]) / rng if rng > 0 else (1.0 if c[-1] >= c[-2] else 0.0)
    green = bars[-1]["close"] > bars[-1]["open"]
    if vr and vr >= 2 and green:
        tags.append("v2")
    elif vr and vr >= 1.5 and green:
        tags.append("v15")

    # giá: đỉnh 52 tuần, nền giá, nhịp chỉnh
    hi252 = max(c[-252:])
    ti["h52_gap"] = px / hi252 - 1
    if px >= hi252 * 0.97:
        tags.append("h52")
    if n >= T["ma_slow"] + 25:
        full = analyze(raw_bars, index_bars)
        if full:
            if full["breakout"] and not full["extended"]:
                tags.append("brk")
            if full["pullback"]:
                tags.append("pb")
            ti["rs_63d"] = full["rs_63d"]
            ti["pivot_ext"] = px / full["pivot"] - 1 if full["pivot"] else None    # cách điểm mua (đỉnh nền 40 phiên)
            ti["liq20"] = full["value_avg20"]
            if full["rs_63d"] is not None and full["rs_63d"] > 0 and full["trend_ok"]:
                tags.append("rs")
    if "liq20" not in ti:
        vals = [b["value"] for b in bars[-20:]]
        ti["liq20"] = sum(vals) / len(vals)
    ti["liq_ok"] = ti["liq20"] >= T["min_value_avg20"]
    return dict(ti=ti, tags=tags)

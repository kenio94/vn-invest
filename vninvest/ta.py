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

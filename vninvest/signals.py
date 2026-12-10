"""Tín hiệu hằng ngày: kết hợp FA + TA để khuyến nghị điểm vào, cắt lỗ, chốt lời; và cảnh báo vị thế đang giữ."""
import json
import math
import time

from . import config, db as dbm, fa, ta, portfolio

T = config.TA
BUY = ("MUA_BREAKOUT", "MUA_NHIP_CHINH")
LABEL = {"MUA_BREAKOUT": "Mua: phá nền", "MUA_NHIP_CHINH": "Mua: nhịp chỉnh",
         "THEO_DOI": "Theo dõi", "TRANH": "Tránh"}


def levels(entry, atr_val):
    """Cắt lỗ = entry − 2 ATR, kẹp trong khoảng 4%-8% giá vào. Mục tiêu theo bội số rủi ro (R)."""
    risk = (atr_val or entry * 0.05) * T["atr_stop_mult"]
    risk = min(max(risk, entry * T["min_stop_pct"]), entry * T["max_stop_pct"])
    return dict(stop=entry - risk, target1=entry + T["rr_target1"] * risk, target2=entry + T["rr_target2"] * risk,
                risk=risk)


def size(nav, entry, risk):
    if not nav or not risk:
        return 0
    by_risk = nav * config.RISK_PER_TRADE / risk
    by_weight = nav * config.MAX_WEIGHT / entry
    return int(math.floor(min(by_risk, by_weight) / config.LOT) * config.LOT)


def market_state(db):
    b = dbm.bars(db, config.INDEX_SYMBOL, 260)
    if len(b) < 60:
        return dict(ok=True, known=False, text="Chưa có dữ liệu VN-Index")
    c = [x["close"] * (x.get("adj") or 1) for x in b]
    ma50 = ta.sma(c, 50)
    ma200 = ta.sma(c, 200)
    ok = c[-1] > ma50
    txt = f"VN-Index {c[-1]:,.0f} " + ("trên" if ok else "dưới") + f" MA50 ({ma50:,.0f})"
    if ma200:
        txt += f", " + ("trên" if c[-1] > ma200 else "dưới") + " MA200"
    return dict(ok=ok, known=True, text=txt, close=c[-1], ma50=ma50, ma200=ma200)


def evaluate(db, symbol, idx_bars, mkt, nav):
    raw = dbm.bars(db, symbol, 420)
    t = ta.analyze(raw, idx_bars)
    f = fa.analyze(db, symbol, raw[-1]["close"] if raw else None)
    if t is None:
        return None, f
    reasons, action = [], "THEO_DOI"
    fa_known = f["pct"] is not None
    fa_ok = fa_known and f["pct"] >= config.FA["rating_watch"]
    if not t["above_ma200"] or t["ma200_slope"] < -0.002:
        action = "TRANH"
        reasons.append("Giá dưới MA200 hoặc MA200 dốc xuống: xu hướng dài hạn xấu")
    elif not t["liquid_ok"]:
        reasons.append(f"Thanh khoản thấp (GTGD TB20 {t['value_avg20'] / 1e9:.1f} tỷ): khó thoát lệnh")
    else:
        setup = "MUA_BREAKOUT" if t["breakout"] and not t["extended"] else \
                "MUA_NHIP_CHINH" if t["pullback"] else None
        if setup:
            blockers = []
            if not fa_known:
                blockers.append("chưa có đủ dữ liệu FA")
            elif not fa_ok:
                blockers.append(f"điểm FA {f['pct'] * 100:.0f}% dưới ngưỡng {config.FA['rating_watch'] * 100:.0f}%")
            if not t["rs_ok"]:
                blockers.append("sức mạnh tương đối yếu hơn VN-Index")
            if not mkt["ok"]:
                blockers.append("thị trường chung dưới MA50")
            if f["flags"]:
                blockers.append("có cờ đỏ FA: " + "; ".join(f["flags"][:2]))
            if blockers:
                reasons.append("Có tín hiệu kỹ thuật nhưng " + ", ".join(blockers))
            else:
                action = setup
                reasons.append("Phá đỉnh nền " + f"{t['pivot']:,.0f} với khối lượng {t['vol_ratio']:.1f}x TB20"
                               if setup == "MUA_BREAKOUT" else
                               f"Hồi về vùng MA50 ({t['ma50']:,.0f}) trong xu hướng tăng, nến xanh, khối lượng đủ")
        elif t["extended"] and t["breakout"]:
            reasons.append("Đã vượt đỉnh nền hơn 5%: không đuổi giá, chờ nhịp chỉnh")
        elif t["trend_ok"]:
            reasons.append(f"Xu hướng tăng, chưa có điểm vào: chờ vượt {t['pivot']:,.0f} kèm khối lượng ≥ {T['vol_breakout']}x")
        else:
            reasons.append("Chưa đủ điều kiện xu hướng (cần giá > MA50, > MA200 và MA200 không dốc xuống)")
    entry = stop = t1 = t2 = qty = None
    if action in BUY:
        entry = t["close"] if action == "MUA_NHIP_CHINH" else max(t["close"], t["pivot"])
        lv = levels(entry, t["atr"])
        stop, t1, t2 = lv["stop"], lv["target1"], lv["target2"]
        qty = size(nav, entry, lv["risk"])
        reasons.append(f"Vùng mua {entry:,.0f}–{entry * 1.03:,.0f}; cắt lỗ {stop:,.0f} (−{lv['risk'] / entry * 100:.1f}%)")
    sig = dict(symbol=symbol, date=t["date"], action=action, fa_pct=f["pct"], fa_rating=f["rating"], entry=entry,
               stop=stop, target1=t1, target2=t2, size=qty, reasons=reasons, ta=t, fa=f)
    return sig, f


def exit_checks(pos, t, f, db):
    """Danh sách (mức độ, loại, nội dung) cho một vị thế đang giữ."""
    out = []
    close, avg = t["close"], pos["avg_cost"]
    stop0 = pos["stop"] or avg * (1 - T["max_stop_pct"])
    R = max(avg - stop0, avg * T["min_stop_pct"])
    bars = [b for b in dbm.bars(db, pos["symbol"], 420) if b["date"] >= (pos["opened"] or "")]
    hi = max((b["close"] * (b.get("adj") or 1) for b in bars), default=close)
    trail_on = close >= avg + R
    chand = hi - T["trail_mult"] * (t["atr"] or R / 2) if trail_on else None
    eff = max(stop0, chand or 0, avg if trail_on else 0)
    if close <= eff:
        out.append(("KHẨN", "EXIT_STOP", f"Giá {close:,.0f} chạm {'trailing stop' if eff > stop0 else 'cắt lỗ'} "
                                        f"{eff:,.0f}: BÁN toàn bộ theo kế hoạch"))
    if not t["above_ma200"] or (not t["above_ma50"] and (t["vol_ratio"] or 0) >= T["vol_breakout"]):
        out.append(("KHẨN", "EXIT_TREND", "Gãy xu hướng: " + ("thủng MA200" if not t["above_ma200"]
                                                          else "thủng MA50 với khối lượng lớn")))
    if close >= avg + T["rr_target1"] * R:
        out.append(("CHỐT LỜI", "TAKE_PROFIT", f"Đạt {T['rr_target1']:g}R (lãi {(close / avg - 1) * 100:.1f}%): chốt 1/3 vị thế, "
                                              f"dời cắt lỗ về hòa vốn {avg:,.0f}"))
    if trail_on and eff > stop0 and close > eff:
        out.append(("THÔNG TIN", "RAISE_STOP", f"Nâng cắt lỗ lên {eff:,.0f} (trailing {T['trail_mult']:g} ATR dưới đỉnh)"))
    if f["rating"] == "Bỏ qua" or any("âm" in x or "ICR" in x for x in f["flags"]):
        out.append(("CẢNH BÁO", "FA_REVIEW", "Luận điểm FA suy yếu (" + (f["rating"] if f["rating"] == "Bỏ qua" else "; ".join(f["flags"][:2])) + "): xem lại lý do nắm giữ"))
    elif any("PEG" in x for x in f["flags"]):
        out.append(("CẢNH BÁO", "VALUATION", "; ".join(x for x in f["flags"] if "PEG" in x) + ": cân nhắc chốt bớt"))
    if pos["weight"] > config.MAX_WEIGHT:
        out.append(("CẢNH BÁO", "OVERWEIGHT", f"Tỷ trọng {pos['weight'] * 100:.0f}% vượt mức tối đa {config.MAX_WEIGHT * 100:.0f}%: chốt bớt"))
    if t["at_floor"]:
        out.append(("KHẨN", "LIQUIDITY", "Giá sàn: rủi ro không bán được, chuẩn bị kế hoạch thoát"))
    return out, dict(stop=eff, trail_on=trail_on, R=R)


def add_alert(db, date, symbol, level, kind, msg):
    db.execute("INSERT INTO alerts(date,symbol,level,kind,message,created) VALUES(?,?,?,?,?,?) "
               "ON CONFLICT(date,symbol,kind) DO UPDATE SET message=excluded.message, level=excluded.level",
               (date, symbol, level, kind, msg, time.strftime("%Y-%m-%d %H:%M:%S")))


def fa_payload(f):
    return json.dumps(dict(period=f.get("period"), points=f.get("points"), max_points=f.get("max_points"),
                           flags=f.get("flags"), sector=f.get("sector"),
                           ratios=[dict(id=r["id"], name=r["name"], value=r["value"], score=r["score"],
                                        status=r["status"]) for r in f.get("ratios", [])]),
                      ensure_ascii=False)


def save_signal(db, sig):
    db.execute("INSERT INTO signals(symbol,date,action,fa_pct,fa_rating,entry,stop,target1,target2,size,reasons,ta,fa) "
               "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(symbol,date) DO UPDATE SET action=excluded.action,"
               "fa_pct=excluded.fa_pct,fa_rating=excluded.fa_rating,entry=excluded.entry,stop=excluded.stop,"
               "target1=excluded.target1,target2=excluded.target2,size=excluded.size,reasons=excluded.reasons,"
               "ta=excluded.ta,fa=excluded.fa",
               (sig["symbol"], sig["date"], sig["action"], sig["fa_pct"], sig["fa_rating"], sig["entry"], sig["stop"],
                sig["target1"], sig["target2"], sig["size"], json.dumps(sig["reasons"], ensure_ascii=False),
                json.dumps(sig["ta"], default=float), fa_payload(sig["fa"])))


def emit_alerts(db, sig, held):
    """Cảnh báo cho mã đang giữ (thoát lệnh) hoặc cơ hội mua mới."""
    s, t = sig["symbol"], sig["ta"]
    if s in held:
        alerts, _ = exit_checks(held[s], t, sig["fa"], db)
        for lvl, kind, msg in alerts:
            add_alert(db, sig["date"], s, lvl, kind, msg)
    elif sig["action"] in BUY:
        add_alert(db, sig["date"], s, "CƠ HỘI", sig["action"],
                  f"{LABEL[sig['action']]}: vùng {sig['entry']:,.0f}, cắt lỗ {sig['stop']:,.0f}, "
                  f"mục tiêu {sig['target1']:,.0f}/{sig['target2']:,.0f}, KL gợi ý {sig['size']:,} cp "
                  f"(rủi ro {config.RISK_PER_TRADE * 100:g}% vốn)")


def run_signals(db, symbols=None):
    """Đánh giá danh sách mã chỉ định (mặc định VN30) + mã đang giữ; lưu tín hiệu và sinh cảnh báo."""
    pf = portfolio.positions(db)
    held = {p["symbol"]: p for p in pf["positions"]}
    syms = list(dict.fromkeys((config.UNIVERSE if symbols is None else symbols) + list(held)))
    idx = dbm.bars(db, config.INDEX_SYMBOL, 300)
    mkt = market_state(db)
    dbm.set_meta(db, "market_text", mkt["text"])
    n = 0
    for s in syms:
        sig, f = evaluate(db, s, idx, mkt, pf["nav"])
        if not sig:
            continue
        save_signal(db, sig)
        emit_alerts(db, sig, held)
        n += 1
    db.commit()
    return n

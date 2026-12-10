"""Quét toàn thị trường theo phễu (rẻ → đắt):

  Toàn sàn (HOSE/HNX/UPCOM)
    → có đủ lịch sử giá (≥ 225 phiên)
    → đủ thanh khoản
    → đạt TA (xu hướng tăng + sức mạnh tương đối + phá nền hoặc nhịp chỉnh, không mua ở trần/sàn)
    → tải BCTC CHỈ cho các mã đó, chấm FA 7 chỉ tiêu
    → khuyến nghị mua (FA đủ điểm, thị trường chung không xấu, không có cờ đỏ)

TA chỉ cần bảng giá nên chạy được cho cả ~1.600 mã. BCTC phải tải từng mã nên chỉ làm cho tập đã rút gọn.
"""
import json

from . import config, db as dbm, portfolio, signals, ta

MIN_BARS = config.TA["ma_slow"] + 25      # = 225 phiên


def ta_pass(t):
    """Điều kiện TA để một mã được đưa sang bước FA."""
    setup = (t["breakout"] and not t["extended"]) or t["pullback"]
    return bool(setup and t["liquid_ok"] and t["trend_ok"] and t["rs_ok"] and not t["at_ceil"] and not t["at_floor"])


def universe_symbols(db):
    st = [s["symbol"] for s in dbm.stock_list(db) if s.get("exchange") in config.EXCHANGES]
    return st or list(config.UNIVERSE)


def run(db, fin_loader=None, mode="eod"):
    """Chạy phễu, lưu tín hiệu cho mã qua TA và mã đang giữ. fin_loader(db, symbols) tải BCTC, trả về danh sách lỗi."""
    pf = portfolio.positions(db)
    held = {p["symbol"]: p for p in pf["positions"]}
    syms = universe_symbols(db)
    idx = dbm.bars(db, config.INDEX_SYMBOL, 300)
    mkt = signals.market_state(db)
    dbm.set_meta(db, "market_text", mkt["text"])
    funnel = dict(universe=len(syms), with_data=0, liquid=0, trend=0, ta_pass=0, fa_checked=0, fa_pass=0, buy=0)
    cands, last_date = [], None
    for s in syms:
        raw = dbm.bars(db, s, 420)
        t = ta.analyze(raw, idx) if len(raw) >= MIN_BARS else None
        if not t:
            continue
        funnel["with_data"] += 1
        last_date = max(last_date or t["date"], t["date"])
        if not t["liquid_ok"]:
            continue
        funnel["liquid"] += 1
        funnel["trend"] += bool(t["trend_ok"])
        if ta_pass(t):
            cands.append((t.get("rs_63d") or 0.0, s))
    cands.sort(reverse=True)
    funnel["ta_pass"] = len(cands)
    picked = [s for _, s in cands[:config.SCREEN_MAX_CANDIDATES]]
    need = list(dict.fromkeys(picked + list(held)))
    errs = fin_loader(db, need) if (fin_loader and need) else []
    for s in need:
        sig, _ = signals.evaluate(db, s, idx, mkt, pf["nav"])
        if not sig:
            continue
        signals.save_signal(db, sig)
        signals.emit_alerts(db, sig, held)
        if s in picked:
            if sig["fa_pct"] is not None:
                funnel["fa_checked"] += 1
                funnel["fa_pass"] += sig["fa_pct"] >= config.FA["rating_watch"]
            funnel["buy"] += sig["action"] in signals.BUY and s not in held
    db.commit()
    funnel.update(date=last_date, mode=mode, market=mkt["text"], market_ok=mkt["ok"], fin_errors=len(errs))
    dbm.set_meta(db, "funnel", json.dumps(funnel, ensure_ascii=False))
    return funnel, errs

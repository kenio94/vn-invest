"""Danh mục: tính giá vốn bình quân, lãi/lỗ, tiền mặt, tỷ trọng từ nhật ký giao dịch."""
import re
import time

from . import config, db as dbm


def auto_fee(side, qty, price):
    v = qty * price
    return v * (config.FEE_BUY if side == "buy" else config.FEE_SELL + config.TAX_SELL)


def add_trade(db, date, symbol, side, qty, price, fee=None, stop=None, target=None, note=""):
    symbol, side = symbol.upper().strip(), side.lower()
    if side not in ("buy", "sell") or qty <= 0 or price <= 0:
        raise ValueError("Lệnh không hợp lệ: cần mua/bán, số lượng > 0 và giá > 0")
    if side == "sell":
        held = {p["symbol"]: p["qty"] for p in positions(db)["positions"]}
        if qty > held.get(symbol, 0) + 1e-9:
            raise ValueError(f"Bán {qty:g} {symbol} nhưng chỉ đang giữ {held.get(symbol, 0):g}")
    fee = auto_fee(side, qty, price) if fee in (None, "") else float(fee)
    db.execute("INSERT INTO trades(date,symbol,side,qty,price,fee,stop,target,note) VALUES(?,?,?,?,?,?,?,?,?)",
               (date, symbol, side, qty, price, fee, stop or None, target or None, note))
    db.commit()


def delete_trade(db, trade_id):
    db.execute("DELETE FROM trades WHERE id=?", (trade_id,))
    db.commit()


def capital(db):
    return float(dbm.get_meta(db, "capital", config.CAPITAL))


def positions(db):
    trades = dbm.rows(db, "SELECT * FROM trades ORDER BY date, id")
    book, realized, cash = {}, 0.0, capital(db)
    for t in trades:
        p = book.setdefault(t["symbol"], dict(symbol=t["symbol"], qty=0.0, cost=0.0, opened=None,
                                              stop=None, target=None))
        if t["side"] == "buy":
            if p["qty"] <= 1e-9:
                p.update(qty=0.0, cost=0.0, opened=t["date"], stop=None, target=None)
            p["qty"] += t["qty"]
            p["cost"] += t["qty"] * t["price"] + t["fee"]
            cash -= t["qty"] * t["price"] + t["fee"]
            p["stop"] = t["stop"] or p["stop"]
            p["target"] = t["target"] or p["target"]
        else:
            avg = p["cost"] / p["qty"] if p["qty"] else 0
            proceeds = t["qty"] * t["price"] - t["fee"]
            realized += proceeds - avg * t["qty"]
            p["cost"] -= avg * t["qty"]
            p["qty"] -= t["qty"]
            cash += proceeds
    out, mv_total = [], 0.0
    for p in book.values():
        if p["qty"] <= 1e-9:
            continue
        r = db.execute("SELECT date, close FROM prices WHERE symbol=? ORDER BY date DESC LIMIT 1",
                       (p["symbol"],)).fetchone()
        last = r["close"] if r else p["cost"] / p["qty"]
        mv = p["qty"] * last
        avg = p["cost"] / p["qty"]
        out.append(dict(symbol=p["symbol"], qty=p["qty"], avg_cost=avg, last=last, price_date=r["date"] if r else None,
                        market_value=mv, pnl=mv - p["cost"], pnl_pct=mv / p["cost"] - 1 if p["cost"] else 0,
                        opened=p["opened"], stop=p["stop"], target=p["target"]))
        mv_total += mv
    nav = cash + mv_total
    for p in out:
        p["weight"] = p["market_value"] / nav if nav else 0
    out.sort(key=lambda x: -x["market_value"])
    unreal = sum(p["pnl"] for p in out)
    return dict(positions=out, cash=cash, market_value=mv_total, nav=nav, realized=realized, unrealized=unreal,
                capital=capital(db), total_return=nav / capital(db) - 1 if capital(db) else 0)


# ---------------------------------------------------------------- nhập danh mục từ công ty chứng khoán
_SYM = re.compile(r"^[A-Z][A-Z0-9]{2,9}$")
_KEYS = dict(symbol=("mã", "ma ck", "ma", "symbol", "code", "cổ phiếu"),
             qty=("khối lượng", "khoi luong", "số lượng", "so luong", "kl", "sl", "qty", "tổng kl"),
             cost=("giá vốn", "gia von", "giá mua", "avg", "cost"))


def parse_number(x):
    """Đọc số kiểu Việt Nam (1.234.567 hoặc 1.234,5) lẫn kiểu Mỹ (1,234.5)."""
    s = re.sub(r"[^\d.,\-]", "", str(x).replace("\u00a0", ""))
    if not re.search(r"\d", s):
        raise ValueError(x)
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif "," in s:
        parts = s.split(",")
        s = s.replace(",", "") if all(len(q) == 3 for q in parts[1:]) else s.replace(",", ".")
    elif "." in s:
        parts = s.split(".")
        if len(parts) > 2 or (len(parts[-1]) == 3 and parts[0] not in ("0", "")):
            s = s.replace(".", "")
    return float(s)


def _split(line):
    if "\t" in line:
        return [c.strip() for c in line.split("\t")]
    if ";" in line:
        return [c.strip() for c in line.split(";")]
    return [c for c in re.split(r"[,\s]+", line.strip()) if c]


def parse_positions(text):
    """Trả về (danh sách (mã, số lượng, giá vốn), danh sách dòng bỏ qua).
    Có dòng tiêu đề (ngăn bằng Tab hoặc ';') thì nhận cột theo tên, không thì theo thứ tự: mã, khối lượng, giá vốn."""
    out, skipped, idx = [], [], None
    for line in (text or "").splitlines():
        if not line.strip():
            continue
        cells = _split(line)
        low = [c.lower() for c in cells]
        if idx is None and not any(c.upper() == c and _SYM.match(c) and len(cells) > 1 and
                                   re.search(r"\d", cells[1]) for c in cells[:1]):
            m = {k: next((i for i, c in enumerate(low) if any(w == c or w in c for w in ws)), None) for k, ws in _KEYS.items()}
            if None not in m.values() and len(set(m.values())) == 3:
                idx = m
                continue
        g = idx or dict(symbol=0, qty=1, cost=2)
        try:
            sym = cells[g["symbol"]].upper()
            qty, cost = parse_number(cells[g["qty"]]), parse_number(cells[g["cost"]])
            if not _SYM.match(sym) or qty <= 0 or cost <= 0:
                raise ValueError(line)
        except (ValueError, IndexError):
            skipped.append(line.strip())
            continue
        if cost < 1000:               # giá nhập theo nghìn đồng (95,5 → 95.500)
            cost *= 1000
        out.append((sym, qty, cost))
    return out, skipped


def import_positions(db, text, capital=None):
    """Thay toàn bộ vị thế đã nhập trước đó (ghi chú 'import') bằng danh sách mới. Lệnh nhập tay khác được giữ nguyên."""
    rows, skipped = parse_positions(text)
    if not rows:
        raise ValueError("Không đọc được dòng nào. Mỗi dòng cần: Mã, Khối lượng, Giá vốn (VD: FPT 1000 95500).")
    day = time.strftime("%Y-%m-%d")
    db.execute("DELETE FROM trades WHERE note='import'")
    for sym, qty, cost in rows:
        db.execute("INSERT INTO trades(date,symbol,side,qty,price,fee,stop,target,note) VALUES(?,?,?,?,?,?,?,?,?)",
                   (day, sym, "buy", qty, cost, 0.0, None, None, "import"))
    if capital:
        dbm.set_meta(db, "capital", float(capital))
    db.commit()
    return dict(imported=len(rows), skipped=skipped, cost=sum(q * c for _, q, c in rows))

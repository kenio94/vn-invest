"""Chỉ số cơ bản mở rộng cho từng mã (tổng quan, định giá, tăng trưởng, sức khỏe tài chính), tính từ BCTC quý + giá.

Mọi số tiền theo VNĐ. Số cổ phiếu ước tính = vốn góp / 10.000 (mệnh giá), chưa trừ cổ phiếu quỹ.
Không có trong dữ liệu công khai miễn phí (nên KHÔNG tính): P/E dự phóng, EPS năm sau/quý sau, tăng EPS 5 năm tới,
CAPE, số nhân viên, ngày IPO, ngày công bố KQKD sắp tới.
"""
from . import db as dbm, fa
from .fa import div, shift, ttm

# thứ tự cố định: fund.json ghi mảng giá trị theo đúng thứ tự này
KEYS = [
    "mcap", "ev", "np_ttm", "rev_ttm", "shares", "bvps", "cash_ps", "div_ps", "div_yield", "payout",
    "pe", "pb", "pc", "ps", "pfcf", "peg",
    "eps_ttm", "eps_yoy", "eps_qyoy", "eps_qoq", "rev_yoy", "rev_qyoy", "rev_qoq", "np_cagr3", "rev_cagr3",
    "gm", "nm", "roe", "roa",
    "current_ratio", "quick_ratio", "de", "debt_eq", "ltd_eq", "net_debt_eq", "icr",
]
PERIOD_KEY = "period"


def _growth(a, b):
    """(a-b)/|b|; None nếu thiếu hoặc b = 0."""
    if a is None or b in (None, 0):
        return None
    return (a - b) / abs(b)


def _cagr(a, b, years):
    return (a / b) ** (1 / years) - 1 if a and b and a > 0 and b > 0 else None


def _eps_series(s, shares):
    """EPS từng quý: ưu tiên số trên BCTC (lãi cơ bản/cp); thiếu thì LNST mẹ / số cổ phiếu."""
    rep = s.get("eps_reported") or {}
    if rep:
        return dict(rep)
    npar = s.get("net_profit_parent", {})
    return {p: v / shares[p] for p, v in npar.items() if shares.get(p)}


def _avg5(series, p):
    """Bình quân 5 mốc cuối quý (p, p-1 ... p-4). Thiếu mốc nào thì bỏ mốc đó; không có mốc nào → None."""
    vals = [series.get(shift(p, -i)) for i in range(5)]
    vals = [v for v in vals if v is not None]
    return sum(vals) / len(vals) if vals else None


def compute(db, symbol, price=None, s=None, sector=None):
    """Trả về dict KEYS → số (hoặc None) kèm 'period'. None nếu không có BCTC."""
    s = s if s is not None else fa.load(db, symbol)
    npar = s.get("net_profit_parent", {})
    if not npar:
        return None
    sector = sector or fa.sector_of(db, symbol)
    financial = sector in ("bank", "sec", "ins")
    p = max(npar)
    while p and ttm(npar, p) is None and fa.pk(p) > fa.pk(min(npar)):
        p = shift(p, -1)
    if ttm(npar, p) is None:
        return None
    out = {k: None for k in KEYS}
    out[PERIOD_KEY] = p
    if price is None:
        r = db.execute("SELECT close FROM prices WHERE symbol=? ORDER BY date DESC LIMIT 1", (symbol,)).fetchone()
        price = r["close"] if r else None

    eq_total, nci = s.get("equity_total", {}), s.get("nci", {})
    eq = {k: eq_total[k] - nci.get(k, 0) for k in eq_total}
    shares = {k: v / 10000 for k, v in s.get("paid_in_capital", {}).items()}
    sh = shares.get(p)
    # số cổ phiếu đang lưu hành theo VNDirect (đã tính cổ phiếu thưởng/phát hành sau ngày BCTC); không có thì ước từ vốn góp
    vnd = dbm.load_ratios(db, symbol)
    sh_now = vnd.get("shares")
    if sh_now and sh_now > 0:
        sh = sh_now
    rev, gp = s.get("revenue", {}), s.get("gross_profit", {})
    np_ttm, rev_ttm = ttm(npar, p), ttm(rev, p)
    eps_q = _eps_series(s, shares)
    eps_ttm, eps_ttm_1y = ttm(eps_q, p), ttm(eps_q, shift(p, -4))
    if sh_now and np_ttm is not None:
        eps_ttm = np_ttm / sh_now                    # EPS theo số cổ phiếu hiện tại, khớp với P/E và vốn hóa

    out.update(np_ttm=np_ttm, rev_ttm=rev_ttm, shares=sh, eps_ttm=eps_ttm)
    out["bvps"] = div(eq.get(p), sh)
    cash = s.get("cash", {}).get(p)
    out["cash_ps"] = div(cash, sh)

    # cổ tức tiền mặt 12 tháng (LCTT 'cổ tức đã trả', gồm cả phần trả cho cổ đông thiểu số → xấp xỉ)
    dv = ttm(s.get("div_paid", {}), p)
    if "div_yield" in vnd and price:                  # VNDirect: cổ tức công ty mẹ / thị giá (chính xác hơn LCTT)
        out["div_yield"] = vnd["div_yield"]
        out["div_ps"] = vnd["div_yield"] * price
        out["payout"] = div(out["div_ps"] * sh, np_ttm) if sh and np_ttm and np_ttm > 0 else None
    elif dv is not None:
        dv = abs(dv)
        out["div_ps"] = div(dv, sh)
        out["div_yield"] = div(out["div_ps"], price)
        out["payout"] = div(dv, np_ttm) if np_ttm and np_ttm > 0 else None

    # định giá
    if price:
        out["mcap"] = price * sh if sh else None
        out["pe"] = div(price, eps_ttm) if eps_ttm and eps_ttm > 0 else None
        out["pb"] = div(price, out["bvps"]) if out["bvps"] and out["bvps"] > 0 else None
        out["pc"] = div(price, out["cash_ps"]) if out["cash_ps"] and out["cash_ps"] > 0 else None
        out["ps"] = div(out["mcap"], rev_ttm) if rev_ttm and rev_ttm > 0 and not financial else None
        cfo, capex = ttm(s.get("cfo", {}), p), ttm(s.get("capex", {}), p)
        fcf = cfo + capex if cfo is not None and capex is not None else None
        out["pfcf"] = div(out["mcap"], fcf) if fcf and fcf > 0 and not financial else None

    # tăng trưởng
    out["eps_yoy"] = _growth(eps_ttm, eps_ttm_1y)
    out["eps_qyoy"] = _growth(eps_q.get(p), eps_q.get(shift(p, -4)))
    out["eps_qoq"] = _growth(eps_q.get(p), eps_q.get(shift(p, -1)))
    out["rev_yoy"] = _growth(rev_ttm, ttm(rev, shift(p, -4)))
    out["rev_qyoy"] = _growth(rev.get(p), rev.get(shift(p, -4)))
    out["rev_qoq"] = _growth(rev.get(p), rev.get(shift(p, -1)))
    out["np_cagr3"] = _cagr(np_ttm, ttm(npar, shift(p, -12)), 3)
    out["rev_cagr3"] = _cagr(rev_ttm, ttm(rev, shift(p, -12)), 3)
    g = out["np_cagr3"] if out["np_cagr3"] is not None else _growth(np_ttm, ttm(npar, shift(p, -4)))
    if out["pe"] and g and g > 0:
        out["peg"] = out["pe"] / (g * 100)

    # hiệu quả
    out["gm"] = None if financial else div(ttm(gp, p), rev_ttm)
    out["nm"] = None if financial else div(np_ttm, rev_ttm)
    # ROE theo chuẩn CFA: lợi nhuận công ty mẹ / vốn chủ công ty mẹ bình quân 5 mốc cuối quý (làm mượt mùa vụ).
    # VNDirect chia cùng lợi nhuận mẹ cho TỔNG vốn chủ (gồm cổ đông thiểu số) nên thấp hơn khi có nhiều thiểu số.
    out["roe"] = div(np_ttm, _avg5(eq, p))
    out["roa"] = div(np_ttm, _avg5(s.get("total_assets", {}), p))

    # sức khỏe tài chính (không áp dụng cho ngân hàng/chứng khoán/bảo hiểm)
    if not financial:
        ca, cl = s.get("current_assets", {}).get(p), s.get("current_liab", {}).get(p)
        out["current_ratio"] = div(ca, cl)
        inv = s.get("inventory", {}).get(p)
        out["quick_ratio"] = div(ca - inv, cl) if ca is not None and inv is not None else None
        e = eq_total.get(p)
        out["de"] = div(s.get("total_liab", {}).get(p), e)
        sd, ld = s.get("st_debt", {}).get(p), s.get("lt_debt", {}).get(p)
        if sd is not None or ld is not None:
            debt = (sd or 0) + (ld or 0)
            out["debt_eq"] = div(debt, e)
            out["ltd_eq"] = div(ld or 0, e)
            cash_all = (cash or 0) + s.get("st_invest", {}).get(p, 0)
            out["net_debt_eq"] = div(debt - cash_all, e)
            if price and out["mcap"]:
                out["ev"] = out["mcap"] + debt - cash_all
        pre, intr = ttm(s.get("pretax_profit", {}), p), ttm(s.get("interest_expense", {}), p)
        if pre is not None and intr and intr > 0:
            out["icr"] = (pre + intr) / intr
    return out


def pack(m, nd=4):
    """Danh sách giá trị theo KEYS, làm tròn gọn cho JSON (None giữ nguyên)."""
    def r(x):
        if x is None:
            return None
        return round(x, nd) if abs(x) < 1000 else round(x)
    return [r(m.get(k)) for k in KEYS]

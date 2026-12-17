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
    # bổ sung 12/2026 cho bộ lọc Peter Lynch / O'Neil / Buffett (chỉ thêm vào cuối để không lệch thứ tự cũ)
    "eps_cagr", "eps_cagr_n", "net_cash", "net_cash_mcap", "pe_xcash", "inv_gap", "inv_ta", "dio", "dio_chg",
    "rev_accel", "eps_g0", "eps_g1", "eps_g2", "roe_min", "roe_n", "gm_trend", "gm_first", "gm_ind",
    "pe_avg", "pe_avg_n", "fcf_np", "capex_np", "cf_n", "np_n", "np_down", "np_cagr_l",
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


def _qend(p):
    """'2026Q3' → '2026-09-30' (ngày cuối quý, khóa của bảng giá cuối quý)."""
    return p[:4] + {"1": "-03-31", "2": "-06-30", "3": "-09-30", "4": "-12-31"}[p[5]]


def _pos_growth(a, b):
    """Tăng trưởng chỉ khi kỳ gốc dương (kỳ gốc lỗ thì % tăng không có nghĩa)."""
    return (a - b) / b if a is not None and b is not None and b > 0 else None


def _annual(fn, p, years):
    """Giá trị theo năm (mốc 12 tháng lùi dần 4 quý) mới → cũ, dừng ở năm đầu tiên thiếu dữ liệu."""
    out = []
    for k in range(years):
        v = fn(shift(p, -4 * k))
        if v is None:
            break
        out.append(v)
    return out


def history(out, s, p, price, sh, eq, financial, qpx):
    """Chỉ tiêu nhiều năm cho các bộ lọc trường phái. EPS 'điều chỉnh' = LNST công ty mẹ / số CP hiện tại, nên
    tăng trưởng EPS = tăng trưởng LNST mẹ: loại méo do chia cổ tức bằng cổ phiếu (EPS trên BCTC cũ không được điều chỉnh)."""
    npar, rev, gp = s.get("net_profit_parent", {}), s.get("revenue", {}), s.get("gross_profit", {})
    npt = lambda q: ttm(npar, q)                       # noqa: E731
    np_ttm = npt(p)
    # tăng trưởng EPS kép 5 năm (đủ dữ liệu) hoặc 3 năm, dùng cho PEG và P/E điều chỉnh của Lynch
    for n in (5, 3):
        base = npt(shift(p, -4 * n))
        if base is not None:
            out["eps_cagr"], out["eps_cagr_n"] = _cagr(np_ttm, base, n), n
            break
    g = out["eps_cagr"]
    out["peg"] = out["pe"] / (g * 100) if out["pe"] and g and g > 0 else None
    # O'Neil A: EPS 12 tháng tăng mỗi năm trong 3 năm gần nhất
    for i in range(3):
        q = shift(p, -4 * i)
        out[f"eps_g{i}"] = _pos_growth(npt(q), npt(shift(q, -4)))
    # O'Neil C: doanh thu quý so cùng kỳ tăng tốc 3 quý liên tiếp
    rq = [_pos_growth(rev.get(shift(p, -i)), rev.get(shift(p, -i - 4))) for i in range(4)]
    if all(x is not None for x in rq):
        out["rev_accel"] = 1 if rq[0] > 0 and rq[0] > rq[1] > rq[2] > rq[3] else 0
    # Buffett 1: ROE từng năm (lợi nhuận mẹ 12 tháng / vốn chủ mẹ bình quân 5 mốc), tối đa 5 năm
    roes = _annual(lambda q: div(npt(q), _avg5(eq, q)), p, 5)
    if roes:
        out["roe_min"], out["roe_n"] = min(roes), len(roes)
    # Buffett 5: lợi nhuận 7–10 năm: số năm giảm và tăng trưởng kép
    nps = _annual(npt, p, 10)
    if len(nps) >= 2:
        out["np_n"] = len(nps)
        out["np_down"] = sum(1 for a, b in zip(nps, nps[1:]) if a < b)
        out["np_cagr_l"] = _cagr(nps[0], nps[-1], len(nps) - 1)
    # Buffett 3: P/E trung bình 3–5 năm của chính mã (giá cuối quý chưa điều chỉnh / EPS 12 tháng theo số CP lúc đó)
    shares = {k: v / 10000 for k, v in s.get("paid_in_capital", {}).items()}
    pes = []
    for i in range(20):
        q = shift(p, -i)
        px, e, n_ = qpx.get(_qend(q)), npt(q), shares.get(q)
        if px and e and e > 0 and n_:
            pe = px / (e / n_)
            if 0 < pe <= 100:                            # bỏ quý lợi nhuận gần 0 làm P/E vọt lên vô nghĩa
                pes.append(pe)
    if pes:
        out["pe_avg"], out["pe_avg_n"] = sum(pes) / len(pes), len(pes)
    if financial:
        return
    # Buffett 2: biên gộp 5 năm ổn định hoặc tăng
    gms = _annual(lambda q: div(ttm(gp, q), ttm(rev, q)), p, 5)
    if len(gms) >= 3:
        ys = gms[::-1]                                  # cũ → mới
        up = all(b >= a - 0.005 for a, b in zip(ys, ys[1:])) and ys[-1] > ys[0] + 0.002
        stable = max(ys) - min(ys) <= 0.05 and ys[-1] >= ys[0] - 0.01
        out["gm_trend"], out["gm_first"] = (1 if up else 0 if stable else -1), ys[0]
    # Buffett 4: dòng tiền tự do / lợi nhuận và capex / lợi nhuận, cộng dồn 3–5 năm
    cfo, capex = s.get("cfo", {}), s.get("capex", {})
    yrs = _annual(lambda q: (lambda a, b, c: (a, b, c) if None not in (a, b, c) else None)(
        ttm(cfo, q), ttm(capex, q), npt(q)), p, 5)
    if len(yrs) >= 3:
        snp = sum(y[2] for y in yrs)
        out["cf_n"] = len(yrs)
        if snp > 0:
            out["fcf_np"] = sum(y[0] + y[1] for y in yrs) / snp
            out["capex_np"] = sum(abs(y[1]) for y in yrs) / snp
    # Lynch 1: tiền mặt ròng = tiền + đầu tư tài chính ngắn hạn (gồm tiền gửi có kỳ hạn) − vay ngắn hạn − vay dài hạn
    cash, sti = s.get("cash", {}).get(p), s.get("st_invest", {}).get(p)
    sd, ld = s.get("st_debt", {}).get(p), s.get("lt_debt", {}).get(p)
    if cash is not None and (sd is not None or ld is not None or s.get("total_liab", {}).get(p) is not None):
        out["net_cash"] = cash + (sti or 0) - (sd or 0) - (ld or 0)
        out["net_cash_mcap"] = div(out["net_cash"], out["mcap"])
        eps = out["eps_ttm"]
        if price and sh and eps and eps > 0:
            out["pe_xcash"] = (price - out["net_cash"] / sh) / eps
    # Lynch 2: tồn kho so với doanh thu
    inv, ta_ = s.get("inventory", {}), s.get("total_assets", {}).get(p)
    if inv.get(p) is not None and ta_:
        out["inv_ta"] = inv[p] / ta_
        iy = _pos_growth(inv[p], inv.get(shift(p, -4)))
        if iy is not None and out["rev_yoy"] is not None:
            out["inv_gap"] = iy - out["rev_yoy"]

        def dio(q):
            a, b = inv.get(q), inv.get(shift(q, -4))
            r, g_ = ttm(rev, q), ttm(gp, q)
            cogs = r - g_ if r is not None and g_ is not None else None
            return (a + b) / 2 / cogs * 365 if a is not None and b is not None and cogs and cogs > 0 else None
        d0, d1 = dio(p), dio(shift(p, -4))
        out["dio"] = d0
        out["dio_chg"] = d0 / d1 - 1 if d0 is not None and d1 else None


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
    # PEG: tính trong history() theo tăng trưởng EPS kép 3–5 năm (không dùng tăng trưởng 1 năm, không áp cho DN lỗ)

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
    history(out, s, p, price, sh, eq, financial, dbm.load_qpx(db, symbol))
    return out


def pack(m, nd=4):
    """Danh sách giá trị theo KEYS, làm tròn gọn cho JSON (None giữ nguyên)."""
    def r(x):
        if x is None:
            return None
        return round(x, nd) if abs(x) < 1000 else round(x)
    return [r(m.get(k)) for k in KEYS]

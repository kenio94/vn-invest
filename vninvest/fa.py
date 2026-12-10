"""Chấm điểm cơ bản (FA) 7 chỉ tiêu cho cá nhân, tính từ BCTC quý.

Quy ước: mọi số liệu theo VNĐ; kỳ là 'YYYYQn'; TTM = tổng 4 quý liên tiếp gần nhất.
Mỗi chỉ tiêu chấm 0/1/2 điểm. Điểm tổng = tổng điểm / (2 x số chỉ tiêu tính được).
"""
from . import config, db as dbm

TH = config.FA


# ---------- tiện ích kỳ
def pk(p):
    return int(p[:4]) * 4 + int(p[5]) - 1


def shift(p, n):
    k = pk(p) + n
    return f"{k // 4}Q{k % 4 + 1}"


def load(db, symbol):
    s = {}
    for r in dbm.rows(db, "SELECT period,key,value FROM fin WHERE symbol=?", (symbol,)):
        s.setdefault(r["key"], {})[r["period"]] = r["value"]
    return s


def decumulate(series):
    """Chuyển số lũy kế từ đầu năm sang số của riêng từng quý."""
    out = {}
    for p, v in series.items():
        if p[5] == "1":
            out[p] = v
        else:
            prev = series.get(shift(p, -1))
            if prev is not None:
                out[p] = v - prev
    return out


def ttm(series, p):
    vals = [series.get(shift(p, -i)) for i in range(4)]
    return None if any(v is None for v in vals) else sum(vals)


def avg2(series, p):
    a, b = series.get(p), series.get(shift(p, -4))
    if a is None:
        return None
    return (a + b) / 2 if b is not None else a


def div(a, b):
    return None if a is None or b in (None, 0) else a / b


def pct(x, d=1):
    return None if x is None else round(x * 100, d)


# ---------- phương pháp (hiển thị trong UI và README)
METHODS = [
    dict(id=1, name="Tăng trưởng lợi nhuận (EPS)",
         formula="g = (LNST mẹ TTM / LNST mẹ TTM cách 12 quý)^(1/3) − 1; nếu thiếu dữ liệu dùng so với cùng kỳ (YoY)",
         sources="KQKD: 'Lợi nhuận sau thuế của công ty mẹ' (4 quý gần nhất, các kỳ trước)",
         scoring="2đ: g ≥ 15%/năm và YoY ≥ 0 · 1đ: g ≥ 8% · 0đ: còn lại",
         adjust="Cần loại lợi nhuận bất thường (thoái vốn, hoàn nhập dự phòng): app chưa tự loại, hãy đọc thuyết minh."),
    dict(id=2, name="ROE (kèm ROA)",
         formula="ROE = LNST mẹ TTM / VCSH mẹ bình quân (đầu-cuối 4 quý); ROA = LNST TTM / Tổng tài sản bình quân",
         sources="KQKD + CĐKT: 'Vốn chủ sở hữu', 'Lợi ích cổ đông không kiểm soát', 'Tổng cộng tài sản'",
         scoring="2đ: ROE ≥ 15% và ROA ≥ 5% (ngân hàng ≥ 1%) · 1đ: ROE ≥ 10% · 0đ: còn lại",
         adjust="VCSH mẹ = VCSH − lợi ích CĐ không kiểm soát (xấp xỉ). ROE cao nhờ đòn bẩy bị ROA kéo xuống."),
    dict(id=3, name="Định giá: P/E và PEG (P/B cho ngân hàng)",
         formula="EPS TTM = LNST mẹ TTM / số CP; P/E = Giá / EPS; PEG = P/E / (g x 100); P/B = Giá / (VCSH mẹ / số CP)",
         sources="Giá đóng cửa mới nhất; số CP = Vốn góp chủ sở hữu / 10.000 (mệnh giá); KQKD",
         scoring="2đ: PEG ≤ 1 · 1đ: PEG ≤ 1,5 · 0đ: PEG > 1,5 hoặc tăng trưởng ≤ 0. Ngân hàng: P/B > 3 trần 1đ",
         adjust="Số CP suy từ vốn góp với giả định mệnh giá 10.000đ, chưa trừ cổ phiếu quỹ → EPS có thể lệch nhẹ."),
    dict(id=4, name="Đòn bẩy và khả năng trả lãi",
         formula="Nợ ròng/VCSH = (Vay NH + Vay DH − Tiền − ĐT TC ngắn hạn) / VCSH; ICR = EBIT TTM / Chi phí lãi vay TTM, EBIT = LNTT + lãi vay",
         sources="CĐKT: vay ngắn/dài hạn, tiền, đầu tư tài chính ngắn hạn; KQKD: LNTT, chi phí lãi vay",
         scoring="2đ: Nợ ròng/VCSH ≤ 0,5 và ICR ≥ 5 · 1đ: ≤ 1 và ICR ≥ 3 · 0đ: còn lại",
         adjust="Không áp dụng cho ngân hàng/bảo hiểm/chứng khoán. Chưa tính nợ trái phiếu nếu nguồn không tách riêng."),
    dict(id=5, name="Chất lượng dòng tiền",
         formula="CFO/LNST = CFO TTM / LNST mẹ TTM; FCF = CFO TTM + Chi mua sắm TSCĐ TTM (capex mang dấu âm)",
         sources="LCTT: 'Lưu chuyển tiền thuần từ hoạt động kinh doanh', 'Tiền chi để mua sắm TSCĐ'",
         scoring="2đ: CFO/LNST ≥ 0,8 · 1đ: ≥ 0,5 · 0đ: còn lại hoặc CFO âm",
         adjust="LCTT quý lấy từ VNDirect là số từng quý (đã kiểm chứng) nên cộng 4 quý; nếu nguồn khác trả lũy kế, đặt config.CF_CUMULATIVE=True. Không áp dụng cho ngân hàng, chứng khoán, bảo hiểm."),
    dict(id=6, name="Biên lợi nhuận và chất lượng doanh thu",
         formula="Biên gộp TTM = LN gộp TTM / Doanh thu TTM so với cùng kỳ; tăng HTK và phải thu so với tăng doanh thu (YoY)",
         sources="KQKD: doanh thu thuần, lợi nhuận gộp; CĐKT: hàng tồn kho, phải thu ngắn hạn",
         scoring="2đ: biên giảm không quá 0,5đ%, HTK và phải thu tăng không vượt DT quá 10đ% · 1đ: 2đ% và 20đ% · 0đ: còn lại",
         adjust="Ngân hàng dùng NIM, nợ xấu, bao phủ nợ xấu, CAR: app CHƯA tính (xem 'chưa tính được')."),
    dict(id=7, name="Quản trị và pha loãng",
         formula="Pha loãng = Số CP kỳ này / Số CP cách 4 quý − 1; cộng 3 cờ nhập tay: kiểm toán chấp nhận toàn phần, giao dịch bên liên quan nhỏ, nội bộ không bán ra ồ ạt",
         sources="Vốn góp chủ sở hữu (CĐKT); 3 cờ do bạn tick sau khi đọc BCTC kiểm toán/CBTT",
         scoring="2đ: pha loãng ≤ 5% và 3 cờ đều OK · 1đ: pha loãng ≤ 10% và chưa tick đủ · 0đ: pha loãng > 10% hoặc có cờ xấu",
         adjust="Không có API chuẩn cho kiểm toán/giao dịch bên liên quan/nội bộ → phải nhập tay; chưa tick thì tối đa 1đ."),
]

NOT_COMPUTED = [
    "Ngân hàng: NIM, tỷ lệ nợ xấu (NPL), bao phủ nợ xấu, CAR, CASA, CIR, tăng trưởng tín dụng. API công khai không trả chuẩn; cần nhập tay hoặc CSV.",
    "Chứng khoán/bảo hiểm: chỉ chấm tăng trưởng, ROE, định giá, pha loãng; đòn bẩy, dòng tiền và biên gộp bị bỏ qua.",
    "Lợi nhuận bất thường, giao dịch bên liên quan, ý kiến kiểm toán, nội bộ mua/bán: nhập tay ở chỉ tiêu 7.",
    "Số cổ phiếu lưu hành thực (trừ cổ phiếu quỹ) và P/E lịch sử của chính công ty: dùng xấp xỉ từ vốn góp / 10.000.",
    "Dự phóng lợi nhuận của analyst (forward P/E, earnings revisions): không có nguồn miễn phí đáng tin.",
]


def sector_of(db, symbol):
    """Nhóm ngành: cấu hình tay > danh sách mã niêm yết > phi tài chính."""
    if symbol in config.SECTOR:
        return config.SECTOR[symbol]
    r = db.execute("SELECT sector FROM stocks WHERE symbol=?", (symbol,)).fetchone()
    return (r["sector"] if r and r["sector"] else "non")


def _score(i, name, value, pts, note="", status="ok", detail=None):
    return dict(id=i, name=name, value=value, score=pts, note=note, status=status, detail=detail or {})


def analyze(db, symbol, price=None):
    s = load(db, symbol)
    sector = sector_of(db, symbol)
    financial = sector in ("bank", "sec", "ins")
    res = dict(symbol=symbol, sector=sector, period=None, ratios=[], flags=[], pct=None,
               rating="Thiếu dữ liệu", points=0, max_points=0)
    npar = s.get("net_profit_parent", {})
    if not npar:
        return res
    p = max(npar)
    # chỉ dùng kỳ mới nhất có đủ 4 quý liền
    while p and ttm(npar, p) is None and pk(p) > pk(min(npar)):
        p = shift(p, -1)
    res["period"] = p
    if ttm(npar, p) is None:
        return res
    if price is None:
        r = db.execute("SELECT close FROM prices WHERE symbol=? ORDER BY date DESC LIMIT 1", (symbol,)).fetchone()
        price = r["close"] if r else None

    np_ttm = ttm(npar, p)
    eq_total, nci, ta = s.get("equity_total", {}), s.get("nci", {}), s.get("total_assets", {})
    eq = {k: eq_total[k] - nci.get(k, 0) for k in eq_total}
    shares = {k: v / 10000 for k, v in s.get("paid_in_capital", {}).items()}

    # 1. tăng trưởng
    base4, base12 = ttm(npar, shift(p, -4)), ttm(npar, shift(p, -12))
    yoy = div(np_ttm - base4, abs(base4)) if base4 else None
    cagr = (np_ttm / base12) ** (1 / 3) - 1 if base12 and base12 > 0 and np_ttm > 0 else None
    g = cagr if cagr is not None else yoy
    if g is None:
        r1 = _score(1, METHODS[0]["name"], None, None, "Thiếu dữ liệu ≥ 5 quý", "na")
    else:
        pts = 2 if (g >= TH["growth_good"] and (yoy is None or yoy >= 0)) else 1 if g >= TH["growth_ok"] else 0
        r1 = _score(1, METHODS[0]["name"], f"CAGR 3 năm {pct(cagr)}% · YoY {pct(yoy)}%" if cagr is not None
                    else f"YoY {pct(yoy)}%", pts, detail=dict(np_ttm=np_ttm, cagr=cagr, yoy=yoy))
    res["ratios"].append(r1)

    # 2. ROE / ROA
    roe = div(np_ttm, avg2(eq, p))
    roa = div(np_ttm, avg2(ta, p))
    if roe is None:
        r2 = _score(2, METHODS[1]["name"], None, None, "Thiếu vốn chủ sở hữu", "na")
    else:
        roa_min = TH["roa_good_bank"] if sector == "bank" else TH["roa_good"]
        pts = 2 if roe >= TH["roe_good"] and (roa is None or roa >= roa_min) else 1 if roe >= TH["roe_ok"] else 0
        r2 = _score(2, METHODS[1]["name"], f"ROE {pct(roe)}% · ROA {pct(roa)}%", pts, detail=dict(roe=roe, roa=roa))
    res["ratios"].append(r2)

    # 3. định giá
    sh = shares.get(p)
    eps = div(np_ttm, sh)
    pe = div(price, eps)
    peg = pe / (g * 100) if pe and g and g > 0 else None
    pb = div(price, div(eq.get(p), sh))
    if pe is None:
        r3 = _score(3, METHODS[2]["name"], None, None, "Thiếu giá hoặc số cổ phiếu", "na")
    else:
        if peg is None:
            pts, note = 0, "Tăng trưởng ≤ 0 → PEG không có nghĩa"
        else:
            pts = 2 if peg <= TH["peg_good"] else 1 if peg <= TH["peg_ok"] else 0
            note = ""
        if sector == "bank" and pb and pb > TH["pb_bank_max"]:
            pts = min(pts, 1)
            note = "P/B cao"
        val = f"P/E {pe:.1f} · PEG {peg:.2f}" if peg else f"P/E {pe:.1f} · PEG n/a"
        if sector == "bank" and pb:
            val += f" · P/B {pb:.2f}"
        r3 = _score(3, METHODS[2]["name"], val, pts, note, detail=dict(eps=eps, pe=pe, peg=peg, pb=pb, price=price))
        if peg and peg > 2:
            res["flags"].append(f"PEG {peg:.1f} > 2: định giá đắt so với tăng trưởng")
    res["ratios"].append(r3)

    # 4. đòn bẩy
    if financial:
        res["ratios"].append(_score(4, METHODS[3]["name"], None, None, "Không áp dụng cho nhóm tài chính", "na"))
    else:
        debt = [s.get("st_debt", {}).get(p), s.get("lt_debt", {}).get(p)]
        cash = s.get("cash", {}).get(p)
        if cash is None or (debt[0] is None and debt[1] is None) or eq.get(p) in (None, 0):
            res["ratios"].append(_score(4, METHODS[3]["name"], None, None, "Thiếu vay/tiền/VCSH", "na"))
        else:
            nd = sum(d for d in debt if d) - cash - s.get("st_invest", {}).get(p, 0)
            nde = nd / eq[p]
            ebit = ttm({k: s["pretax_profit"].get(k, 0) + s.get("interest_expense", {}).get(k, 0)
                        for k in s.get("pretax_profit", {})}, p) if s.get("pretax_profit") else None
            intr = ttm(s.get("interest_expense", {}), p)
            icr = (ebit / intr) if ebit is not None and intr and intr > 0 else (99.0 if ebit and ebit > 0 else None)
            pts = 2 if nde <= TH["nde_good"] and (icr or 0) >= TH["icr_good"] else \
                1 if nde <= TH["nde_ok"] and (icr or 0) >= TH["icr_ok"] else 0
            res["ratios"].append(_score(4, METHODS[3]["name"],
                                        f"Nợ ròng/VCSH {nde:.2f} · ICR {'>50' if icr and icr > 50 else f'{icr:.1f}' if icr else 'n/a'}",
                                        pts, detail=dict(nde=nde, icr=icr)))
            if icr is not None and icr < 1.5:
                res["flags"].append(f"ICR {icr:.1f} < 1,5: lợi nhuận khó trang trải lãi vay")

    # 5. dòng tiền
    if financial:
        res["ratios"].append(_score(5, METHODS[4]["name"], None, None,
                                    "Không áp dụng cho ngân hàng/chứng khoán/bảo hiểm (dòng tiền bị chi phối bởi cho vay, danh mục đầu tư)", "na"))
    else:
        cfo_s = s.get("cfo", {})
        cap_s = s.get("capex", {})
        if config.CF_CUMULATIVE:
            cfo_s, cap_s = decumulate(cfo_s), decumulate(cap_s)
        cfo = ttm(cfo_s, p)
        if cfo is None:
            res["ratios"].append(_score(5, METHODS[4]["name"], None, None, "Thiếu LCTT 4 quý", "na"))
        else:
            ratio = div(cfo, np_ttm) if np_ttm > 0 else None
            capex = ttm(cap_s, p)
            fcf = cfo + capex if capex is not None else None
            pts = 0 if (cfo < 0 or ratio is None) else 2 if ratio >= TH["cfo_good"] else 1 if ratio >= TH["cfo_ok"] else 0
            res["ratios"].append(_score(5, METHODS[4]["name"],
                                        (f"CFO/LNST {ratio:.2f}" if ratio is not None else "LNST ≤ 0: không tính CFO/LNST")
                                        + (f" · FCF {fcf / 1e9:,.0f} tỷ" if fcf is not None else ""),
                                        pts, detail=dict(cfo=cfo, fcf=fcf, ratio=ratio)))
            if cfo < 0:
                res["flags"].append("CFO TTM âm: lãi trên sổ sách nhưng không có tiền")

    # 6. biên và chất lượng doanh thu
    if financial:
        res["ratios"].append(_score(6, METHODS[5]["name"], None, None, "Không áp dụng cho nhóm tài chính", "na"))
    else:
        rev, gp = s.get("revenue", {}), s.get("gross_profit", {})
        rt, gt, rt4, gt4 = ttm(rev, p), ttm(gp, p), ttm(rev, shift(p, -4)), ttm(gp, shift(p, -4))
        if None in (rt, gt, rt4, gt4) or rt == 0 or rt4 == 0:
            res["ratios"].append(_score(6, METHODS[5]["name"], None, None, "Thiếu doanh thu/lợi nhuận gộp 8 quý", "na"))
        else:
            gm, gm4 = gt / rt, gt4 / rt4
            drev = rt / rt4 - 1
            ginv = div(s.get("inventory", {}).get(p), s.get("inventory", {}).get(shift(p, -4)))
            grec = div(s.get("receivables", {}).get(p), s.get("receivables", {}).get(shift(p, -4)))
            gap_i = (ginv - 1 - drev) if ginv is not None else 0
            gap_r = (grec - 1 - drev) if grec is not None else 0
            dm, gap = gm - gm4, max(gap_i, gap_r)
            pts = 2 if dm >= TH["gm_drop_good"] and gap <= TH["wc_gap_good"] else \
                1 if dm >= TH["gm_drop_ok"] and gap <= TH["wc_gap_ok"] else 0
            res["ratios"].append(_score(6, METHODS[5]["name"],
                                        f"Biên gộp {pct(gm)}% ({pct(dm):+}đ%) · HTK−DT {pct(gap_i):+}đ% · Phải thu−DT {pct(gap_r):+}đ%",
                                        pts, detail=dict(gm=gm, dm=dm, gap_inv=gap_i, gap_rec=gap_r, drev=drev)))
            if gap_i > 0.3:
                res["flags"].append("Hàng tồn kho tăng nhanh hơn doanh thu > 30đ%")

    # 7. quản trị và pha loãng
    dil = None
    if shares.get(p) and shares.get(shift(p, -4)):
        dil = shares[p] / shares[shift(p, -4)] - 1
    m = db.execute("SELECT * FROM manual WHERE symbol=?", (symbol,)).fetchone()
    flags = [m[k] for k in ("audit_clean", "related_ok", "insider_ok")] if m else [None, None, None]
    bad = any(f == 0 for f in flags)
    allok = all(f == 1 for f in flags)
    if dil is None and m is None:
        r7 = _score(7, METHODS[6]["name"], None, None, "Thiếu số cổ phiếu và chưa nhập cờ quản trị", "na")
    else:
        if bad or (dil is not None and dil > TH["dilution_bad"]):
            pts = 0
        elif dil is not None and dil <= TH["dilution_ok"] and allok:
            pts = 2
        else:
            pts = 1
        txt = (f"Pha loãng {pct(dil)}%" if dil is not None else "Pha loãng n/a") + \
              (" · cờ quản trị: " + ("đủ OK" if allok else "có cờ xấu" if bad else "chưa tick đủ"))
        r7 = _score(7, METHODS[6]["name"], txt, pts, "Tick đủ 3 cờ để đạt 2đ" if not allok and not bad else "",
                    detail=dict(dilution=dil, manual=flags))
        if bad:
            res["flags"].append("Có cờ quản trị xấu do bạn đánh dấu")
    res["ratios"].append(r7)

    if np_ttm <= 0:
        res["flags"].append("LNST mẹ TTM ≤ 0")

    avail = [r for r in res["ratios"] if r["score"] is not None]
    res["points"] = sum(r["score"] for r in avail)
    res["max_points"] = 2 * len(avail)
    if len(avail) >= 4:
        res["pct"] = res["points"] / res["max_points"]
        res["rating"] = "Ứng viên" if res["pct"] >= TH["rating_candidate"] else \
            "Theo dõi" if res["pct"] >= TH["rating_watch"] else "Bỏ qua"
    else:
        res["rating"] = "Thiếu dữ liệu"
    return res

"""Ánh xạ tên khoản mục BCTC (tiếng Việt chuẩn TT200/TT49 + tiếng Anh) sang khóa chuẩn của app.

Tên khoản mục trong BCTC Việt Nam do Bộ Tài chính quy định nên khá ổn định; tuy nhiên
mỗi nguồn dữ liệu đặt tên hơi khác. Nếu một khóa không khớp, chạy:
    python -m vninvest.cli probe-fin FPT
để xem các khoản mục chưa khớp rồi bổ sung regex vào PATTERNS bên dưới.
"""
import re

# key chuẩn -> danh sách regex theo thứ tự ưu tiên (khớp trên chuỗi đã chuẩn hóa chữ thường)
PATTERNS = {
    "revenue": [r"^doanh thu thuần về bán hàng và cung cấp dịch vụ$", r"^doanh thu thuần", r"^net revenue", r"^net sales"],
    "gross_profit": [r"^lợi nhuận gộp về bán hàng và cung cấp dịch vụ$", r"^lợi nhuận gộp", r"^gross profit"],
    "pretax_profit": [r"^tổng lợi nhuận kế toán trước thuế", r"^lợi nhuận trước thuế", r"^profit before tax", r"^net profit before tax"],
    "net_profit_parent": [
        r"lợi nhuận sau thuế.*(công ty|ngân hàng|cổ đông).*mẹ", r"lợi nhuận.*thuộc về cổ đông.*mẹ",
        r"net profit.*(parent|shareholders of the parent)", r"profit after tax.*parent",
        r"^lợi nhuận sau thuế thu nhập doanh nghiệp$", r"^lợi nhuận sau thuế$", r"^net profit after tax$"],
    "interest_expense": [r"^trong đó: chi phí lãi vay", r"^chi phí lãi vay", r"^interest expenses?$", r"^of which: interest expenses?"],
    "cfo": [r"^lưu chuyển tiền thuần từ hoạt động kinh doanh", r"net cash.*operating activities"],
    "capex": [r"^tiền chi để mua sắm, xây dựng tscđ", r"^tiền chi để mua sắm", r"purchase of fixed assets", r"purchases? of property"],
    "equity_total": [r"^vốn chủ sở hữu$", r"^tổng vốn chủ sở hữu", r"^owners'? equity$", r"^total equity"],
    "nci": [r"^lợi ích (của )?cổ đông không kiểm soát", r"^non-?controlling interests?"],
    "total_assets": [r"^tổng cộng tài sản", r"^tổng tài sản", r"^total assets"],
    "st_debt": [r"^vay và nợ thuê tài chính ngắn hạn", r"^vay ngắn hạn", r"^short-term borrowings"],
    "lt_debt": [r"^vay và nợ thuê tài chính dài hạn", r"^vay dài hạn", r"^long-term borrowings"],
    "cash": [r"^tiền và các khoản tương đương tiền$", r"^cash and cash equivalents$"],
    "st_invest": [r"^đầu tư tài chính ngắn hạn", r"^short-term investments?"],
    "inventory": [r"^hàng tồn kho$", r"^inventor(y|ies)$"],
    "receivables": [r"^các khoản phải thu ngắn hạn", r"^phải thu ngắn hạn của khách hàng", r"^short-term receivables"],
    "paid_in_capital": [r"^vốn góp của chủ sở hữu", r"^vốn điều lệ", r"^vốn cổ phần", r"^paid-?in capital", r"^common shares"],
}
# Ánh xạ theo MÃ KHOẢN MỤC (itemCode) của VNDirect finfo - đã đối chiếu với dữ liệu thật của FPT (doanh nghiệp
# thường, modelType 1/2/3), VCB (ngân hàng, 101/102/103) và SSI (chứng khoán, 89/90/91): cùng mã = cùng ý nghĩa.
# Danh sách theo thứ tự ưu tiên; khoản mục chỉ có ở một số loại hình sẽ tự bỏ qua khi thiếu.
CODE_KEYS = {
    "revenue": [21001],                 # Doanh thu thuần
    "gross_profit": [23100],            # Lợi nhuận gộp
    "pretax_profit": [23800],           # Lợi nhuận kế toán trước thuế
    "net_profit_parent": [23000, 23003],  # LNST của công ty mẹ (dự phòng: LNST chung)
    "interest_expense": [22510, 22509],  # Chi phí lãi vay
    "cfo": [32000],                     # Lưu chuyển tiền thuần từ HĐKD
    "capex": [32100, 610006],           # Mua sắm TSCĐ (âm)
    "equity_total": [14000],            # Vốn chủ sở hữu (đã gồm lợi ích cổ đông không kiểm soát)
    "nci": [14240],                     # Lợi ích cổ đông không kiểm soát
    "total_assets": [12700],            # Tổng cộng tài sản
    "st_debt": [13110],                 # Vay và nợ ngắn hạn
    "lt_debt": [13340],                 # Vay và nợ dài hạn
    "cash": [11100],                    # Tiền và tương đương tiền
    "st_invest": [11200],               # Đầu tư tài chính ngắn hạn
    "inventory": [11400],               # Hàng tồn kho
    "receivables": [11300],             # Các khoản phải thu ngắn hạn
    "paid_in_capital": [14110],         # Vốn góp
    "current_assets": [11000],          # Tài sản ngắn hạn
    "current_liab": [13100],            # Nợ ngắn hạn
    "total_liab": [13000],              # Nợ phải trả
    "eps_reported": [23001],            # Lãi cơ bản trên cổ phiếu (theo BCTC, đồng/cp)
    "div_paid": [33600],                # Cổ tức, lợi nhuận đã trả cho chủ sở hữu (LCTT, âm)
}
_CODE_INDEX = {int(c): (k, i) for k, cs in CODE_KEYS.items() for i, c in enumerate(cs)}


def all_codes():
    """Mọi itemCode cần lấy (đã sắp xếp, không trùng)."""
    return sorted(_CODE_INDEX)


def match_code(code):
    """itemCode -> (khóa chuẩn, độ ưu tiên) hoặc (None, None)."""
    try:
        return _CODE_INDEX.get(int(float(code)), (None, None))
    except (TypeError, ValueError):
        return None, None


_COMPILED = {k: [re.compile(p) for p in v] for k, v in PATTERNS.items()}
_PREFIX = re.compile(r"^[\s\divxlc]*[\.\)\-:]+\s*", re.I)


def normalize(name):
    s = (name or "").strip().lower()
    s = _PREFIX.sub("", s)
    return re.sub(r"\s+", " ", s)


def match(*names):
    """Trả về (key, độ ưu tiên) cho tên đầu tiên khớp, hoặc (None, None)."""
    best = (None, 99)
    for n in names:
        s = normalize(n)
        if not s:
            continue
        for key, pats in _COMPILED.items():
            for i, p in enumerate(pats):
                if p.search(s) and i < best[1]:
                    best = (key, i)
    return best if best[0] else (None, None)

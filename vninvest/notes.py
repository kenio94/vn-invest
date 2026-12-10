"""Đọc THUYẾT MINH báo cáo tài chính từ file PDF công bố, tóm tắt theo quy tắc.

Nguồn miễn phí duy nhất có thuyết minh là chính file BCTC (PDF) mà doanh nghiệp công bố.
Kho file tĩnh của Vietstock cho tải trực tiếp, không cần tài khoản:
  https://static2.vietstock.vn/data/{HOSE|HNX|UPCOM}/{năm}/BCTC/VN/QUY {q}/{MÃ}_Baocaotaichinh_Q{q}_{năm}_{Hopnhat|Congtyme}.pdf
Không có API cấu trúc cho thuyết minh, nên app làm như sau:
  1. Tải PDF (quý mới nhất, hợp nhất trước, công ty mẹ sau).
  2. Nếu PDF có lớp chữ tốt → dùng luôn; nếu lớp chữ hỏng hoặc là ảnh scan → OCR tesseract tiếng Việt.
  3. Tìm các mục thuyết minh quan trọng (phải thu, hàng tồn kho, XDCB dở dang, vay, phải trả,
     dự phòng, bên liên quan, sự kiện sau ngày kết thúc kỳ) và các dòng số liệu "tên  cuối kỳ  đầu năm".
  4. Đối chiếu tổng, so sánh với đầu năm và tạo cảnh báo bằng quy tắc cố định.
Không dùng mô hình ngôn ngữ nên tóm tắt là trích xuất, số OCR có thể sai vài chữ số.
"""
import os
import re
import shutil
import subprocess
import tempfile
import time
import unicodedata
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

import requests

from . import db as dbm

STORE = "https://static2.vietstock.vn/data/{ex}/{y}/BCTC/VN/QUY {q}/{sym}_Baocaotaichinh_Q{q}_{y}_{kind}.pdf"
KINDS = ("Hopnhat", "Congtyme")
MAX_PAGES = 90
MAX_BYTES = 40 * 1024 * 1024
UA = {"User-Agent": "Mozilla/5.0 (vn-invest)"}


# ---------------------------------------------------------------- chuẩn hóa chữ
def norm(s):
    """Bỏ dấu tiếng Việt, hạ chữ thường. OCR hay sai dấu nên so khớp từ khóa trên chữ không dấu."""
    s = s.replace("đ", "d").replace("Đ", "D")
    s = unicodedata.normalize("NFD", s)
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return s.lower()


TOKEN = re.compile(r"\(?-?\d[\d.,]*\)?|(?<=\s)[-–—](?=\s|$)")
STRICT = re.compile(r"^\(?-?\d{1,3}(?:[.,]\d{3}){2,}\)?$")


def parse_amount(tok):
    """'(131.813.948.152)' → -131813948152; '-' → 0; sai cấu trúc nhóm 3 chữ số (OCR hỏng) → None."""
    t = tok.strip()
    if t in ("-", "–", "—"):
        return 0
    if not STRICT.match(t):
        return None
    neg = t.startswith("(") or t.startswith("-")
    v = int(re.sub(r"\D", "", t))
    return -v if neg else v


def unit_factor(text):
    n = norm(text[:20000])
    if re.search(r"don vi tinh\W+(trieu|1\.?000\.?000)", n) or "trieu dong" in n[:6000]:
        return 1_000_000
    if re.search(r"don vi tinh\W+(nghin|1\.?000\b)|vnd'?000|nghin dong", n):
        return 1_000
    return 1


def parse_row(line):
    """'tên  cuối kỳ  đầu năm' hoặc bảng 4 cột 'giá trị / dự phòng ×2' → (nhãn, cuối kỳ, đầu năm).
    Dòng có số hỏng (OCR) bị loại hẳn thay vì đoán, để không lệch cột."""
    ms = list(TOKEN.finditer(line))
    if len(ms) < 2:
        return None
    label = line[:ms[0].start()].strip(" .:;-–—_|`'\"")
    if len(re.sub(r"[^A-Za-zÀ-ỹ]", "", label)) < 3:
        return None
    vals = []
    for m in ms:
        v = parse_amount(m.group())
        if v is None:
            return None
        vals.append(v)
    if len(vals) == 2:
        return label, vals[0], vals[1]
    if len(vals) == 4:
        return label, vals[0], vals[2]
    pos = [v for v in vals if v > 0]
    if len(pos) >= 2 and len(vals) <= 6:
        return label, pos[0], pos[1]
    return None


# ---------------------------------------------------------------- các mục thuyết minh
TOPICS = [
    # key, tiêu đề, regex tiêu đề (trên chữ không dấu), số dòng tối đa, kiểu
    ("cash", "Tiền và tương đương tiền", r"tien va cac khoan tuong duong tien", 14, "rows"),
    ("recv", "Phải thu của khách hàng", r"phai thu (ngan han )?(cua )?khach hang", 24, "rows"),
    ("recv2", "Phải thu khác", r"phai thu khac", 26, "rows"),
    ("inv", "Hàng tồn kho", r"hang ton kho", 26, "rows"),
    ("xdcb", "Chi phí xây dựng cơ bản dở dang", r"chi phi xay dung co ban do dang", 40, "rows"),
    ("pay", "Phải trả người bán", r"phai tra nguoi ban", 26, "rows"),
    ("sdebt", "Vay và nợ thuê tài chính ngắn hạn", r"vay (va no thue tai chinh )?ngan han", 36, "rows"),
    ("ldebt", "Vay và nợ thuê tài chính dài hạn", r"vay (va no thue tai chinh )?dai han", 36, "rows"),
    ("prov", "Dự phòng phải trả", r"du phong phai tra", 14, "rows"),
    ("rel", "Giao dịch với các bên liên quan", r"(giao dich|nghiep vu|so du).{0,30}ben lien quan|ben lien quan.{0,12}giao dich", 40, "rows"),
    ("event", "Sự kiện sau ngày kết thúc kỳ kế toán", r"su kien .{0,25}sau ngay (ket thuc|ban hanh|lap)", 8, "text"),
    ("cont", "Nợ tiềm tàng và cam kết", r"no tiem tang|cam ket", 8, "text"),
]
ANY_HEAD = re.compile("|".join(f"(?:{t[2]})" for t in TOPICS))
UPPER_HEAD = re.compile(r"^\s*\d{1,2}\s*[.)]\s*[A-ZĐÀ-Ỹ][A-ZĐÀ-Ỹ \-/,]{8,}\s*$")
NUM_HEAD = re.compile(r"^\s*(\(?[a-z0-9]{1,3}[.)])?\s*")


def _is_heading(line, rx):
    n = norm(line)
    if len(n) > 95 or TOKEN.search(line) and len(TOKEN.findall(line)) >= 2:
        return False
    m = re.search(rx, n)
    return bool(m and m.start() <= 10)


def _rows(lines, factor):
    rows, totals = [], []
    for ln in lines:
        pr = parse_row(ln)
        if not pr:
            continue
        label, c, p = pr
        nl = norm(label).strip(" :.")
        item = dict(l=label[:70], c=round(c * factor / 1e9, 2), p=round(p * factor / 1e9, 2))
        if re.match(r"^(cong|tong)\b", nl):
            totals.append((nl, item))
        elif not nl.startswith("tru"):
            rows.append(item)
    exact = [t for n, t in totals if n in ("cong", "tong cong")]
    total = exact[0] if exact else (totals[0][1] if totals else None)
    return rows, total


def _window(lines, i, maxn, rx):
    out = []
    for ln in lines[i + 1:i + 1 + maxn]:
        if out and (_is_heading_any(ln, rx) or UPPER_HEAD.match(ln)):
            break
        out.append(ln)
    return out


def _is_heading_any(line, own_rx):
    n = norm(line)
    if len(n) > 95 or len(TOKEN.findall(line)) >= 2:
        return False
    for t in TOPICS:
        if t[2] != own_rx and re.search(t[2], n) and re.search(t[2], n).start() <= 10:
            return True
    return False


def parse_notes(text):
    """Tách các mục thuyết minh. Trả về danh sách topic {k,title,rows,total?,text?,chk?}."""
    factor = unit_factor(text)
    lines = [ln.rstrip() for ln in text.splitlines() if ln.strip()]
    out = []
    for key, title, rx, maxn, kind in TOPICS:
        best = None
        for i, ln in enumerate(lines):
            if not _is_heading(ln, rx):
                continue
            win = _window(lines, i, maxn, rx)
            if kind == "rows":
                rows, total = _rows(win, factor)
                if len(rows) + (1 if total else 0) < 2:
                    continue            # đoạn chính sách kế toán, không phải bảng số liệu
                score = len(rows) + (3 if total else 0)
                if best is None or score > best[0]:
                    best = (score, rows, total, win)
            else:
                body = [w for w in win if len(w.strip()) > 12 and not TOKEN.search(w)]
                if body and (best is None or len(body) > len(best[3])):
                    best = (len(body), [], None, body)
        if not best:
            continue
        _, rows, total, win = best
        t = dict(k=key, title=title)
        if kind == "rows":
            allrows = rows
            if total and len(rows) >= 2:
                s = sum(r["c"] for r in rows)
                t["chk"] = abs(s - total["c"]) <= max(0.02 * abs(total["c"]), 0.05)
            top = sorted(allrows, key=lambda r: -abs(r["c"]))[:8]
            top = [r for r in allrows if r in top]
            if len(allrows) > 8:
                rest = [r for r in allrows if r not in top]
                top.append(dict(l=f"Các khoản khác ({len(rest)})", c=round(sum(r["c"] for r in rest), 2),
                                p=round(sum(r["p"] for r in rest), 2)))
            if total:
                top.append(dict(l="Cộng", c=total["c"], p=total["p"]))
            t["rows"] = top
            if total:
                t["total"] = dict(c=total["c"], p=total["p"])
            if t.get("chk") is False:
                t["text"] = "Tổng các dòng không khớp dòng Cộng, có thể OCR đọc sai số: đối chiếu với file PDF gốc."
        else:
            t["text"] = " ".join(w.strip() for w in win)[:420]
        out.append(t)
    return out


# ---------------------------------------------------------------- cảnh báo
def _fmt(v):
    return f"{v/1000:,.1f} nghìn tỷ" if abs(v) >= 1000 else f"{v:,.0f} tỷ"


def flags(topics, text):
    fl = []
    by = {t["k"]: t for t in topics}
    spec = [("recv", "tăng"), ("inv", "tăng"), ("recv2", "tăng"), ("sdebt", "tăng"), ("ldebt", "tăng"), ("pay", "tăng"), ("cash", "giảm")]
    for k, d in spec:
        t = by.get(k)
        if not t or not t.get("total") or not t["total"]["p"] or t.get("chk") is False:
            continue            # chỉ cảnh báo khi dòng Cộng đọc được và khớp tổng các dòng
        c, p = t["total"]["c"], t["total"]["p"]
        ch = c / p - 1
        s = f"{t['title']}: {_fmt(c)}, {ch*100:+.0f}% so với đầu năm."
        bad = (ch >= 0.3 and c - p >= 100) if d == "tăng" else (ch <= -0.3 and p - c >= 100)
        if bad and k in ("sdebt", "ldebt"):
            fl.append(dict(k="warn", t=s + " Nợ vay tăng mạnh: xem khả năng trả lãi và dòng tiền."))
        elif bad and k in ("recv", "recv2", "inv"):
            fl.append(dict(k="warn", t=s + " Tăng mạnh: đối chiếu với doanh thu, nguy cơ khó thu hoặc tồn đọng."))
        elif bad and k == "cash":
            fl.append(dict(k="warn", t=s + " Tiền giảm mạnh: xem dòng tiền đầu tư và trả nợ."))
        elif bad:
            fl.append(dict(k="warn", t=s))
        else:
            fl.append(dict(k="info", t=s))
    xd = by.get("xdcb")
    if xd and len(xd.get("rows", [])) >= 2:
        rows = [r for r in xd["rows"] if not r["l"].startswith(("Cộng", "Các khoản khác"))]
        if rows:
            big = max(rows, key=lambda r: r["c"])
            ch = f", {(big['c'] / big['p'] - 1) * 100:+.0f}% so với đầu năm" if big["p"] > 0 else ""
            fl.append(dict(k="info", t=f"XDCB dở dang: dự án lớn nhất {big['l']} {_fmt(big['c'])}{ch}. Đây là vốn đã bỏ ra nhưng chưa sinh doanh thu, cần theo dõi tiến độ."))
    ev = by.get("event")
    if ev:
        n = norm(ev.get("text", ""))
        if re.search(r"khong (co|phat sinh).{0,60}(su kien|dieu chinh|ảnh huong|anh huong)", n):
            fl.append(dict(k="ok", t="Không có sự kiện quan trọng sau ngày kết thúc kỳ kế toán (theo thuyết minh)."))
        else:
            fl.append(dict(k="warn", t="Có nội dung ở mục sự kiện sau ngày kết thúc kỳ kế toán: đọc phần bên dưới."))
    rel = by.get("rel")
    if rel and rel.get("total") and rel["total"]["c"]:
        fl.append(dict(k="info", t=f"Giao dịch với bên liên quan: {_fmt(rel['total']['c'])} trong kỳ, đối chiếu với doanh thu."))
    bad_chk = [t["title"] for t in topics if t.get("chk") is False]
    if bad_chk:
        fl.append(dict(k="info", t="Số OCR chưa khớp tổng ở: " + "; ".join(bad_chk) + "."))
    return fl


# ---------------------------------------------------------------- tải PDF và lấy chữ
def candidate_urls(sym, exchange, latest_period=None, now=None, quarters=3):
    """Danh sách URL thử lần lượt: quý mới nhất trước, hợp nhất trước công ty mẹ."""
    t = now or time.localtime()
    if latest_period and re.match(r"^\d{4}Q[1-4]$", latest_period):
        y, q = int(latest_period[:4]), int(latest_period[-1])
    else:
        y, q = t.tm_year, (t.tm_mon - 1) // 3 + 1
        q -= 1
        if q == 0:
            y, q = y - 1, 4
    out = []
    for _ in range(quarters):
        for kind in KINDS:
            out.append((f"{y}Q{q}", STORE.format(ex=exchange or "HOSE", y=y, q=q, sym=sym, kind=kind)))
        q -= 1
        if q == 0:
            y, q = y - 1, 4
    return out


def download(url, dest, session=None):
    s = session or requests
    r = s.get(urllib.parse.quote(url, safe=":/"), headers=UA, timeout=120, stream=True)
    if r.status_code != 200 or "pdf" not in r.headers.get("content-type", "pdf").lower() and not r.content[:4] == b"%PDF":
        return False
    size = 0
    with open(dest, "wb") as f:
        for chunk in r.iter_content(1 << 16):
            size += len(chunk)
            if size > MAX_BYTES:
                return False
            f.write(chunk)
    with open(dest, "rb") as f:
        return f.read(4) == b"%PDF"


def text_layer(pdf):
    """Văn bản có sẵn trong PDF (có thể rỗng hoặc hỏng mã hóa)."""
    try:
        from pypdf import PdfReader
        rd = PdfReader(pdf)
        return "\n".join((p.extract_text() or "") for p in rd.pages[:MAX_PAGES]), len(rd.pages)
    except Exception:  # noqa: BLE001
        return "", 0


GOOD_WORDS = ("tong cong", "cong ty", "von chu so huu", "bao cao", "thuyet minh", "hang ton kho", "phai thu", "tai san")


def text_quality(text):
    """Số từ khóa tiếng Việt xuất hiện (lớp chữ hỏng mã hóa gần như không có)."""
    n = norm(text)
    return sum(1 for w in GOOD_WORDS if w in n) if len(n) > 1500 else 0


BEST_URL = "https://github.com/tesseract-ocr/tessdata_best/raw/main/vie.traineddata"


def best_tessdata(cache_dir=None):
    """Mô hình tiếng Việt 'tessdata_best' (chính xác hơn bản mặc định của apt: số hợp lệ 69% → 89%).
    Tải một lần (~12 MB) từ GitHub; không tải được thì dùng mô hình sẵn có của hệ thống."""
    if os.environ.get("VNI_TESSDATA_BEST", "1") == "0":
        return None
    d = cache_dir or os.path.join(tempfile.gettempdir(), "vni_tessdata_best")
    f = os.path.join(d, "vie.traineddata")
    if os.path.exists(f) and os.path.getsize(f) > 5_000_000:
        return d
    try:
        os.makedirs(d, exist_ok=True)
        r = requests.get(BEST_URL, timeout=120)
        if r.status_code == 200 and len(r.content) > 5_000_000:
            with open(f, "wb") as fh:
                fh.write(r.content)
            return d
    except Exception:  # noqa: BLE001
        pass
    return None


def ocr(pdf, max_pages=MAX_PAGES, workers=None, dpi=300):
    """OCR toàn bộ PDF bằng poppler + tesseract tiếng Việt, 300 dpi (150 dpi sai nhiều chữ số).
    Trả về (văn bản, số trang)."""
    d = tempfile.mkdtemp(prefix="vni_ocr_")
    tess = best_tessdata()
    try:
        subprocess.run(["pdftoppm", "-r", str(dpi), "-gray", "-l", str(max_pages), "-png", pdf, os.path.join(d, "p")],
                       check=True, capture_output=True, timeout=900)
        pages = sorted(f for f in os.listdir(d) if f.endswith(".png"))
        env = dict(os.environ, OMP_THREAD_LIMIT="1")

        def one(f):
            cmd = ["tesseract", os.path.join(d, f), "-", "-l", "vie", "--psm", "6", "-c", "preserve_interword_spaces=1"]
            if tess:
                cmd += ["--tessdata-dir", tess]
            return subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=240).stdout

        with ThreadPoolExecutor(workers or min(4, os.cpu_count() or 2)) as ex:
            txt = list(ex.map(one, pages))
        return "\n".join(txt), len(pages)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def analyse(text):
    topics = parse_notes(text)
    return dict(topics=topics, flags=flags(topics, text))


def process(db, sym, exchange, latest_period=None, session=None, log=print):
    """Tải và đọc thuyết minh của một mã, lưu vào bảng notes. Trả về payload hoặc None."""
    d = tempfile.mkdtemp(prefix="vni_pdf_")
    try:
        pdf = os.path.join(d, "a.pdf")
        for per, url in candidate_urls(sym, exchange, latest_period):
            if not download(url, pdf, session):
                continue
            text, pages = text_layer(pdf)
            method = "text"
            res = None
            if text_quality(text) >= 4:
                res = analyse(text)
            if not res or not res["topics"]:       # lớp chữ hỏng mã hóa hoặc là ảnh scan → OCR
                text, pages = ocr(pdf)
                method = "ocr"
                res = analyse(text)
            if not res["topics"]:
                log(f"  {sym}: {per} không nhận ra mục thuyết minh nào ({method})")
                continue
            res.update(pages=pages)
            dbm.save_notes(db, sym, per, url, method, res)
            log(f"  {sym}: {per} {method} {pages} trang, {len(res['topics'])} mục, {len(res['flags'])} ghi chú")
            for t in res["topics"]:
                tot = t.get("total")
                log(f"      [{t['k']}] {t['title']}: {len(t.get('rows', []))} dòng" + (f", cộng {tot['c']:,.1f}/{tot['p']:,.1f} tỷ" if tot else "")
                    + (f" | {t['text'][:160]}" if t.get("text") else ""))
                for r in t.get("rows", [])[:12]:
                    log(f"          {r['l'][:48]:<48} {r['c']:>12,.1f} {r['p']:>12,.1f}")
            for f in res["flags"]:
                log(f"      ({f['k']}) {f['t']}")
            return res
        log(f"  {sym}: chưa tìm được file BCTC có thuyết minh")
        return None
    finally:
        shutil.rmtree(d, ignore_errors=True)


def latest_period_of(db, sym):
    r = db.execute("SELECT MAX(period) p FROM fin WHERE symbol=?", (sym,)).fetchone() if _has(db, "fin") else None
    return r["p"] if r and r["p"] else None


def _has(db, table):
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (table,)).fetchone())


def run(db, symbols, limit=8, budget_s=1500, force=False, log=print):
    """Đọc thuyết minh cho các mã chưa có (hoặc có quý cũ hơn). Dừng khi hết ngân sách thời gian."""
    t0, done, errs = time.time(), 0, []
    sess = requests.Session()
    for sym in symbols:
        if done >= limit or time.time() - t0 > budget_s:
            break
        row = db.execute("SELECT exchange FROM stocks WHERE symbol=?", (sym,)).fetchone()
        ex = row["exchange"] if row else "HOSE"
        lp = latest_period_of(db, sym)
        have = db.execute("SELECT period FROM notes WHERE symbol=?", (sym,)).fetchone()
        if have and not force and (not lp or have["period"] >= lp):
            continue
        try:
            if process(db, sym, ex, lp, sess, log):
                done += 1
        except Exception as e:  # noqa: BLE001
            errs.append(f"{sym}: {e}")
    return done, errs


def funnel_symbols(db, limit=30):
    """Mã khuyến nghị mua / theo dõi của phiên mới nhất (ưu tiên điểm FA cao)."""
    d = db.execute("SELECT MAX(date) d FROM signals").fetchone()["d"]
    if not d:
        return []
    r = db.execute("SELECT symbol FROM signals WHERE date=? AND (action LIKE 'MUA%' OR fa_pct>=57) "
                   "ORDER BY (action LIKE 'MUA%') DESC, fa_pct DESC LIMIT ?", (d, limit)).fetchall()
    return [x["symbol"] for x in r]

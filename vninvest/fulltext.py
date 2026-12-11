"""Chuẩn bị gói dữ liệu để Claude đọc và phân tích một mã: toàn văn BCTC có thuyết minh + số liệu đã tính.

Chạy trên GitHub Actions (có internet), KHÔNG cần CSDL: số liệu lấy từ chính trang web đã đăng.
Ghi vào insights/src/:  SYM.txt (toàn văn PDF), SYM.meta.json, SYM.bctc.json, SYM.fund.json.
"""
import json
import os
import re
import shutil
import tempfile

import requests

from . import notes

SITE = os.environ.get("VNI_SITE", "https://kenio94.github.io/vn-invest")
SYM_RX = re.compile(r"^[A-Z0-9]{3,4}$")
MAX_TEXT = 1_500_000
NUM_OK = re.compile(r"\(?-?\d{1,3}(?:[.,]\d{3}){2,}\)?")
NUM_BAD = re.compile(r"\d[\d.,]*[sIltreoOSgq][\d.,sIltreoOSgq]{5,}")


def text_layer_clean(text):
    """Lớp chữ của nhiều PDF BCTC dùng font mã hóa lạ: chữ có vẻ ổn nhưng chữ số bị thay (5→s, 1→I/l/t/r, 9→e...).
    Coi là sạch chỉ khi số liệu hầu hết đúng dạng 1.234.567.890."""
    if notes.text_quality(text) < 4:
        return False
    ok, bad = len(NUM_OK.findall(text)), len(NUM_BAD.findall(text))
    return bad <= 0.05 * ok + 3


def _get_json(path):
    try:
        r = requests.get(f"{SITE}/{path}", timeout=60, headers=notes.UA)
        return r.json() if r.status_code == 200 else None
    except Exception:  # noqa: BLE001
        return None


def prepare(sym, outdir="insights/src", log=print):
    sym = sym.strip().upper()
    if not SYM_RX.match(sym):
        raise SystemExit(f"Mã không hợp lệ: {sym!r}")
    os.makedirs(outdir, exist_ok=True)
    stocks, fund = _get_json("stocks.json"), _get_json("fund.json")
    bctc = _get_json(f"bctc/{sym}.json")
    m = (stocks or {}).get("s", {}).get(sym, {})
    exch = m.get("ex") or "HOSE"
    latest = bctc["p"][-1] if bctc and bctc.get("p") else None
    log(f"{sym}: sàn {exch}, kỳ mới nhất theo số liệu {latest}")
    d = tempfile.mkdtemp(prefix="vni_full_")
    try:
        pdf = os.path.join(d, "a.pdf")
        sess = requests.Session()
        order = [exch] + [x for x in ("HOSE", "HNX", "UPCOM") if x != exch]
        for ex in order:
            for per, url in notes.candidate_urls(sym, ex, latest, quarters=4):
                if not notes.download(url, pdf, sess):
                    continue
                text, pages = notes.text_layer(pdf)
                method = "text"
                if not text_layer_clean(text):
                    text, pages = notes.ocr(pdf)
                    method = "ocr"
                kind = "Hopnhat" if "Hopnhat" in url else "Congtyme"
                log(f"{sym}: lấy được {per} ({kind}, {method}, {pages} trang, {len(text):,} ký tự) từ {url}")
                with open(os.path.join(outdir, f"{sym}.txt"), "w", encoding="utf-8") as f:
                    f.write(text[:MAX_TEXT])
                meta = dict(sym=sym, exchange=ex, period=per, kind=kind, method=method, pages=pages, chars=len(text), url=url,
                            truncated=len(text) > MAX_TEXT)
                with open(os.path.join(outdir, f"{sym}.meta.json"), "w", encoding="utf-8") as f:
                    json.dump(meta, f, ensure_ascii=False, indent=1)
                if bctc:
                    with open(os.path.join(outdir, f"{sym}.bctc.json"), "w", encoding="utf-8") as f:
                        json.dump(bctc, f, ensure_ascii=False, separators=(",", ":"))
                if fund and sym in fund.get("s", {}):
                    e = fund["s"][sym]
                    with open(os.path.join(outdir, f"{sym}.fund.json"), "w", encoding="utf-8") as f:
                        json.dump(dict(period=e["p"], ratios=dict(zip(fund["keys"], e["v"]))), f, ensure_ascii=False, indent=1)
                return meta
        log(f"{sym}: không tìm thấy file BCTC trong kho Vietstock")
        return None
    finally:
        shutil.rmtree(d, ignore_errors=True)

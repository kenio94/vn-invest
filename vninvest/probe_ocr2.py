"""So sánh các cấu hình OCR trên một BCTC PDF: chọn cấu hình ít lỗi số nhất.
Chạy:  python -m vninvest.probe_ocr2 <url PDF> <trang đầu> <trang cuối>"""
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

import requests

from . import notes

NUM = re.compile(r"\(?\d[\d.,]*\d\)?")


def metrics(text):
    toks = [t for t in NUM.findall(text) if len(re.sub(r"\D", "", t)) >= 7]
    ok = sum(1 for t in toks if notes.STRICT.match(t))
    r = notes.analyse(text)
    rows = sum(len(t.get("rows", [])) for t in r["topics"])
    chk = {t["k"]: t.get("chk") for t in r["topics"]}
    return f"số lớn={len(toks)} hợp lệ={ok} ({100*ok/max(1,len(toks)):.0f}%) | mục={len(r['topics'])} dòng={rows} chk={chk}"


def run(pdf, d, first, last, dpi, tessdir, psm, tag):
    sub = os.path.join(d, tag)
    os.makedirs(sub)
    t0 = time.time()
    subprocess.run(["pdftoppm", "-r", str(dpi), "-gray", "-f", str(first), "-l", str(last), "-png", pdf, os.path.join(sub, "p")], check=True)
    pages = sorted(f for f in os.listdir(sub) if f.endswith(".png"))
    env = dict(os.environ, OMP_THREAD_LIMIT="1")

    def one(f):
        cmd = ["tesseract", os.path.join(sub, f), "-", "-l", "vie", "--psm", str(psm), "-c", "preserve_interword_spaces=1"]
        if tessdir:
            cmd += ["--tessdata-dir", tessdir]
        return subprocess.run(cmd, capture_output=True, text=True, env=env).stdout

    with ThreadPoolExecutor(4) as ex:
        txt = "\n".join(ex.map(one, pages))
    print(f"[{tag}] dpi={dpi} psm={psm} best={bool(tessdir)} {len(pages)} trang {time.time()-t0:.0f}s :: {metrics(txt)}", flush=True)
    open(os.path.join(d, tag + ".txt"), "w", encoding="utf-8").write(txt)
    return txt


def main():
    url = urllib.parse.quote(sys.argv[1], safe=":/")
    first, last = int(sys.argv[2]), int(sys.argv[3])
    d = tempfile.mkdtemp()
    pdf = os.path.join(d, "a.pdf")
    open(pdf, "wb").write(requests.get(url, timeout=120).content)
    best = os.path.join(d, "best")
    os.makedirs(best)
    r = requests.get("https://github.com/tesseract-ocr/tessdata_best/raw/main/vie.traineddata", timeout=120)
    open(os.path.join(best, "vie.traineddata"), "wb").write(r.content)
    print("tessdata_best vie:", len(r.content), "bytes")
    out = {}
    out["a150"] = run(pdf, d, first, last, 150, None, 6, "a150")
    out["b300"] = run(pdf, d, first, last, 300, None, 6, "b300")
    out["c300best"] = run(pdf, d, first, last, 300, best, 6, "c300best")
    out["d200best"] = run(pdf, d, first, last, 200, best, 6, "d200best")
    out["e300best4"] = run(pdf, d, first, last, 300, best, 4, "e300best4")
    for k, v in out.items():
        i = v.find("Hàng tồn kho", v.find("Hàng mua đang đi đường") - 300 if "Hàng mua đang đi đường" in v else 0)
        print(f"=====INV {k}=====")
        j = v.find("Hàng mua đang đi đường")
        print(v[max(0, j - 200):j + 900])
    for k, v in out.items():
        print(f"=====FULL {k} START=====")
        print(v)
        print(f"=====FULL {k} END=====")


if __name__ == "__main__":
    main()

"""Thử OCR một BCTC PDF scan (tesseract tiếng Việt) và xem có tìm được các mục thuyết minh không.
Chạy:  python -m vninvest.probe_ocr <url PDF> [số trang tối đa]"""
import os
import subprocess
import sys
import tempfile
import time
import urllib.parse

import requests

KW = ["THUYẾT MINH", "Hàng tồn kho", "Phải thu ngắn hạn của khách hàng", "Vay và nợ thuê tài chính", "bên liên quan",
      "Chi phí xây dựng cơ bản dở dang", "Dự phòng", "sau ngày kết thúc", "Báo cáo kết quả", "Tiền và các khoản tương đương tiền"]


def main():
    url = urllib.parse.quote(sys.argv[1], safe=":/")
    maxp = int(sys.argv[2]) if len(sys.argv) > 2 else 40
    d = tempfile.mkdtemp()
    r = requests.get(url, timeout=120)
    pdf = os.path.join(d, "a.pdf")
    open(pdf, "wb").write(r.content)
    t0 = time.time()
    subprocess.run(["pdftoppm", "-r", "150", "-gray", "-l", str(maxp), "-png", pdf, os.path.join(d, "p")], check=True)
    pages = sorted(f for f in os.listdir(d) if f.startswith("p") and f.endswith(".png"))
    print(f"{len(pages)} ảnh trang trong {time.time()-t0:.0f}s")
    txt = []
    t0 = time.time()
    for f in pages:
        out = subprocess.run(["tesseract", os.path.join(d, f), "-", "-l", "vie", "--psm", "6"], capture_output=True, text=True).stdout
        txt.append(out)
    print(f"OCR {len(pages)} trang trong {time.time()-t0:.0f}s; {sum(map(len, txt))} ký tự")
    full = "\n".join(txt)
    for k in KW:
        print(f"  '{k}': {full.count(k)} lần")
    for k in ("Hàng tồn kho", "Vay và nợ thuê tài chính"):
        i = full.find(k, full.find("THUYẾT MINH") if "THUYẾT MINH" in full else 0)
        print(f"--- quanh '{k}' ---\n" + full[max(0, i - 200):i + 900])
    print("=====OCR START=====")
    print(full)
    print("=====OCR END=====")


if __name__ == "__main__":
    main()

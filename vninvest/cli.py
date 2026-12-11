"""Dòng lệnh: python -m vninvest.cli <lệnh>"""
import argparse
import json
import csv
import os
import sys
import threading

from . import config, db as dbm, jobs, portfolio, report, scheduler, screen
from .providers import get_provider, guess_sector


def cmd_demo(db, a):
    """Nạp DỮ LIỆU MẪU tổng hợp (VN30 + 90 mã giả trên 3 sàn) để thử giao diện. Không phải dữ liệu thị trường."""
    prov = get_provider("mock")
    end = jobs.today().isoformat()
    stocks = prov.list_stocks()
    dbm.upsert_stocks(db, stocks)
    for s in stocks:
        dbm.upsert_prices(db, s["symbol"], prov.prices(s["symbol"], "2000-01-01", end))
        dbm.upsert_fin(db, s["symbol"], prov.financials(s["symbol"]))
    dbm.upsert_prices(db, config.INDEX_SYMBOL, prov.prices(config.INDEX_SYMBOL, "2000-01-01", end))
    dbm.set_meta(db, "demo", "1")
    dbm.set_meta(db, "last_price_date", end)
    f, _ = screen.run(db, mode="demo")
    print(f"Đã nạp dữ liệu mẫu cho {len(stocks)} mã. Phễu: {f['universe']} → {f['liquid']} thanh khoản → "
          f"{f['ta_pass']} đạt TA → {f['fa_pass']} đạt FA → {f['buy']} khuyến nghị mua.")
    print("Báo cáo:", report.write(db, "demo")[0])


def cmd_probe_fin(db, a):
    """Kiểm tra BCTC của một mã: khóa chuẩn nào lấy được, kỳ mới nhất, khóa nào thiếu."""
    from . import fin_map
    prov = get_provider()
    rows = prov.raw_financials(a.symbol)
    got = {}
    for r in rows:
        key, _ = fin_map.match_code(r.get("itemCode"))
        if key and r.get("numericValue") is not None:
            got.setdefault(key, set()).add(str(r.get("fiscalDate"))[:10])
    items = prov.financials(a.symbol)
    periods = sorted({i["period"] for i in items})
    print(f"{len(rows)} dòng BCTC quý; lấy được {len(got)}/{len(fin_map.CODE_KEYS)} khoản mục chuẩn; "
          f"kỳ: {periods[0] if periods else '-'} … {periods[-1] if periods else '-'} ({len(periods)} quý)")
    print("Thiếu:", sorted(set(fin_map.CODE_KEYS) - set(got)) or "không (ngân hàng/chứng khoán thiếu một số khoản là bình thường)")


def cmd_probe_universe(db, a):
    """Kiểm tra 2 endpoint chưa xác minh: danh sách mã toàn sàn và giá tất cả mã theo ngày."""
    prov = get_provider()
    print("1) Danh sách mã niêm yết ...")
    try:
        st = prov.list_stocks()
        by = {}
        for s in st:
            by[s["exchange"]] = by.get(s["exchange"], 0) + 1
        print("   OK:", len(st), "mã", by, "| ví dụ:", [s["symbol"] for s in st[:5]])
    except Exception as e:  # noqa: BLE001
        print("   LỖI:", e, "\n   → dùng: import-universe file.csv (cột symbol,exchange[,name])")
    print("2) Giá tất cả mã theo ngày ...")
    d = jobs.expected_session()
    got = {}
    for _ in range(5):                                        # lùi qua ngày lễ nếu cần
        got = prov.prices_by_date(d)
        if len(got) >= 50:
            break
        import datetime as dt
        d = (dt.date.fromisoformat(d) - dt.timedelta(days=1)).isoformat()
    if len(got) >= 50:
        sample = next(iter(got.items()))
        print(f"   OK: {len(got)} mã ngày {d} | ví dụ {sample[0]}: đóng cửa {sample[1]['close']}")
        print("   Kiểm tra đơn vị giá có đúng đồng (VD cổ phiếu 25.000đ phải hiện 25000)")
    else:
        print("   KHÔNG dùng được → app sẽ tự tải từng mã (chậm hơn, lần đầu có thể 10-20 phút)")


def cmd_import_universe(db, a):
    """CSV: symbol,exchange[,name,industry]"""
    st = []
    with open(a.file, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            ex = (r.get("exchange") or "").upper()
            if r.get("symbol") and ex in config.EXCHANGES:
                st.append(dict(symbol=r["symbol"].upper(), exchange=ex, name=r.get("name", ""),
                               industry=r.get("industry", ""), sector=guess_sector(r.get("name", ""), r.get("industry", "")),
                               type="STOCK"))
    dbm.upsert_stocks(db, st)
    dbm.set_meta(db, "stocks_updated", jobs.now().isoformat(timespec="seconds"))
    print(f"Đã nhập {len(st)} mã")


def cmd_import_prices(db, a):
    """CSV: date,open,high,low,close,volume[,ref,ceil,floor,value,adj]"""
    bars = []
    with open(a.file, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            g = lambda k: float(r[k]) if r.get(k) not in (None, "") else None
            bars.append(dict(date=r["date"][:10], open=g("open"), high=g("high"), low=g("low"), close=g("close"),
                             volume=g("volume"), ref=g("ref"), ceil=g("ceil"), floor=g("floor"), value=g("value"),
                             adj=g("adj") or 1.0))
    dbm.upsert_prices(db, a.symbol.upper(), bars)
    print(f"Đã nhập {len(bars)} phiên cho {a.symbol.upper()}")


def cmd_import_fin(db, a):
    """CSV: symbol,period,key,value (period dạng 2025Q3; key theo fin_map.PATTERNS; đơn vị VNĐ)"""
    by = {}
    with open(a.file, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            by.setdefault(r["symbol"].upper(), []).append(dict(period=r["period"], key=r["key"], value=float(r["value"])))
    for s, it in by.items():
        dbm.upsert_fin(db, s, it)
    print(f"Đã nhập {sum(map(len, by.values()))} dòng cho {len(by)} mã")


def cmd_import_portfolio(db, a):
    """Văn bản/CSV: mỗi dòng Mã, Khối lượng, Giá vốn (copy từ bảng danh mục của công ty chứng khoán)."""
    with open(a.file, encoding="utf-8-sig") as f:
        r = portfolio.import_positions(db, f.read(), a.capital)
    print(f"Đã nhập {r['imported']} mã, tổng giá vốn {r['cost']:,.0f}đ." + (f" Bỏ qua {len(r['skipped'])} dòng." if r["skipped"] else ""))


def cmd_report(db, a):
    print("Đã ghi:", *report.write(db, "manual"), sep="\n  ")


def cmd_backup(db, a):
    print("Đã sao lưu:", dbm.backup(db, os.path.join(config.OUT_DIR, "backup")))


def cmd_info(db, a):
    """In đường dẫn đang dùng và thử ghi vào thư mục xuất (OneDrive nếu có)."""
    import platform
    print("Python", platform.python_version(), "|", platform.platform())
    print("OneDrive tự tìm thấy:", config.ONEDRIVE_DIR)
    print("Biến môi trường OneDrive:", {k: v for k, v in os.environ.items() if k.lower().startswith("onedrive")})
    print("CSDL:", config.DB_PATH)
    print("Thư mục xuất (báo cáo, sao lưu):", config.OUT_DIR)
    try:
        os.makedirs(config.OUT_DIR, exist_ok=True)
        t = os.path.join(config.OUT_DIR, ".ghi-thu.txt")
        with open(t, "w") as f:
            f.write("ok")
        os.remove(t)
        print("Ghi thử vào thư mục xuất: OK")
    except Exception as e:  # noqa: BLE001
        print("Ghi thử vào thư mục xuất: LỖI", e)


def cmd_export_site(db, a):
    """Xuất trang web tĩnh (PWA) cho điện thoại / GitHub Pages."""
    from . import static_site
    r = static_site.export(db, a.out)
    print(f"Đã xuất {r['outdir']}: {r['stocks']} mã, {r['buy']} khuyến nghị mua, {r['watch']} mã đạt TA; kích thước {r['sizes']}; {r['bctc']} tệp BCTC, {r['notes']} tệp thuyết minh")


def cmd_fin_status(db, a):
    """Thống kê BCTC đang lưu trong CSDL: số mã, số quý, quý nào đã tải khi nào."""
    r = db.execute("SELECT COUNT(*) n, COUNT(DISTINCT symbol) s, COUNT(DISTINCT period) p FROM fin").fetchone()
    print(f"BCTC trong CSDL: {r['n']} dòng, {r['s']} mã, {r['p']} quý")
    for x in db.execute("SELECT period, COUNT(DISTINCT symbol) s FROM fin GROUP BY period ORDER BY period DESC LIMIT 12"):
        print(f"  {x['period']}: {x['s']} mã")
    print("  số mã theo khoản mục:", {x["key"]: x["s"] for x in db.execute(
        "SELECT key, COUNT(DISTINCT symbol) s FROM fin GROUP BY key ORDER BY s DESC")})
    for x in db.execute("SELECT key, value FROM meta WHERE key LIKE 'fin_q_%' ORDER BY key DESC LIMIT 3"):
        print("  đã tải", x["key"][6:], "vào ngày", x["value"])
    for x in db.execute("SELECT symbol,period,key,value FROM fin WHERE symbol IN ('FPT','VCB','SSI') AND period="
                        "(SELECT MAX(period) FROM fin) AND key IN ('revenue','net_profit_parent') ORDER BY symbol,key"):
        print(f"  {x['symbol']} {x['period']} {x['key']} = {x['value']:,.0f}")


def cmd_notes(db, a):
    print(jobs.sync_notes(db, [x.upper() for x in a.symbols], force=a.force, limit=max(len(a.symbols), 1)))


def cmd_fulltext(db, a):
    from . import fulltext
    meta = fulltext.prepare(a.symbol)
    if not meta:
        sys.exit(2)
    print(json.dumps(meta, ensure_ascii=False))


def cmd_run(db, a):
    print(a.job, "->", jobs.JOBS[a.job](db))
    r = db.execute("SELECT message FROM job_log WHERE job=? ORDER BY id DESC LIMIT 1", (a.job,)).fetchone()
    if r:
        print("  " + r["message"][:900])


def cmd_serve(db, a):
    from .web import create_app
    if a.schedule:
        threading.Thread(target=scheduler.run_forever, args=(dbm.connect(),), daemon=True).start()
    if a.host != "127.0.0.1" and not config.TOKEN:
        print("CẢNH BÁO: đang mở cho cả mạng nội bộ mà chưa đặt VNI_TOKEN; ai cùng Wi-Fi cũng xem/sửa được danh mục.")
    create_app(db).run(host=a.host, port=a.port)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="vninvest")
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("demo").set_defaults(fn=cmd_demo)
    sp.add_parser("fin-status").set_defaults(fn=cmd_fin_status)
    p = sp.add_parser("export-site"); p.add_argument("--out", default="site"); p.set_defaults(fn=cmd_export_site)
    p = sp.add_parser("probe-fin"); p.add_argument("symbol"); p.add_argument("--limit", type=int, default=40); p.set_defaults(fn=cmd_probe_fin)
    sp.add_parser("probe-universe").set_defaults(fn=cmd_probe_universe)
    p = sp.add_parser("import-universe"); p.add_argument("file"); p.set_defaults(fn=cmd_import_universe)
    p = sp.add_parser("import-prices"); p.add_argument("symbol"); p.add_argument("file"); p.set_defaults(fn=cmd_import_prices)
    p = sp.add_parser("import-fin"); p.add_argument("file"); p.set_defaults(fn=cmd_import_fin)
    p = sp.add_parser("import-portfolio"); p.add_argument("file"); p.add_argument("--capital", type=float); p.set_defaults(fn=cmd_import_portfolio)
    sp.add_parser("info").set_defaults(fn=cmd_info)
    sp.add_parser("report").set_defaults(fn=cmd_report)
    sp.add_parser("backup").set_defaults(fn=cmd_backup)
    p = sp.add_parser("notes"); p.add_argument("symbols", nargs="+"); p.add_argument("--force", action="store_true"); p.set_defaults(fn=cmd_notes)
    p = sp.add_parser("fulltext"); p.add_argument("symbol"); p.set_defaults(fn=cmd_fulltext)
    p = sp.add_parser("run"); p.add_argument("job", choices=list(jobs.JOBS)); p.set_defaults(fn=cmd_run)
    sp.add_parser("schedule").set_defaults(fn=lambda db, a: scheduler.run_forever(db))
    p = sp.add_parser("serve"); p.add_argument("--host", default="127.0.0.1"); p.add_argument("--port", type=int, default=8000)
    p.add_argument("--schedule", action="store_true", help="chạy kèm bộ lập lịch nền"); p.set_defaults(fn=cmd_serve)
    a = ap.parse_args(argv)
    a.fn(dbm.connect(), a)


if __name__ == "__main__":
    sys.exit(main())

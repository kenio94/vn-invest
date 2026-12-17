"""Các job: sáng (morning), cuối ngày (eod), danh mục (8 giờ/lần), BCTC, danh sách mã."""
import datetime as dt
import os
from concurrent.futures import ThreadPoolExecutor

from . import config, db as dbm, fin_map, portfolio, report, screen, signals
from .providers import get_provider

VN = config.VN_TZ


def now():
    return dt.datetime.now(VN)


def today():
    return now().date()


def expected_session(at=None):
    """Phiên giao dịch gần nhất đáng lẽ đã có dữ liệu (chưa tính ngày lễ)."""
    at = at or now()
    d = at.date()
    if at.hour * 60 + at.minute < config.EOD_TIME[0] * 60 + config.EOD_TIME[1]:
        d -= dt.timedelta(days=1)
    while d.weekday() >= 5:
        d -= dt.timedelta(days=1)
    return d.isoformat()


# ---------------------------------------------------------------- danh sách mã
def refresh_universe(db, prov, force=False):
    last = dbm.get_meta(db, "stocks_updated")
    if not force and last and dbm.stock_list(db) and \
            (now() - dt.datetime.fromisoformat(last)).days < config.STOCKS_REFRESH_DAYS:
        return len(dbm.stock_list(db)), False
    stocks = prov.list_stocks()
    dbm.upsert_stocks(db, stocks)
    dbm.set_meta(db, "stocks_updated", now().isoformat(timespec="seconds"))
    return len(stocks), True


def fallback_universe(db):
    """Không lấy được danh sách toàn sàn: chạy tạm với VN30 để pipeline vẫn hoạt động."""
    dbm.upsert_stocks(db, [dict(symbol=s, exchange="HOSE", name=s, industry="", sector=config.SECTOR.get(s, "non"),
                                type="STOCK") for s in config.UNIVERSE])


# ---------------------------------------------------------------- giá
def _illiquid(db, s):
    r = db.execute("SELECT AVG(value) v, COUNT(*) n FROM (SELECT value FROM prices WHERE symbol=? "
                   "ORDER BY date DESC LIMIT 20)", (s,)).fetchone()
    return r["n"] >= 20 and (r["v"] or 0) < config.TA["min_value_avg20"] * 0.3


def fetch_prices(db, prov, symbols, index=False, years=2, force=False, skip_illiquid=False):
    """Tải từng mã, gia tăng từ ngày cuối lùi 7 ngày (bắt điều chỉnh giá). Trả về (số mã OK, lỗi)."""
    ok, errs = 0, []
    end = today().isoformat()
    exp = expected_session()
    monday = today().weekday() == 0
    for s in symbols:
        last = dbm.last_price_date(db, s)
        if last and not force and last >= exp:
            ok += 1
            continue
        if skip_illiquid and last and not monday and _illiquid(db, s):
            continue
        start = (dt.date.fromisoformat(last) - dt.timedelta(days=7)).isoformat() if last \
            else (today() - dt.timedelta(days=365 * years + 30)).isoformat()
        try:
            bars = prov.index_prices(s, start, end) if index else prov.prices(s, start, end)
            if bars:
                dbm.upsert_prices(db, s, bars)
                ok += 1
            else:
                errs.append(f"{s}: không có dữ liệu")
        except Exception as e:  # noqa: BLE001
            errs.append(f"{s}: {e}")
    return ok, errs


def _weekdays(start, end):
    d = dt.date.fromisoformat(start)
    stop = dt.date.fromisoformat(end)
    while d <= stop:
        if d.weekday() < 5:
            yield d.isoformat()
        d += dt.timedelta(days=1)


def backfill_history(db, prov, symbols, always=(), errs=None):
    """Tải lịch sử ~2 năm (từng mã, chạy song song) cho mã còn thiếu lịch sử mà đủ thanh khoản, hoặc đang giữ/VN30.
    Mỗi 7 ngày tải lại toàn bộ cho các mã thanh khoản để cập nhật giá điều chỉnh (cổ tức, chia tách)."""
    counts = {r["symbol"]: r["n"] for r in db.execute("SELECT symbol, COUNT(*) n FROM prices GROUP BY symbol")}
    last_refresh = dbm.get_meta(db, "history_refreshed")
    weekly = not last_refresh or (today() - dt.date.fromisoformat(last_refresh)).days >= 7
    need = []
    for s in symbols:
        if counts.get(s, 0) >= screen_min_bars() and not weekly:
            continue
        v = db.execute("SELECT AVG(value) v FROM (SELECT value FROM prices WHERE symbol=? ORDER BY date DESC LIMIT 10)",
                       (s,)).fetchone()["v"]
        if s in always or (v or 0) >= config.BACKFILL_MIN_VALUE:
            need.append(s)
    need = need[:config.BACKFILL_MAX]
    start = (today() - dt.timedelta(days=365 * 2 + 30)).isoformat()
    end = today().isoformat()

    def load(s):
        try:
            return s, prov.prices(s, start, end), None
        except Exception as e:  # noqa: BLE001
            return s, None, e

    ok = 0
    if weekly and need:
        dbm.set_meta(db, "history_refreshed", today().isoformat())
    with ThreadPoolExecutor(max_workers=config.BACKFILL_WORKERS) as ex:
        for s, bars, e in ex.map(load, need):
            if bars:
                dbm.upsert_prices(db, s, bars)
                ok += 1
            elif errs is not None:
                errs.append(f"{s}: {e or 'không có dữ liệu'}")
    return ok, len(need)


def screen_min_bars():
    return screen.MIN_BARS


def bulk_prices(db, prov, symbols, years=2, errs=None):
    """Mỗi ngày giao dịch một request cho TẤT CẢ mã. Lần đầu chỉ tải ~10 phiên gần nhất rồi tải lịch sử 2 năm
    riêng cho mã đủ thanh khoản (tiết kiệm hàng trăm request). Ném lỗi nếu endpoint không hoạt động."""
    exp = expected_session()
    last = db.execute("SELECT MAX(date) d FROM prices WHERE symbol<>?", (config.INDEX_SYMBOL,)).fetchone()["d"]
    start = (dt.date.fromisoformat(last) - dt.timedelta(days=3)).isoformat() if last \
        else (today() - dt.timedelta(days=config.SEED_DAYS)).isoformat()
    only, rows, checked, good = set(symbols), 0, 0, 0
    for d in _weekdays(start, exp):
        got = prov.prices_by_date(d)
        checked += 1
        if len(got) >= 50:                      # ngày nghỉ lễ sẽ trả về rỗng/ít: bỏ qua
            good += 1
            rows += dbm.upsert_bulk(db, got, only)
        if checked >= 5 and good == 0:
            raise RuntimeError("tải giá theo ngày không trả đủ dữ liệu (endpoint có thể đã đổi)")
    backfill_history(db, prov, list(only), always=set(config.UNIVERSE) | set(_held(db)), errs=errs)
    return rows


def update_prices(db, prov, symbols):
    """Trả về (mô tả, danh sách lỗi). Ưu tiên tải theo ngày, lỗi thì tải từng mã."""
    errs = []
    if getattr(prov, "supports_bulk", False) and dbm.get_meta(db, "bulk_disabled") != today().isoformat():
        try:
            return f"tải theo ngày: {bulk_prices(db, prov, symbols, errs=errs)} dòng", errs
        except Exception as e:  # noqa: BLE001
            errs.append(f"tải theo ngày lỗi ({e}); chuyển sang từng mã")
            dbm.set_meta(db, "bulk_disabled", today().isoformat())      # chỉ tắt trong hôm nay, mai thử lại
    ok, e2 = fetch_prices(db, prov, symbols, skip_illiquid=True)
    return f"tải từng mã: {ok}/{len(symbols)} mã", errs + e2


# ---------------------------------------------------------------- BCTC
def quarter_ends(at=None, n=None):
    """Ngày cuối của n quý gần nhất đã kết thúc, mới → cũ. VD: ['2026-09-30', '2026-06-30', ...]."""
    d = at or today()
    n = n or config.FIN_QUARTERS
    y, q = d.year, (d.month - 1) // 3 + 1      # quý hiện tại chưa kết thúc → bắt đầu từ quý trước
    out = []
    while len(out) < n:
        q -= 1
        if q == 0:
            y, q = y - 1, 4
        m, day = {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}[q]
        out.append(dt.date(y, m, day).isoformat())
    return out


def sync_fin_bulk(db, prov, symbols=None, force=False):
    """Đồng bộ BCTC cả thị trường theo QUÝ (1 lần gọi/quý) vào bảng fin.
    - Quý cũ (kết thúc > FIN_RECENT_DAYS ngày): tải đúng 1 lần rồi dùng lại từ CSDL.
    - Quý gần đây: tải lại mỗi FIN_RECENT_REFRESH_DAYS ngày (công ty nộp muộn, điều chỉnh).
    Trả về (số quý đã tải, số dòng ghi, danh sách lỗi)."""
    errs = []
    if not getattr(prov, "supports_bulk_fin", False):
        return 0, 0, errs
    schema = ",".join(str(c) for c in fin_map.all_codes())          # đổi ánh xạ khoản mục → tải lại toàn bộ
    if dbm.get_meta(db, "fin_schema") != schema:
        force = True
    known = set(symbols) if symbols else {s["symbol"] for s in dbm.stock_list(db)}
    t, got, rows = today(), 0, 0
    for fd in quarter_ends():
        end = dt.date.fromisoformat(fd)
        recent = (t - end).days <= config.FIN_RECENT_DAYS
        last = dbm.get_meta(db, f"fin_q_{fd}")
        if last and not force:
            age = (t - dt.date.fromisoformat(last[:10])).days
            if not recent or age < config.FIN_RECENT_REFRESH_DAYS:
                continue
        try:
            data = prov.financials_by_quarter(fd)
        except Exception as e:  # noqa: BLE001
            errs.append(f"BCTC quý {fd}: {e}")
            continue
        if not data:
            if recent and not last:
                continue                     # quý mới kết thúc, chưa ai nộp: thử lại lần sau
            errs.append(f"BCTC quý {fd}: không có dữ liệu")
            continue
        for sym, items in data.items():
            if known and sym not in known:
                continue
            dbm.upsert_fin(db, sym, items, commit=False)
            rows += len(items)
        db.commit()
        dbm.set_meta(db, f"fin_q_{fd}", t.isoformat())
        got += 1
    if got and not errs:
        dbm.set_meta(db, "fin_schema", schema)
    if got:
        dbm.set_meta(db, "fin_bulk_synced", now().isoformat(timespec="seconds"))
    return got, rows, errs


def sync_industries(db, prov, force=False):
    """Phân ngành ICB (cấp 2/3) cho tiêu chí 'cao hơn trung bình ngành'. Làm mới mỗi IND_REFRESH_DAYS ngày."""
    last = dbm.get_meta(db, "ind_updated")
    if not force and last and (today() - dt.date.fromisoformat(last[:10])).days < config.IND_REFRESH_DAYS:
        return 0
    m = prov.industries()
    if m:
        dbm.upsert_industries(db, m)
        dbm.set_meta(db, "ind_updated", today().isoformat())
    return len(m)


def sync_qprices(db, prov, n=None):
    """Giá đóng cửa phiên cuối mỗi quý (chưa điều chỉnh, khớp số cổ phiếu tại thời điểm đó) cho P/E lịch sử.
    Ưu tiên lấy từ bảng giá đã lưu; quý cũ hơn lịch sử giá thì tải cả thị trường theo ngày (1 request/quý).
    Quý đã có thì không tải lại. Trả về (số quý mới, lỗi)."""
    n = n or config.QPX_QUARTERS
    got, errs = 0, []
    bulk = getattr(prov, "supports_bulk", False)
    for qe in quarter_ends(n=n):
        if dbm.get_meta(db, f"qpx_{qe}"):
            continue
        lo = (dt.date.fromisoformat(qe) - dt.timedelta(days=8)).isoformat()
        rows = db.execute("SELECT p.symbol, p.close FROM prices p JOIN (SELECT symbol, MAX(date) d FROM prices "
                          "WHERE date<=? AND date>=? AND symbol<>? GROUP BY symbol) m ON m.symbol=p.symbol AND m.d=p.date",
                          (qe, lo, config.INDEX_SYMBOL)).fetchall()
        closes, used = {r["symbol"]: r["close"] for r in rows}, None
        if bulk:                                       # cả thị trường trong 1 request: đủ cả mã ít thanh khoản
            d = dt.date.fromisoformat(qe)
            for _ in range(7):                         # lùi về phiên giao dịch cuối cùng của quý
                if d.weekday() < 5:
                    try:
                        bars = prov.prices_by_date(d.isoformat())
                    except Exception as e:  # noqa: BLE001
                        errs.append(f"giá cuối quý {qe}: {e}")
                        break
                    if bars and len(bars) >= 50:
                        closes, used = {k: b["close"] for k, b in bars.items()}, d.isoformat()
                        break
                d -= dt.timedelta(days=1)
        if closes:
            dbm.upsert_qpx(db, qe, closes, used)
            if not bulk or used:
                dbm.set_meta(db, f"qpx_{qe}", today().isoformat())
            got += 1
    return got, errs


def export_fin_csv(db, path=None):
    """Ghi toàn bộ BCTC đã lưu ra CSV (symbol,period,key,value) – nhẹ, mở được bằng Excel, nhập lại bằng import-fin."""
    import csv
    path = path or os.path.join(config.OUT_DIR, "bctc-quy.csv")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    n = 0
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["symbol", "period", "key", "value"])
        for r in db.execute("SELECT symbol,period,key,value FROM fin ORDER BY symbol,period,key"):
            w.writerow([r["symbol"], r["period"], r["key"], r["value"]])
            n += 1
    return path, n


def fin_covered(db, symbol):
    """Mã đã có đủ BCTC trong CSDL từ đồng bộ hàng loạt (≥5 quý) và lần đồng bộ còn mới."""
    last = dbm.get_meta(db, "fin_bulk_synced")
    if not last:
        return False
    if (now() - dt.datetime.fromisoformat(last)).days >= config.FIN_STALE_DAYS:
        return False
    r = db.execute("SELECT COUNT(DISTINCT period) c FROM fin WHERE symbol=?", (symbol,)).fetchone()
    return (r["c"] or 0) >= 5


def fetch_fin(db, prov, symbols, limit=None, force=False):
    """Bổ sung BCTC cho mã còn thiếu sau đồng bộ hàng loạt (gọi riêng từng mã – chậm, chỉ làm dự phòng).
    Mã chưa có dữ liệu được ưu tiên. Trả về danh sách lỗi."""
    limit = limit or config.FA_MAX_FETCH
    n, errs = now(), []

    def stale(s):
        if not force and fin_covered(db, s):
            return False
        last = dbm.get_meta(db, f"fin_fetched_{s}")
        return force or not last or (n - dt.datetime.fromisoformat(last)).days >= config.FIN_STALE_DAYS

    todo = [s for s in symbols if stale(s)]
    todo.sort(key=lambda s: dbm.get_meta(db, f"fin_fetched_{s}") is not None)
    for s in todo[:limit]:
        try:
            items = prov.financials(s)
            if items:
                dbm.upsert_fin(db, s, items)
                dbm.set_meta(db, f"fin_fetched_{s}", n.isoformat(timespec="seconds"))
            else:
                errs.append(f"{s}: không map được khoản mục BCTC nào")
        except Exception as e:  # noqa: BLE001
            errs.append(f"{s}: {e}")
    if len(todo) > limit:
        errs.append(f"{len(todo) - limit} mã chưa tải BCTC (vượt giới hạn {limit}/lần), sẽ tải ở lần sau")
    return errs


# ---------------------------------------------------------------- job
def _held(db):
    return [p["symbol"] for p in portfolio.positions(db)["positions"]]


def publish(db, mode):
    """Ghi báo cáo HTML và sao lưu CSDL vào OUT_DIR (OneDrive nếu có). Trả về chuỗi mô tả/lỗi."""
    notes = []
    try:
        notes.append("báo cáo: " + report.write(db, mode)[0])
    except Exception as e:  # noqa: BLE001
        notes.append(f"không ghi được báo cáo ({e})")
    try:
        notes.append("sao lưu: " + dbm.backup(db, os.path.join(config.OUT_DIR, "backup")))
    except Exception as e:  # noqa: BLE001
        notes.append(f"không sao lưu được ({e})")
    return "; ".join(notes)


def job_daily(db, prov=None, mode="eod"):
    prov = prov or get_provider()
    notes, errs = [], []
    try:
        n, fresh = refresh_universe(db, prov)
        notes.append(f"{n} mã niêm yết" + (" (mới tải)" if fresh else ""))
    except Exception as e:  # noqa: BLE001
        errs.append(str(e))
        if not dbm.stock_list(db):
            fallback_universe(db)
            errs.append("Không có danh sách toàn sàn → tạm chỉ quét VN30")
    syms = screen.universe_symbols(db)
    exp = expected_session()
    attempt = dbm.get_meta(db, "price_attempt", "")
    if mode == "morning" and attempt.startswith(exp):
        notes.append("giá đã cập nhật cho phiên " + exp)
    else:
        desc, e = update_prices(db, prov, list(dict.fromkeys(syms + _held(db))))
        notes.append(desc)
        errs += e
        dbm.set_meta(db, "price_attempt", exp + now().isoformat(timespec="seconds"))
    _, e = fetch_prices(db, prov, [config.INDEX_SYMBOL], index=True)
    errs += e
    try:
        q, rows, e = sync_fin_bulk(db, prov)
        errs += e
        if q:
            notes.append(f"BCTC: cập nhật {q} quý ({rows} dòng) vào CSDL; csv: {export_fin_csv(db)[0]}")
    except Exception as ex:  # noqa: BLE001
        errs.append(f"đồng bộ BCTC lỗi: {ex}")
    for label, fn in (("phân ngành", lambda: (sync_industries(db, prov), [])), ("giá cuối quý", lambda: sync_qprices(db, prov))):
        try:
            r, e = fn()
            errs += e
            if r:
                notes.append(f"{label}: {r}")
        except Exception as ex:  # noqa: BLE001
            errs.append(f"{label} lỗi: {ex}")
    n_ratio, e = sync_ratios(db, prov)
    errs += e
    if n_ratio:
        notes.append(f"chỉ số VNDirect: {n_ratio} giá trị")
    funnel, e = screen.run(db, fin_loader=lambda d, s: fetch_fin(d, prov, s), mode=mode)
    errs += e
    if prov.name != "mock":                      # dữ liệu mẫu có mã giả, không có file BCTC thật
        notes.append(sync_notes(db))
    notes.append(f"phễu: {funnel['universe']}→{funnel['liquid']} thanh khoản→{funnel['ta_pass']} đạt TA→"
                 f"{funnel['fa_pass']} đạt FA→{funnel['buy']} mua")
    last = db.execute("SELECT MAX(date) d FROM prices WHERE symbol<>?", (config.INDEX_SYMBOL,)).fetchone()["d"]
    dbm.set_meta(db, "last_price_date", last)
    dbm.set_meta(db, f"last_{mode}_run", now().isoformat(timespec="seconds"))
    notes.append(publish(db, mode))
    status = "ok" if funnel["with_data"] and not errs else "warn" if funnel["with_data"] else "error"
    dbm.log_job(db, mode, status, "; ".join(notes) + (" | LỖI: " + "; ".join(errs[:6]) if errs else "") + prov.note)
    return status


def sync_notes(db, symbols=None, force=False, limit=None):
    """Đọc thuyết minh BCTC (PDF → OCR) cho mã khuyến nghị; bỏ qua nếu máy không có tesseract/poppler."""
    import shutil
    from . import notes as nt
    if symbols is None and config.NOTES_PER_RUN <= 0:
        return "thuyết minh: không tự tải hàng ngày (chỉ tải khi có yêu cầu phân tích một mã)"
    if not (shutil.which("tesseract") and shutil.which("pdftoppm")):
        return "thuyết minh: bỏ qua (máy chưa có tesseract/poppler)"
    syms = symbols or nt.funnel_symbols(db)
    try:
        n, errs = nt.run(db, syms, limit=limit or config.NOTES_PER_RUN, force=force)
    except Exception as e:  # noqa: BLE001
        return f"thuyết minh lỗi: {e}"
    return f"thuyết minh: đọc mới {n}/{len(syms)} mã" + (f" (lỗi: {'; '.join(errs[:3])})" if errs else "")


def job_morning(db, prov=None):
    return job_daily(db, prov, "morning")


def job_eod(db, prov=None):
    return job_daily(db, prov, "eod")


def job_intraday(db, prov=None):
    """Mỗi giờ 9h–15h: lấy giá tạm tính của phiên hôm nay (một request cho cả thị trường), chạy lại bộ lọc TA/FA
    và xuất site. Không tải BCTC/thuyết minh. Nến hôm nay sẽ được ghi đè bằng số chốt phiên ở lượt eod."""
    prov = prov or get_provider()
    notes, errs = [], []
    try:
        refresh_universe(db, prov)
    except Exception as e:  # noqa: BLE001
        errs.append(str(e))
        if not dbm.stock_list(db):
            fallback_universe(db)
    syms = list(dict.fromkeys(screen.universe_symbols(db) + _held(db)))
    d = today().isoformat()
    got = {}
    if getattr(prov, "supports_bulk", False):
        try:
            got = prov.prices_by_date(d)
        except Exception as e:  # noqa: BLE001
            errs.append(f"tải giá trong phiên lỗi: {e}")
    if len(got) >= 50:
        notes.append(f"giá tạm tính {d}: {dbm.upsert_bulk(db, got, set(syms))} dòng")
    elif getattr(prov, "supports_bulk", False):
        notes.append(f"chưa có giá phiên {d} (ngày nghỉ hoặc chưa khớp lệnh)")
    else:
        ok, e = fetch_prices(db, prov, _held(db), force=True)
        errs += e
        notes.append(f"tải từng mã đang giữ: {ok}")
    _, e = fetch_prices(db, prov, [config.INDEX_SYMBOL], index=True, force=True)
    errs += e
    funnel, e = screen.run(db, fin_loader=lambda dd, s: fetch_fin(dd, prov, s), mode="intraday")
    errs += e
    notes.append(f"phễu: {funnel['universe']}→{funnel['liquid']} thanh khoản→{funnel['ta_pass']} đạt TA→"
                 f"{funnel['fa_pass']} đạt FA→{funnel['buy']} mua")
    last = db.execute("SELECT MAX(date) d FROM prices WHERE symbol<>?", (config.INDEX_SYMBOL,)).fetchone()["d"]
    dbm.set_meta(db, "last_price_date", last)
    dbm.set_meta(db, "last_intraday_run", now().isoformat(timespec="seconds"))
    notes.append(publish(db, "intraday"))
    status = "ok" if funnel["with_data"] and not errs else "warn" if funnel["with_data"] else "error"
    dbm.log_job(db, "intraday", status, "; ".join(notes) + (" | LỖI: " + "; ".join(errs[:6]) if errs else "") + prov.note)
    return status


def job_publish(db, prov=None):
    """Chỉ xuất lại trang web từ CSDL đã có (dùng sau khi thêm bản phân tích của Claude)."""
    dbm.log_job(db, "publish", "ok", publish(db, "publish"))
    return "ok"


def job_portfolio(db, prov=None):
    """Mỗi 8 giờ: cập nhật giá mã đang giữ + VN-Index, kiểm tra cắt lỗ/trailing/gãy xu hướng, làm mới báo cáo."""
    prov = prov or get_provider()
    held = _held(db)
    ok, errs = fetch_prices(db, prov, held, force=True)
    fetch_prices(db, prov, [config.INDEX_SYMBOL], index=True, force=True)
    n = signals.run_signals(db, symbols=[]) if held else 0
    dbm.set_meta(db, "last_portfolio_run", now().isoformat(timespec="seconds"))
    note = publish(db, "portfolio")
    dbm.log_job(db, "portfolio", "ok" if not errs else "warn",
                f"{ok}/{len(held)} mã đang giữ; {n} tín hiệu; {note}. " + "; ".join(errs[:5]) + prov.note)
    return "ok" if not errs else "warn"


def job_fundamentals(db, prov=None, force=True):
    """Tải lại BCTC cho các mã trong danh sách khuyến nghị gần nhất và mã đang giữ, rồi đánh giá lại."""
    prov = prov or get_provider()
    d = db.execute("SELECT MAX(date) d FROM signals").fetchone()["d"]
    syms = [r["symbol"] for r in dbm.rows(db, "SELECT symbol FROM signals WHERE date=?", (d,))] if d else []
    syms = list(dict.fromkeys(syms + _held(db)))
    errs = []
    if getattr(prov, "supports_bulk_fin", False):
        _, _, errs = sync_fin_bulk(db, prov, force=force)       # tải lại cả thị trường theo quý (nhanh)
        force = False                                           # còn thiếu mã nào thì mới gọi từng mã
    errs += fetch_fin(db, prov, syms, force=force)
    n = signals.run_signals(db, symbols=syms)
    dbm.set_meta(db, "last_fin_run", now().isoformat(timespec="seconds"))
    dbm.log_job(db, "fundamentals", "ok" if not errs else "warn", f"{len(syms)} mã; {n} tín hiệu. " + "; ".join(errs[:8]))
    return "ok" if not errs else "warn"


def job_universe(db, prov=None):
    prov = prov or get_provider()
    n, _ = refresh_universe(db, prov, force=True)
    dbm.log_job(db, "universe", "ok", f"{n} mã niêm yết")
    return "ok"


def sync_ratios(db, prov):
    """Tải chỉ số VNDirect tính sẵn (số CP lưu hành... ) vào bảng ratios. Trả về (số dòng, lỗi)."""
    try:
        data = prov.ratios_latest()
    except Exception as ex:  # noqa: BLE001
        return 0, [f"chỉ số VNDirect (ratios) lỗi: {ex}"]
    if not data:
        return 0, []
    n = dbm.upsert_ratios(db, data)
    dbm.set_meta(db, "ratios_fetched", now().isoformat(timespec="seconds"))
    return n, []


def job_finsync(db, prov=None, force=False):
    """Chỉ đồng bộ BCTC cả thị trường theo quý vào CSDL rồi xuất bctc-quy.csv (không chạy sàng lọc)."""
    prov = prov or get_provider()
    q, rows, errs = sync_fin_bulk(db, prov, force=force)
    n_ratio, e = sync_ratios(db, prov)
    errs += e
    path, n = export_fin_csv(db)
    msg = f"{q} quý tải mới, {n_ratio} chỉ số VNDirect, {rows} dòng ghi; CSDL có {n} dòng; csv: {path}. " + "; ".join(errs[:6])
    print(msg)
    dbm.log_job(db, "finsync", "ok" if not errs else "warn", msg)
    return "ok" if not errs else "warn"


JOBS = {"morning": job_morning, "eod": job_eod, "intraday": job_intraday, "publish": job_publish, "portfolio": job_portfolio,
        "fundamentals": job_fundamentals, "universe": job_universe, "finsync": job_finsync}

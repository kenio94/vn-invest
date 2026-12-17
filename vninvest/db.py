"""SQLite: schema và các hàm truy cập. Chỉ dùng thư viện chuẩn."""
import glob
import os
import sqlite3
import time
from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS prices(
  symbol TEXT, date TEXT, ref REAL, ceil REAL, floor REAL,
  open REAL, high REAL, low REAL, close REAL, adj REAL DEFAULT 1,
  volume REAL, value REAL, ato_vol REAL, atc_vol REAL,
  PRIMARY KEY(symbol, date));
CREATE TABLE IF NOT EXISTS fin(
  symbol TEXT, period TEXT, key TEXT, value REAL,
  PRIMARY KEY(symbol, period, key));
CREATE TABLE IF NOT EXISTS stocks(
  symbol TEXT PRIMARY KEY, exchange TEXT, name TEXT, industry TEXT, sector TEXT, type TEXT, updated TEXT);
CREATE TABLE IF NOT EXISTS manual(
  symbol TEXT PRIMARY KEY, audit_clean INTEGER, related_ok INTEGER,
  insider_ok INTEGER, note TEXT);
CREATE TABLE IF NOT EXISTS trades(
  id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT, symbol TEXT, side TEXT,
  qty REAL, price REAL, fee REAL, stop REAL, target REAL, note TEXT);
CREATE TABLE IF NOT EXISTS signals(
  symbol TEXT, date TEXT, action TEXT, fa_pct REAL, fa_rating TEXT,
  entry REAL, stop REAL, target1 REAL, target2 REAL, size INTEGER,
  reasons TEXT, ta TEXT, fa TEXT, PRIMARY KEY(symbol, date));
CREATE TABLE IF NOT EXISTS alerts(
  id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT, symbol TEXT, level TEXT,
  kind TEXT, message TEXT, created TEXT, UNIQUE(date, symbol, kind));
CREATE TABLE IF NOT EXISTS job_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, job TEXT, status TEXT, message TEXT);
CREATE TABLE IF NOT EXISTS ratios(
  symbol TEXT, key TEXT, value REAL, date TEXT, PRIMARY KEY(symbol, key));
CREATE TABLE IF NOT EXISTS notes(
  symbol TEXT PRIMARY KEY, period TEXT, url TEXT, fetched TEXT, method TEXT, json TEXT);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS qpx(
  symbol TEXT, qend TEXT, close REAL, date TEXT, PRIMARY KEY(symbol, qend));
CREATE TABLE IF NOT EXISTS ind(symbol TEXT PRIMARY KEY, l2 TEXT, l3 TEXT, updated TEXT);
CREATE INDEX IF NOT EXISTS ix_prices_sym ON prices(symbol, date);
CREATE INDEX IF NOT EXISTS ix_prices_date ON prices(date);
"""


def connect(path=None):
    path = path or config.DB_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    db = sqlite3.connect(path, timeout=30, check_same_thread=False)
    db.row_factory = sqlite3.Row
    # WAL giúp web đọc trong lúc job ghi, nhưng sinh thêm file -wal/-shm: không dùng trong thư mục đồng bộ đám mây
    if "onedrive" not in os.path.abspath(path).lower():
        db.execute("PRAGMA journal_mode=WAL")
    db.executescript(SCHEMA)
    cols = [r[1] for r in db.execute("PRAGMA table_info(signals)").fetchall()]
    if "fa" not in cols:                      # nâng cấp CSDL cũ
        db.execute("ALTER TABLE signals ADD COLUMN fa TEXT")
    db.commit()
    return db


def rows(db, sql, args=()):
    return [dict(r) for r in db.execute(sql, args).fetchall()]


def get_meta(db, key, default=None):
    r = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return r["value"] if r else default


def set_meta(db, key, value):
    db.execute("INSERT INTO meta(key,value) VALUES(?,?) "
               "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))
    db.commit()


def log_job(db, job, status, message=""):
    db.execute("INSERT INTO job_log(ts,job,status,message) VALUES(?,?,?,?)",
               (time.strftime("%Y-%m-%d %H:%M:%S"), job, status, message[:2000]))
    db.commit()


_UPSERT = ("INSERT INTO prices(symbol,date,ref,ceil,floor,open,high,low,close,adj,volume,value,ato_vol,atc_vol) "
           "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(symbol,date) DO UPDATE SET "
           "ref=excluded.ref,ceil=excluded.ceil,floor=excluded.floor,open=excluded.open,high=excluded.high,"
           "low=excluded.low,close=excluded.close,adj=excluded.adj,volume=excluded.volume,value=excluded.value,"
           "ato_vol=excluded.ato_vol,atc_vol=excluded.atc_vol")


def _row(symbol, b):
    return (symbol, b["date"], b.get("ref"), b.get("ceil"), b.get("floor"), b["open"], b["high"], b["low"],
            b["close"], b.get("adj", 1.0), b.get("volume"), b.get("value"), b.get("ato_vol"), b.get("atc_vol"))


def upsert_prices(db, symbol, bars):
    db.executemany(_UPSERT, [_row(symbol, b) for b in bars])
    db.commit()


def upsert_bulk(db, by_symbol, only=None):
    """by_symbol: {symbol: bar}. only: tập mã cần giữ (None = giữ hết). Trả về số dòng ghi."""
    data = [_row(s, b) for s, b in by_symbol.items() if only is None or s in only]
    db.executemany(_UPSERT, data)
    db.commit()
    return len(data)


def upsert_fin(db, symbol, items, commit=True):
    """items: [{period:'2025Q3', key:'revenue', value:123.0}]"""
    db.executemany("INSERT INTO fin(symbol,period,key,value) VALUES(?,?,?,?) "
                   "ON CONFLICT(symbol,period,key) DO UPDATE SET value=excluded.value",
                   [(symbol, it["period"], it["key"], it["value"]) for it in items])
    if commit:
        db.commit()


def upsert_stocks(db, stocks):
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    db.executemany(
        "INSERT INTO stocks(symbol,exchange,name,industry,sector,type,updated) VALUES(?,?,?,?,?,?,?) "
        "ON CONFLICT(symbol) DO UPDATE SET exchange=excluded.exchange,name=excluded.name,"
        "industry=excluded.industry,sector=excluded.sector,type=excluded.type,updated=excluded.updated",
        [(s["symbol"].upper(), s.get("exchange"), s.get("name"), s.get("industry"), s.get("sector") or "non",
          s.get("type") or "STOCK", now) for s in stocks])
    db.commit()


def upsert_qpx(db, qend, closes, date=None):
    """Giá đóng cửa (chưa điều chỉnh) phiên cuối của một quý cho nhiều mã: {mã: giá}. Dùng tính P/E lịch sử."""
    db.executemany("INSERT INTO qpx(symbol,qend,close,date) VALUES(?,?,?,?) "
                   "ON CONFLICT(symbol,qend) DO UPDATE SET close=excluded.close,date=excluded.date",
                   [(k, qend, v, date or qend) for k, v in closes.items() if v])
    db.commit()


def load_qpx(db, symbol):
    return {r["qend"]: r["close"] for r in db.execute("SELECT qend,close FROM qpx WHERE symbol=?", (symbol,))}


def upsert_industries(db, m):
    """Phân ngành ICB: {mã: (cấp 2, cấp 3)}. Bảng riêng nên không bị ghi đè khi làm mới danh sách mã."""
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    db.executemany("INSERT INTO ind(symbol,l2,l3,updated) VALUES(?,?,?,?) ON CONFLICT(symbol) DO UPDATE SET "
                   "l2=excluded.l2,l3=excluded.l3,updated=excluded.updated",
                   [(k, v[0], v[1], now) for k, v in m.items()])
    db.commit()


def industries(db):
    return {r["symbol"]: (r["l2"], r["l3"]) for r in db.execute("SELECT symbol,l2,l3 FROM ind")}


def stock_list(db):
    return rows(db, "SELECT * FROM stocks WHERE type='STOCK' OR type IS NULL ORDER BY symbol")


def bars(db, symbol, limit=400):
    r = rows(db, "SELECT * FROM prices WHERE symbol=? ORDER BY date DESC LIMIT ?", (symbol, limit))
    return r[::-1]


def last_price_date(db, symbol):
    r = db.execute("SELECT MAX(date) d FROM prices WHERE symbol=?", (symbol,)).fetchone()
    return r["d"] if r and r["d"] else None


def backup(db, dest_dir, keep=None):
    """Chép nguyên vẹn CSDL (API backup của SQLite, an toàn khi đang ghi) sang thư mục đích, giữ N bản gần nhất."""
    keep = keep or config.BACKUP_KEEP
    os.makedirs(dest_dir, exist_ok=True)
    path = os.path.join(dest_dir, f"vninvest-{time.strftime('%Y%m%d')}.db")
    tmp = path + ".tmp"
    dst = sqlite3.connect(tmp)
    try:
        db.backup(dst)
    finally:
        dst.close()
    os.replace(tmp, path)
    for old in sorted(glob.glob(os.path.join(dest_dir, "vninvest-*.db")))[:-keep]:
        try:
            os.remove(old)
        except OSError:
            pass
    return path


def upsert_ratios(db, data, commit=True):
    """data: {mã: {khóa: (ngày, giá trị)}} → bảng ratios (chỉ số do VNDirect tính sẵn)."""
    n = 0
    for sym, d in data.items():
        for k, (day, v) in d.items():
            db.execute("INSERT INTO ratios(symbol,key,value,date) VALUES(?,?,?,?) "
                       "ON CONFLICT(symbol,key) DO UPDATE SET value=excluded.value, date=excluded.date", (sym, k, v, day))
            n += 1
    if commit:
        db.commit()
    return n


def load_ratios(db, symbol):
    return {r["key"]: r["value"] for r in db.execute("SELECT key, value FROM ratios WHERE symbol=?", (symbol,)).fetchall()}


def save_notes(db, symbol, period, url, method, payload, commit=True):
    import json as _json
    db.execute("INSERT INTO notes(symbol,period,url,fetched,method,json) VALUES(?,?,?,?,?,?) "
               "ON CONFLICT(symbol) DO UPDATE SET period=excluded.period, url=excluded.url, fetched=excluded.fetched, "
               "method=excluded.method, json=excluded.json",
               (symbol, period, url, time.strftime("%Y-%m-%d %H:%M"), method, _json.dumps(payload, ensure_ascii=False)))
    if commit:
        db.commit()


def load_notes(db, symbol):
    import json as _json
    r = db.execute("SELECT period,url,fetched,method,json FROM notes WHERE symbol=?", (symbol,)).fetchone()
    if not r:
        return None
    d = _json.loads(r["json"])
    d.update(period=r["period"], url=r["url"], fetched=r["fetched"], method=r["method"])
    return d

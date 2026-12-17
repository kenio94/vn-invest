"""Nguồn dữ liệu: VNDirect (API công khai không cần khóa) và dữ liệu mẫu để thử nghiệm.

LƯU Ý QUAN TRỌNG
- Các endpoint VNDirect là API công khai không có tài liệu chính thức, có thể đổi/chặn bất kỳ lúc nào.
  Tên miền cũ finfo-api.vndirect.com.vn đã ngừng (không phân giải được); tên miền hiện dùng là
  api-finfo.vndirect.com.vn (đã kiểm chứng trên máy người dùng ngày 10/12/2026).
  Provider tự chuyển sang dchart khi finfo lỗi. Nếu cả hai hỏng, dùng `import-prices` / `import-fin` (CSV).
- Giá ATO/ATC: các API này trả giá mở cửa (= giá khớp ATO) và đóng cửa (= giá khớp ATC),
  KHÔNG trả khối lượng ATO/ATC riêng. Cột ato_vol/atc_vol để trống trừ khi nguồn khác cung cấp.
"""
import datetime as dt
import math
import random
import statistics
import time
import zlib

from . import config, fin_map

VN = config.VN_TZ
FINFO = "https://api-finfo.vndirect.com.vn/v4"
DCHART = "https://dchart-api.vndirect.com.vn/dchart/history"


def _pq(date_str):
    y, m = int(date_str[:4]), int(date_str[5:7])
    return f"{y}Q{(m - 1) // 3 + 1}"


def guess_sector(name, industry=""):
    """Nhận diện nhóm tài chính theo tên công ty/ngành (BCTC của nhóm này có cấu trúc khác)."""
    t = f"{name or ''} {industry or ''}".lower()
    if "ngân hàng" in t or "bank" in t:
        return "bank"
    if "chứng khoán" in t or "securities" in t:
        return "sec"
    if "bảo hiểm" in t or "insurance" in t:
        return "ins"
    return "non"


class Provider:
    name = "base"
    note = ""
    supports_bulk = False
    supports_bulk_fin = False

    def financials_by_quarter(self, fiscal_date):
        """BCTC của TẤT CẢ mã trong một quý: {symbol: [{period,key,value}]}."""
        raise NotImplementedError

    def ratios_latest(self):
        """Chỉ số VNDirect tính sẵn (số CP lưu hành, vốn hóa, P/E, P/B, cổ tức, ROE...) cho cả thị trường:
        {mã: {khóa: (ngày, giá trị)}}. Nguồn không có → {}."""
        return {}

    def list_stocks(self):
        raise NotImplementedError

    def prices_by_date(self, date):
        """Giá của TẤT CẢ mã trong một ngày: {symbol: bar}. Rỗng nếu không phải ngày giao dịch."""
        raise NotImplementedError

    def prices(self, symbol, start, end):
        raise NotImplementedError

    def industries(self):
        """Phân ngành ICB của cả thị trường: {mã: (tên ngành cấp 2, tên ngành cấp 3)}. Nguồn không có → {}."""
        return {}

    def index_prices(self, symbol, start, end):
        return self.prices(symbol, start, end)

    def financials(self, symbol, since_year=2018):
        raise NotImplementedError


# ---------------------------------------------------------------- VNDirect
class VNDirectProvider(Provider):
    name = "vndirect"

    def __init__(self):
        import requests
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": "Mozilla/5.0 (vninvest personal tool)", "Accept": "application/json, text/plain, */*"})

    def _get(self, url, params, tries=3):
        last = None
        for i in range(tries):
            try:
                time.sleep(config.HTTP_SLEEP)
                r = self.s.get(url, params=params, timeout=config.HTTP_TIMEOUT)
                r.raise_for_status()
                return r.json()
            except Exception as e:  # noqa: BLE001
                last = e
                time.sleep(1.5 * (i + 1))
        raise RuntimeError(f"{url}: {last}")

    @staticmethod
    def _scale(bars):
        """Một số endpoint trả giá theo nghìn đồng. Nếu giá trung vị < 1000 thì nhân 1000."""
        if bars and statistics.median(b["close"] for b in bars) < 1000:
            for b in bars:
                for k in ("ref", "ceil", "floor", "open", "high", "low", "close"):
                    if b.get(k) is not None:
                        b[k] *= 1000
                if b.get("value") is None and b.get("volume"):
                    b["value"] = b["volume"] * b["close"]
        return bars

    supports_bulk = True

    @staticmethod
    def _conv(d):
        if not d.get("close"):
            return None
        adj = (d["adClose"] / d["close"]) if d.get("adClose") and d["close"] else 1.0
        return dict(date=d["date"][:10], ref=d.get("basicPrice"), ceil=d.get("ceilingPrice"),
                    floor=d.get("floorPrice"), open=d.get("open") or d["close"],
                    high=d.get("high") or d["close"], low=d.get("low") or d["close"], close=d["close"],
                    adj=adj, volume=d.get("nmVolume"), value=d.get("nmValue"), ato_vol=None, atc_vol=None)

    def _finfo_prices(self, symbol, start, end):
        q = f"code:{symbol}~date:gte:{start}~date:lte:{end}"
        js = self._get(f"{FINFO}/stock_prices", {"sort": "date", "size": 9999, "page": 1, "q": q})
        out = [b for b in map(self._conv, js.get("data", [])) if b]
        out.sort(key=lambda b: b["date"])
        return self._scale(out)

    def prices_by_date(self, date):
        """Giá mọi mã trong một ngày (q=date:YYYY-MM-DD, đã kiểm chứng: ~1.560 dòng gồm cả ETF/chỉ số)."""
        js = self._get(f"{FINFO}/stock_prices", {"q": f"date:{date}", "size": 5000, "page": 1})
        rows = [(d.get("code"), self._conv(d)) for d in js.get("data", [])]
        rows = [(c, b) for c, b in rows if c and b and b["date"] == str(date)]
        if not rows:
            return {}
        bars = self._scale([b for _, b in rows])      # quy đổi đơn vị theo CẢ ngày, không theo từng mã
        return {c: b for (c, _), b in zip(rows, bars)}

    def list_stocks(self):
        """Danh sách mã niêm yết (đã kiểm chứng: ~1.516 mã = 412 HOSE + 299 HNX + 805 UPCOM)."""
        last = None
        for q in ("type:STOCK~status:listed~floor:HOSE,HNX,UPCOM", "type:STOCK~status:listed"):
            try:
                js = self._get(f"{FINFO}/stocks", {"q": q, "size": 3000, "page": 1})
                out = []
                for r in js.get("data", []):
                    fl = (r.get("floor") or "").upper()
                    if fl not in config.EXCHANGES or not r.get("code"):
                        continue
                    nm = r.get("companyName") or r.get("companyNameEng") or ""
                    ind = r.get("industryName") or r.get("industryNameEn") or ""
                    out.append(dict(symbol=r["code"], exchange=fl, name=nm, industry=ind,
                                    sector=guess_sector(nm, ind), type=r.get("type") or "STOCK"))
                if len(out) >= 100:
                    return out
                last = f"chỉ nhận {len(out)} mã"
            except Exception as e:  # noqa: BLE001
                last = e
        raise RuntimeError(f"Không lấy được danh sách mã niêm yết: {last}. Dùng: import-universe file.csv")

    def industries(self):
        """VNDirect industry_classification (ICB): mỗi ngành có codeList các mã. Đã kiểm chứng 12/2026:
        19 ngành cấp 2, 42 ngành cấp 3, phủ ~2.100 mã."""
        out = {}
        for lv in (2, 3):
            js = self._get(f"{FINFO}/industry_classification", {"q": f"industryLevel:{lv}", "size": 500, "page": 1})
            for r in js.get("data", []):
                name = (r.get("vietnameseName") or r.get("englishName") or "").strip()
                for c in (r.get("codeList") or "").split(","):
                    c = c.strip().upper()
                    if c and name:
                        cur = out.get(c, ("", ""))
                        out[c] = (name, cur[1]) if lv == 2 else (cur[0], name)
        return out

    def _dchart(self, symbol, start, end):
        t0 = int(dt.datetime.fromisoformat(str(start)).replace(tzinfo=VN).timestamp())
        t1 = int(dt.datetime.fromisoformat(str(end)).replace(tzinfo=VN).timestamp()) + 86400
        js = self._get(DCHART, {"symbol": symbol, "resolution": "D", "from": t0, "to": t1})
        if js.get("s") != "ok":
            raise RuntimeError(f"dchart {symbol}: {js.get('s')}")
        out, prev = [], None
        for t, o, h, l, c, v in zip(js["t"], js["o"], js["h"], js["l"], js["c"], js["v"]):
            d = dt.datetime.fromtimestamp(t, VN).date().isoformat()
            out.append(dict(date=d, ref=prev, ceil=None, floor=None, open=o, high=h, low=l, close=c,
                            adj=1.0, volume=v, value=None, ato_vol=None, atc_vol=None))
            prev = c
        return out

    def prices(self, symbol, start, end):
        try:
            bars = self._finfo_prices(symbol, start, end)
            if bars:
                return bars
        except Exception as e:  # noqa: BLE001
            self.note = f"finfo lỗi ({e}); chuyển sang dchart"
        return self._scale(self._dchart(symbol, start, end))

    def index_prices(self, symbol, start, end):
        try:
            return self._dchart(symbol, start, end)
        except Exception as e:  # noqa: BLE001
            self.note = f"dchart index lỗi ({e}); thử finfo"
            return self._finfo_prices(symbol, start, end)

    def raw_financials(self, symbol, since_year=2018):
        q = f"code:{symbol}~reportType:QUARTER~fiscalDate:gte:{since_year}-01-01"
        js = self._get(f"{FINFO}/financial_statements", {"q": q, "sort": "fiscalDate", "size": 20000, "page": 1})
        return js.get("data", [])

    supports_bulk_fin = True
    FIN_PAGE = 10000

    RATIO_KEYS = {"OUTSTANDING_SHARES": "shares", "MARKETCAP": "mcap_vnd", "PRICE_TO_EARNINGS": "pe_vnd",
                  "PRICE_TO_BOOK": "pb_vnd", "DIVIDEND_YIELD": "div_yield", "BVPS_CR": "bvps_vnd",
                  "ROAE_TR_AVG5Q": "roe", "ROAA_TR_AVG5Q": "roa", "EPS_TR": "eps_vnd"}
    RATIO_DAILY = ("OUTSTANDING_SHARES", "MARKETCAP", "PRICE_TO_EARNINGS", "PRICE_TO_BOOK", "DIVIDEND_YIELD", "BVPS_CR")
    RATIO_QUARTER = ("ROAE_TR_AVG5Q", "ROAA_TR_AVG5Q", "EPS_TR")

    def ratios_latest(self):
        """Đã kiểm chứng (12/2026, khớp màn hình 'Chỉ số cơ bản' của app VNDirect): /ratios?q=ratioCode:<mã>~reportDate:gte:<ngày>.
        Mỗi (mã, chỉ số) có nhiều ngày → lấy ngày mới nhất. Chỉ số theo ngày xét 7 ngày gần nhất, chỉ số theo quý xét 130 ngày."""
        today = dt.date.today()
        best = {}
        for codes, back in ((self.RATIO_DAILY, 7), (self.RATIO_QUARTER, 130)):
            q = f"ratioCode:{','.join(codes)}~reportDate:gte:{(today - dt.timedelta(days=back)).isoformat()}"
            page = 1
            while page <= 60:
                js = self._get(f"{FINFO}/ratios", {"q": q, "size": self.FIN_PAGE, "page": page})
                data = js.get("data", [])
                for r in data:
                    key, sym, val, day = self.RATIO_KEYS.get(r.get("ratioCode")), r.get("code"), r.get("value"), r.get("reportDate")
                    if not key or not sym or val is None or not day:
                        continue
                    cur = best.setdefault(sym, {}).get(key)
                    if cur is None or day > cur[0]:
                        best[sym][key] = (day, float(val))
                if len(data) < self.FIN_PAGE:          # như BCTC: không tin totalPages từ trang 2
                    break
                page += 1
        return best

    def financials_by_quarter(self, fiscal_date):
        """Một lần gọi cho cả thị trường: q=reportType:QUARTER~fiscalDate:<ngày cuối quý>~itemCode:<17 mã khoản mục>.
        Đã kiểm chứng (12/2026): ~1.100 công ty/quý, ~1,5 giây, ~2 MB. Có phân trang phòng khi vượt size."""
        codes = ",".join(str(c) for c in fin_map.all_codes())
        q = f"reportType:QUARTER~fiscalDate:{fiscal_date}~itemCode:{codes}"
        best, page = {}, 1
        while page <= 100:
            js = self._get(f"{FINFO}/financial_statements", {"q": q, "size": self.FIN_PAGE, "page": page})
            data = js.get("data", [])
            for r in data:
                key, pri = fin_map.match_code(r.get("itemCode"))
                val, sym = r.get("numericValue"), r.get("code")
                if not key or val is None or not sym or not r.get("fiscalDate"):
                    continue
                slot = (sym, _pq(r["fiscalDate"]), key)
                if slot not in best or pri < best[slot][0]:
                    best[slot] = (pri, float(val))
            # KHÔNG tin totalPages ở trang 2 trở đi (API thật báo totalPages=1 ở trang 2 dù còn trang 3):
            # chỉ dừng khi một trang trả về ít dòng hơn kích thước trang.
            if len(data) < self.FIN_PAGE:
                break
            page += 1
        out = {}
        for (sym, p, k), (_, v) in best.items():
            out.setdefault(sym, []).append(dict(period=p, key=k, value=v))
        return out

    def financials(self, symbol, since_year=2018):
        """BCTC quý. API trả từng khoản mục theo itemCode (không có tên) và giá trị TỪNG QUÝ (không lũy kế)."""
        best = {}
        for r in self.raw_financials(symbol, since_year):
            if r.get("reportType") not in (None, "QUARTER"):
                continue
            key, pri = fin_map.match_code(r.get("itemCode"))
            if key is None and r.get("itemName"):
                key, pri = fin_map.match(r.get("itemName"), r.get("itemNameEn"))
            val = r.get("numericValue")
            if not key or val is None or not r.get("fiscalDate"):
                continue
            slot = (_pq(r["fiscalDate"]), key)
            if slot not in best or pri < best[slot][0]:
                best[slot] = (pri, float(val))
        return [dict(period=p, key=k, value=v) for (p, k), (_, v) in best.items()]


# ---------------------------------------------------------------- Dữ liệu mẫu
def demo_exchange(sym):
    if sym in config.UNIVERSE or sym == config.INDEX_SYMBOL or not sym.startswith("DM"):
        return "HOSE"
    return ("HOSE", "HNX", "UPCOM")[int(sym[2:]) % 3]


class MockProvider(Provider):
    """Dữ liệu tổng hợp, xác định theo mã. CHỈ để thử giao diện; không phản ánh thị trường thật."""
    name = "mock"

    def _rng(self, symbol):
        return random.Random(zlib.crc32(symbol.encode()))

    def list_stocks(self):
        """Danh sách GIẢ: VN30 (mã thật, dữ liệu giả) + DM001..DM090 (mã giả) trên 3 sàn."""
        syms = list(config.UNIVERSE) + [f"DM{i:03d}" for i in range(1, 91)]
        return [dict(symbol=s, exchange=demo_exchange(s), name="Công ty mẫu " + s,
                     industry="", sector=config.SECTOR.get(s, "non"), type="STOCK") for s in syms]

    def prices(self, symbol, start, end):
        rng = self._rng(symbol)
        end_d = dt.date.fromisoformat(str(end))
        days, d = [], end_d
        while len(days) < 520:
            if d.weekday() < 5:
                days.append(d)
            d -= dt.timedelta(days=1)
        days.reverse()
        # kịch bản theo mã để demo đủ loại tín hiệu
        mode = zlib.crc32(symbol.encode()) % 5       # 0 breakout, 1 pullback, 2 xu hướng giảm, 3 đi ngang, 4 tăng đều
        base = 20000 + (zlib.crc32(symbol.encode()[::-1]) % 90) * 1000
        drift = {0: 0.0006, 1: 0.0007, 2: -0.0007, 3: 0.0, 4: 0.0008}[mode]
        vol_base = 1_500_000 + (zlib.crc32(symbol.encode()) % 40) * 150_000
        vol_base *= {"HOSE": 1.0, "HNX": 0.15, "UPCOM": 0.01}[demo_exchange(symbol)]
        if symbol == config.INDEX_SYMBOL:
            base, vol_base, drift, mode = 1200.0, 6e8, 0.0009, 4
        px, out, prev = base, [], base
        n = len(days)
        for i, day in enumerate(days):
            shock = (0.004 * math.sin(i / 4.0)) if symbol == config.INDEX_SYMBOL else rng.gauss(0, 0.014)
            dr = drift
            if mode == 0 and i > n - 45:               # nền đi ngang rồi bứt phá ở phiên cuối
                dr = 0.0 if i < n - 1 else 0.045
                shock *= 0.35 if i < n - 1 else 0.2
            if mode == 1 and n - 9 < i < n - 1:        # nhịp chỉnh nhẹ về MA50
                dr = -0.0035
            if mode == 1 and i == n - 1:               # phiên hồi phục
                dr = 0.02
            px = max(px * (1 + dr + shock), 1000 if symbol != config.INDEX_SYMBOL else 100)
            if symbol != config.INDEX_SYMBOL:
                px = round(px / 50) * 50
            o = round(prev * (1 + rng.gauss(0, 0.003)), 2)
            h = max(o, px) * (1 + abs(rng.gauss(0, 0.004)))
            l = min(o, px) * (1 - abs(rng.gauss(0, 0.004)))
            v = vol_base * (1 + abs(rng.gauss(0, 0.35)))
            if mode == 0 and i == n - 1:
                v *= 2.2
            if mode == 1 and i == n - 1:
                v *= 1.3
            out.append(dict(date=day.isoformat(), ref=prev, ceil=round(prev * 1.07, 2), floor=round(prev * 0.93, 2),
                            open=o, high=round(h, 2), low=round(l, 2), close=px, adj=1.0,
                            volume=round(v), value=round(v * px), ato_vol=None, atc_vol=None))
            prev = px
        return [b for b in out if str(start) <= b["date"] <= str(end)]

    def industries(self):
        groups = [("Ngân hàng", "Ngân hàng"), ("Bất động sản", "Bất động sản"), ("Tài nguyên", "Kim loại công nghiệp"),
                  ("Thực phẩm & Đồ uống", "Sản xuất thực phẩm"), ("Công nghệ", "Phần mềm & Dịch vụ máy tính"),
                  ("Dịch vụ tiện ích", "Điện lực")]
        out = {}
        for s in self.list_stocks():
            sym = s["symbol"]
            out[sym] = groups[0] if config.SECTOR.get(sym) == "bank" else groups[1 + zlib.crc32(sym.encode()) % 5]
        return out

    def financials(self, symbol, since_year=2018):
        rng = self._rng(symbol + "fin")
        bank = config.SECTOR.get(symbol) == "bank"
        today = dt.date.today()
        last_q = (today.year * 4 + (today.month - 1) // 3) - 1   # quý đã công bố gần nhất
        quarters = [last_q - i for i in range(39, -1, -1)]
        g = rng.choice([0.01, 0.02, 0.035, 0.05, -0.005])        # tăng trưởng/quý
        scale = 10 ** rng.choice([11, 12, 12, 13])
        gm, nm = rng.uniform(0.15, 0.45), rng.uniform(0.05, 0.18)
        lev = rng.uniform(0.2, 1.4)
        cfo_ratio = rng.choice([1.1, 0.9, 0.6, 0.3])
        if zlib.crc32(symbol.encode()) % 5 in (0, 1) and symbol not in ("ACB", "MSN", "VPB", "SAB", "SHB"):
            g, lev, cfo_ratio = 0.035, 0.3, 1.0                   # để demo có mã đạt cả FA lẫn TA
        out, equity, rev, ytd_cfo, ytd_capex = [], scale * 4.0, scale, 0.0, 0.0
        shares0 = scale * 0.8 / 10000
        for qi, qq in enumerate(quarters):
            y, q = qq // 4, qq % 4 + 1
            p = f"{y}Q{q}"
            rev *= 1 + g + rng.gauss(0, 0.02)
            season = 1.0 + (0.1 if q == 4 else 0)
            R = rev * season
            np_ = R * nm * (1 + rng.gauss(0, 0.04))
            equity += np_ * 0.7
            ytd_cfo = np_ * cfo_ratio * (1 + rng.gauss(0, 0.1))      # từng quý, như API thật
            ytd_capex = -R * 0.05
            paid = shares0 * 10000 * (1 + (0.04 if qi == 12 else 0.0) + (0.03 if qi == 17 else 0.0))
            items = {"net_profit_parent": np_, "equity_total": equity * 1.03, "nci": equity * 0.03,
                     "total_assets": equity * (6 if bank else 1 + lev + 1.2) * (1 + qi * 0.005),
                     "paid_in_capital": paid}
            if not bank:
                items.update({"revenue": R, "gross_profit": R * (gm - 0.002 * qi * (1 if g < 0 else 0)),
                              "pretax_profit": np_ * 1.25, "interest_expense": R * 0.015,
                              "cfo": ytd_cfo, "capex": ytd_capex,
                              "st_debt": equity * lev * 0.6, "lt_debt": equity * lev * 0.4,
                              "cash": equity * 0.25, "st_invest": equity * 0.05,
                              "inventory": R * 0.9 * (1 + (0.25 if cfo_ratio < 0.5 and qi > 14 else 0)),
                              "receivables": R * 0.7})
            out += [dict(period=p, key=k, value=float(v)) for k, v in items.items()]
        return out


def get_provider(name=None):
    name = (name or config.PROVIDER).lower()
    if name == "mock":
        return MockProvider()
    return VNDirectProvider()

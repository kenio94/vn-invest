"""Báo cáo HTML tự chứa (không cần JavaScript, không gọi mạng) để mở trên điện thoại hoặc máy tính.

Dựng sẵn bằng HTML tĩnh để xem được cả trong trình xem trước của OneDrive/Files, nơi script thường bị tắt.
"""
import glob
import html
import json
import os
import time

from . import config, db as dbm, portfolio, signals

LV = {"KHẨN": "urgent", "CHỐT LỜI": "profit", "CẢNH BÁO": "warn", "THÔNG TIN": "info", "CƠ HỘI": "buy"}


# ---------------------------------------------------------------- dữ liệu
def _item(r):
    t = json.loads(r["ta"])
    f = json.loads(r["fa"]) if r.get("fa") else {}
    setup = "Phá nền" if t.get("breakout") and not t.get("extended") else "Nhịp chỉnh" if t.get("pullback") else ""
    return dict(symbol=r["symbol"], exchange=r.get("exchange") or "", name=r.get("name") or "",
                action=r["action"], label=signals.LABEL.get(r["action"], r["action"]), setup=setup,
                fa_pct=r["fa_pct"], fa_rating=r["fa_rating"], entry=r["entry"], stop=r["stop"],
                target1=r["target1"], target2=r["target2"], size=r["size"], reasons=json.loads(r["reasons"]),
                close=t.get("close"), change_pct=t.get("change_pct"), vol_ratio=t.get("vol_ratio"),
                rs_63d=t.get("rs_63d"), value_avg20=t.get("value_avg20"),
                ratios=f.get("ratios", []), flags=f.get("flags", []), fa_period=f.get("period"))


def build(db):
    d = db.execute("SELECT MAX(date) d FROM signals").fetchone()["d"]
    pf = portfolio.positions(db)
    held = {p["symbol"] for p in pf["positions"]}
    buy, ta_only = [], []
    if d:
        for r in dbm.rows(db, "SELECT s.*, k.exchange, k.name FROM signals s LEFT JOIN stocks k "
                              "ON k.symbol=s.symbol WHERE s.date=?", (d,)):
            if r["symbol"] in held:
                continue
            it = _item(r)
            if r["action"] in signals.BUY:
                buy.append(it)
            elif it["setup"]:
                ta_only.append(it)
    buy.sort(key=lambda x: (-(x["fa_pct"] or 0), -(x["rs_63d"] or 0)))
    ta_only.sort(key=lambda x: (-(x["fa_pct"] if x["fa_pct"] is not None else -1), -(x["rs_63d"] or 0)))
    positions = []
    for p in pf["positions"]:
        al = dbm.rows(db, "SELECT level,kind,message,date FROM alerts WHERE symbol=? AND kind NOT LIKE 'MUA%' AND date="
                          "(SELECT MAX(date) FROM alerts WHERE symbol=? AND kind NOT LIKE 'MUA%')",
                      (p["symbol"], p["symbol"]))
        positions.append(dict(p, alerts=al))
    funnel = json.loads(dbm.get_meta(db, "funnel", "{}") or "{}")
    return dict(date=d, price_date=dbm.get_meta(db, "last_price_date"), generated=time.strftime("%Y-%m-%d %H:%M"),
                mode=funnel.get("mode", ""), market=dbm.get_meta(db, "market_text", ""), funnel=funnel,
                demo=dbm.get_meta(db, "demo") == "1", buy=buy, ta_only=ta_only[:40], positions=positions,
                nav=pf["nav"], cash=pf["cash"], market_value=pf["market_value"], capital=pf["capital"],
                total_return=pf["total_return"], unrealized=pf["unrealized"], realized=pf["realized"])


# ---------------------------------------------------------------- định dạng
def esc(x):
    return html.escape(str(x if x is not None else ""))


def n0(x):
    return "–" if x is None else f"{x:,.0f}".replace(",", ".")


def n1(x):
    return "–" if x is None else f"{x:.1f}".replace(".", ",")


def pc(x, signed=False):
    if x is None:
        return "–"
    return (f"{x * 100:+.1f}%" if signed else f"{x * 100:.1f}%").replace(".", ",")


def money(x):
    a = abs(x)
    s = "-" if x < 0 else ""
    if a >= 1e9:
        return s + f"{a / 1e9:.2f}".replace(".", ",") + " tỷ"
    if a >= 1e6:
        return s + f"{a / 1e6:.1f}".replace(".", ",") + " tr"
    return s + n0(a)


def _cls(x):
    return "up" if x and x > 0 else "dn" if x and x < 0 else ""


CSS = """
:root{--bg:#f2f4f3;--card:#fff;--tx:#16201f;--mu:#586663;--bd:#d8dedc;--ac:#0b6b5f;--acs:#dcefec;
--up:#0a7a4b;--dn:#b3261e;--wn:#8a5a00;--wns:#fff1d0;--dns:#fbe5e3;--ups:#def3e8;--ins:#e5ecfa;--in:#1f4fa3}
@media (prefers-color-scheme:dark){:root{--bg:#0f1514;--card:#172120;--tx:#e5ecea;--mu:#9aaaa6;--bd:#2a3836;--ac:#5cc4b5;
--acs:#143330;--up:#4fd18f;--dn:#ff8b82;--wn:#f0bd5a;--wns:#3a2c0e;--dns:#3a1b1a;--ups:#123425;--ins:#182540;--in:#8ab4ff}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--tx);font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:760px;margin:0 auto;padding:12px 16px 40px}
h1{font-size:19px;margin:6px 0 2px}h2{font-size:16px;margin:24px 0 8px}
.mu{color:var(--mu)}.up{color:var(--up)}.dn{color:var(--dn)}small{font-size:12.5px}
.banner{padding:9px 12px;border-radius:8px;margin:10px 0;background:var(--wns);color:var(--wn)}
.bar{background:var(--card);border:1px solid var(--bd);border-radius:10px;padding:10px 12px;margin:10px 0}
.funnel{display:flex;flex-wrap:wrap;gap:4px 14px;margin-top:6px}
.funnel div{white-space:nowrap}.funnel b{font-size:17px}
.card{background:var(--card);border:1px solid var(--bd);border-left:5px solid var(--ac);border-radius:10px;padding:12px;margin:10px 0}
.card.ta{border-left-color:var(--bd)}
.head{display:flex;flex-wrap:wrap;gap:6px 8px;align-items:baseline}
.head b.sym{font-size:18px}
.pill,.tag{display:inline-block;padding:1px 8px;border-radius:10px;font-size:12.5px;font-weight:600}
.pill{background:var(--ins);color:var(--in)}.tag{background:var(--ups);color:var(--up)}
.tag.wait{background:var(--wns);color:var(--wn)}
.fa{margin-left:auto;font-weight:600}
.lv{display:grid;grid-template-columns:repeat(auto-fit,minmax(104px,1fr));gap:8px;margin:10px 0}
.lv div{background:var(--bg);border-radius:8px;padding:6px 8px}
.lv dt{font-size:12px;color:var(--mu)}.lv dd{margin:0;font-weight:600}
ul{margin:6px 0;padding:0;list-style:none}
.fa-list li{display:flex;gap:10px;padding:5px 0;border-top:1px solid var(--bd)}
.sc{min-width:34px;height:22px;text-align:center;border-radius:6px;background:var(--bd);font-size:12.5px;font-weight:700;line-height:22px}
.sc.s2{background:var(--ups);color:var(--up)}.sc.s1{background:var(--wns);color:var(--wn)}.sc.s0{background:var(--dns);color:var(--dn)}
.why{margin:8px 0 0;color:var(--mu)}
.al{display:flex;gap:8px;padding:8px 10px;border-radius:8px;margin:6px 0;background:var(--card);border:1px solid var(--bd)}
.lvl{font-size:12px;font-weight:700;padding:1px 7px;border-radius:9px;height:fit-content;white-space:nowrap}
.urgent{background:var(--dns);color:var(--dn)}.warn{background:var(--wns);color:var(--wn)}
.profit{background:var(--ins);color:var(--in)}.info{background:var(--bd);color:var(--mu)}.buy{background:var(--ups);color:var(--up)}
.row{display:flex;justify-content:space-between;gap:10px;padding:7px 0;border-top:1px solid var(--bd)}
.row:first-child{border-top:0}.row .r{text-align:right}
.kpi{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:8px}
.kpi div{background:var(--card);border:1px solid var(--bd);border-radius:10px;padding:8px 10px}
.kpi small{display:block;color:var(--mu)}.kpi b{font-size:17px}
footer{color:var(--mu);font-size:12.5px;margin-top:26px}
"""


def _levels(it):
    cells = [("Giá hiện tại", n0(it["close"])), ("Vùng mua", n0(it["entry"])), ("Cắt lỗ", n0(it["stop"])),
             ("Mục tiêu 1", n0(it["target1"])), ("Mục tiêu 2", n0(it["target2"])), ("KL gợi ý", n0(it["size"]) + " cp")]
    return '<dl class="lv">' + "".join(f"<div><dt>{a}</dt><dd>{b}</dd></div>" for a, b in cells) + "</dl>"


def _ratios(it):
    out = []
    for r in it["ratios"]:
        s = r.get("score")
        cls, txt = ("s-", "–") if s is None else (f"s{s}", f"{s}/2")
        out.append(f'<li><span class="sc {cls}">{txt}</span><span><b>{r["id"]}. {esc(r["name"])}</b>'
                   f'<br><small class="mu">{esc(r.get("value") or "chưa tính được")}</small></span></li>')
    return '<ul class="fa-list">' + "".join(out) + "</ul>"


def _card(it, buy):
    fa = "chưa có FA" if it["fa_pct"] is None else f'FA {it["fa_pct"] * 100:.0f}% · {esc(it["fa_rating"])}'
    tag = f'<span class="tag{"" if buy else " wait"}">{esc(it["label"] if buy else "Đạt TA, chưa đủ điều kiện")}</span>'
    meta = (f'Thay đổi {pc(it["change_pct"], True)} · KL {n1(it["vol_ratio"])}x TB20 · '
            f'RS 3 tháng {pc(it["rs_63d"], True)} · GTGD TB20 {money(it["value_avg20"] or 0)}')
    body = (_levels(it) if buy else "") + (_ratios(it) if it["ratios"] else "")
    why = "".join(f"<div>{esc(x)}</div>" for x in it["reasons"][: (3 if buy else 1)])
    flags = "".join(f'<div class="dn">⚠ {esc(x)}</div>' for x in it["flags"])
    return (f'<article class="card{"" if buy else " ta"}"><div class="head"><b class="sym">{esc(it["symbol"])}</b>'
            f'<span class="pill">{esc(it["exchange"])}</span>{tag}<span class="fa">{fa}</span></div>'
            f'<small class="mu">{esc(it["name"])}</small><div><small>{meta}</small></div>{body}'
            f'<div class="why">{why}{flags}</div></article>')


def render(d):
    f = d["funnel"]
    h = [f'<!doctype html><html lang="vi"><head><meta charset="utf-8">'
         f'<meta name="viewport" content="width=device-width,initial-scale=1"><title>VN Invest {esc(d["price_date"] or "")}</title>'
         f'<style>{CSS}</style></head><body><main>']
    h.append(f'<h1>Báo cáo VN Invest</h1><div class="mu">Dữ liệu giá đến phiên <b>{esc(d["price_date"] or "chưa có")}</b>'
             f' · tạo lúc {esc(d["generated"])}{" · lượt " + esc(d["mode"]) if d["mode"] else ""}</div>')
    if d["demo"]:
        h.append('<div class="banner">Đây là DỮ LIỆU MẪU tổng hợp, không phải thị trường thật.</div>')
    if d["market"]:
        h.append(f'<div class="bar"><b>Thị trường chung:</b> {esc(d["market"])}'
                 + ('' if f.get("market_ok", True) else ' <span class="dn">— yếu: không mở mua mới theo quy tắc</span>')
                 + '</div>')
    if f:
        steps = [("Toàn sàn", f.get("universe")), ("Có dữ liệu", f.get("with_data")), ("Đủ thanh khoản", f.get("liquid")),
                 ("Đạt TA", f.get("ta_pass")), ("Đạt FA", f.get("fa_pass")), ("Khuyến nghị mua", f.get("buy"))]
        h.append('<div class="bar"><b>Phễu lọc</b><div class="funnel">' +
                 "".join(f'<div><b>{n0(v)}</b><br><small class="mu">{k}</small></div>' for k, v in steps) + "</div></div>")

    urgent = [(p, a) for p in d["positions"] for a in p["alerts"] if a["level"] in ("KHẨN", "CHỐT LỜI", "CẢNH BÁO")]
    h.append('<h2>Cần hành động với danh mục</h2>')
    if urgent:
        for p, a in urgent:
            h.append(f'<div class="al"><span class="lvl {LV.get(a["level"], "info")}">{esc(a["level"])}</span>'
                     f'<span><b>{esc(p["symbol"])}</b> {esc(a["message"])}</span></div>')
    else:
        h.append('<div class="mu">Không có cảnh báo cần hành động.</div>')

    h.append(f'<h2>Khuyến nghị mua ({len(d["buy"])})</h2>')
    h += [_card(it, True) for it in d["buy"]] or [
        '<div class="mu">Chưa có mã nào đạt đủ TA và FA' +
        (' (thị trường chung đang yếu).' if not f.get("market_ok", True) else '.') + '</div>']
    if d["ta_only"]:
        h.append(f'<h2>Đạt kỹ thuật nhưng chưa đủ điều kiện mua ({len(d["ta_only"])})</h2>')
        h += [_card(it, False) for it in d["ta_only"]]

    h.append('<h2>Danh mục</h2><div class="kpi">'
             f'<div><small>Tài sản ròng</small><b>{money(d["nav"])}</b></div>'
             f'<div><small>Tiền mặt</small><b>{money(d["cash"])}</b></div>'
             f'<div><small>Lãi/lỗ chưa chốt</small><b class="{_cls(d["unrealized"])}">{money(d["unrealized"])}</b></div>'
             f'<div><small>So với vốn đầu</small><b class="{_cls(d["total_return"])}">{pc(d["total_return"], True)}</b></div></div>')
    if d["positions"]:
        h.append('<div class="bar" style="margin-top:10px">')
        for p in d["positions"]:
            h.append(f'<div class="row"><span><b>{esc(p["symbol"])}</b><br><small class="mu">{n0(p["qty"])} cp · vốn '
                     f'{n0(p["avg_cost"])} · tỷ trọng {pc(p["weight"])}</small></span><span class="r">{n0(p["last"])}<br>'
                     f'<small class="{_cls(p["pnl"])}">{pc(p["pnl_pct"], True)} ({money(p["pnl"])})</small></span></div>')
        h.append('</div>')
    h.append('<footer>Báo cáo tự động theo quy tắc, không phải lời khuyên đầu tư. Giá và BCTC lấy từ nguồn công khai, '
             'có thể chậm hoặc sai; BCTC chỉ phản ánh các khoản mục đã nhận diện được. Hãy kiểm tra lại trước khi giao dịch.'
             '</footer></main></body></html>')
    return "".join(h)


def write(db, mode="eod"):
    """Ghi bao-cao.html (bản mới nhất) và một bản theo ngày vào OUT_DIR. Trả về danh sách đường dẫn."""
    d = build(db)
    page = render(d)
    os.makedirs(config.OUT_DIR, exist_ok=True)
    paths = []
    names = ["bao-cao.html"] + ([f"bao-cao-{d['price_date']}.html"] if d["price_date"] and mode == "eod" else [])
    for n in names:
        p = os.path.join(config.OUT_DIR, n)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(page)
        os.replace(tmp, p)
        paths.append(p)
    for old in sorted(glob.glob(os.path.join(config.OUT_DIR, "bao-cao-20*.html")))[:-30]:
        try:
            os.remove(old)
        except OSError:
            pass
    return paths

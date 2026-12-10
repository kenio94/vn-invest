"""Web API (Flask) + giao diện một trang + báo cáo HTML cho điện thoại."""
import hmac
import json
import os
import threading

from flask import Flask, Response, jsonify, request, send_from_directory

from . import config, db as dbm, fa, jobs, portfolio, report, signals, ta

STATIC = os.path.join(os.path.dirname(__file__), "static")
_lock = threading.Lock()


def create_app(db=None):
    db = db or dbm.connect()
    app = Flask(__name__, static_folder=STATIC)

    def err(msg, code=400):
        return jsonify(error=str(msg)), code

    # Khi mở cho điện thoại trong mạng nội bộ, đặt VNI_TOKEN để người khác trong cùng Wi-Fi không xem/sửa được.
    @app.before_request
    def guard():
        if not config.TOKEN:
            return None
        tok = request.args.get("token") or request.cookies.get("vni") or ""
        if hmac.compare_digest(tok, config.TOKEN):
            return None
        return Response("Cần mã truy cập. Thêm ?token=<mã> vào địa chỉ.", 401)

    @app.after_request
    def remember(resp):
        if config.TOKEN and request.args.get("token") and hmac.compare_digest(request.args["token"], config.TOKEN):
            resp.set_cookie("vni", config.TOKEN, max_age=90 * 86400, httponly=True, samesite="Lax")
        return resp

    @app.get("/")
    def index():
        return send_from_directory(STATIC, "index.html")

    @app.get("/report")
    def report_page():
        return Response(report.render(report.build(db)), mimetype="text/html")

    @app.get("/api/status")
    def status():
        g = lambda k: dbm.get_meta(db, k)
        return jsonify(provider=config.PROVIDER, demo=g("demo") == "1", last_price_date=g("last_price_date"),
                       last_eod_run=g("last_eod_run"), last_morning_run=g("last_morning_run"),
                       last_portfolio_run=g("last_portfolio_run"), last_fin_run=g("last_fin_run"),
                       market=g("market_text"), capital=portfolio.capital(db),
                       portfolio_hours=config.PORTFOLIO_REFRESH_HOURS, eod_time="%02d:%02d" % config.EOD_TIME,
                       morning_time="%02d:%02d" % config.MORNING_TIME, out_dir=config.OUT_DIR,
                       onedrive=config.ONEDRIVE_DIR, db_path=config.DB_PATH,
                       stocks=len(dbm.stock_list(db)), bulk_disabled=g("bulk_disabled") == "1",
                       log=dbm.rows(db, "SELECT * FROM job_log ORDER BY id DESC LIMIT 15"))

    @app.get("/api/portfolio")
    def pf():
        d = portfolio.positions(db)
        for p in d["positions"]:
            p["alerts"] = dbm.rows(db, "SELECT level,kind,message,date FROM alerts WHERE symbol=? AND date="
                                       "(SELECT MAX(date) FROM alerts WHERE symbol=?) AND kind NOT LIKE 'MUA%'",
                                   (p["symbol"], p["symbol"]))
        return jsonify(d)

    @app.get("/api/shortlist")
    def shortlist():
        return jsonify(report.build(db))

    @app.get("/api/symbols")
    def symbols():
        d = db.execute("SELECT MAX(date) d FROM signals").fetchone()["d"]
        order = "CASE action WHEN 'MUA_BREAKOUT' THEN 0 WHEN 'MUA_NHIP_CHINH' THEN 1 WHEN 'THEO_DOI' THEN 2 ELSE 3 END"
        sig = [r["symbol"] for r in dbm.rows(db, f"SELECT symbol FROM signals WHERE date=? ORDER BY {order}, "
                                                 "fa_pct DESC LIMIT 300", (d,))] if d else []
        held = [p["symbol"] for p in portfolio.positions(db)["positions"]]
        return jsonify(symbols=list(dict.fromkeys(held + sig)))

    @app.get("/api/symbol/<sym>")
    def symbol(sym):
        sym = sym.upper()
        raw = dbm.bars(db, sym, 420)
        if not raw:
            return err("Chưa có dữ liệu giá cho " + sym, 404)
        c = [b["close"] * (b.get("adj") or 1) for b in raw]
        n = min(150, len(c))
        series = [dict(date=raw[i]["date"], close=c[i], ma50=ta.sma(c, 50, i + 1), ma200=ta.sma(c, 200, i + 1))
                  for i in range(len(c) - n, len(c))]
        t = ta.analyze(raw, dbm.bars(db, config.INDEX_SYMBOL, 300))
        res = fa.analyze(db, sym, raw[-1]["close"])
        m = db.execute("SELECT * FROM manual WHERE symbol=?", (sym,)).fetchone()
        sg = db.execute("SELECT * FROM signals WHERE symbol=? ORDER BY date DESC LIMIT 1", (sym,)).fetchone()
        sg = dict(sg) if sg else None
        if sg:
            sg["reasons"] = json.loads(sg["reasons"])
            sg["label"] = signals.LABEL.get(sg["action"], sg["action"])
            sg.pop("ta", None)
            sg.pop("fa", None)
        info = db.execute("SELECT exchange,name FROM stocks WHERE symbol=?", (sym,)).fetchone()
        return jsonify(symbol=sym, series=series, ta=t, fa=res, manual=dict(m) if m else None, signal=sg,
                       last=raw[-1], info=dict(info) if info else None)

    @app.post("/api/manual/<sym>")
    def manual(sym):
        j = request.get_json(force=True)
        v = lambda k: None if j.get(k) is None else int(bool(j[k]))
        db.execute("INSERT INTO manual(symbol,audit_clean,related_ok,insider_ok,note) VALUES(?,?,?,?,?) "
                   "ON CONFLICT(symbol) DO UPDATE SET audit_clean=excluded.audit_clean,related_ok=excluded.related_ok,"
                   "insider_ok=excluded.insider_ok,note=excluded.note",
                   (sym.upper(), v("audit_clean"), v("related_ok"), v("insider_ok"), j.get("note", "")))
        db.commit()
        return jsonify(ok=True)

    @app.get("/api/alerts")
    def alerts():
        return jsonify(alerts=dbm.rows(db, "SELECT * FROM alerts ORDER BY date DESC, id DESC LIMIT 200"))

    @app.get("/api/trades")
    def trades():
        return jsonify(trades=dbm.rows(db, "SELECT * FROM trades ORDER BY date DESC, id DESC"))

    @app.post("/api/trades")
    def add_trade():
        j = request.get_json(force=True)
        try:
            portfolio.add_trade(db, j["date"], j["symbol"], j["side"], float(j["qty"]), float(j["price"]),
                                j.get("fee"), float(j["stop"]) if j.get("stop") else None,
                                float(j["target"]) if j.get("target") else None, j.get("note", ""))
        except (ValueError, KeyError) as e:
            return err(e)
        return jsonify(ok=True)

    @app.delete("/api/trades/<int:tid>")
    def del_trade(tid):
        portfolio.delete_trade(db, tid)
        return jsonify(ok=True)

    @app.post("/api/import-portfolio")
    def import_pf():
        j = request.get_json(force=True)
        try:
            cap = float(j["capital"]) if j.get("capital") else None
            return jsonify(portfolio.import_positions(db, j.get("text", ""), cap))
        except ValueError as e:
            return err(e)

    @app.post("/api/capital")
    def capital():
        v = float(request.get_json(force=True).get("capital", 0))
        if v <= 0:
            return err("Vốn phải > 0")
        dbm.set_meta(db, "capital", v)
        return jsonify(ok=True)

    @app.post("/api/run/<job>")
    def run(job):
        if job not in jobs.JOBS:
            return err("Job không tồn tại", 404)
        if dbm.get_meta(db, "demo") == "1":
            return err("Đang ở chế độ dữ liệu mẫu. Xóa file data/vninvest.db để chuyển sang dữ liệu thật.", 409)
        if not _lock.acquire(blocking=False):
            return err("Đang có job chạy, thử lại sau", 409)

        def work():
            try:
                jobs.JOBS[job](dbm.connect())
            except Exception as e:  # noqa: BLE001
                dbm.log_job(dbm.connect(), job, "error", str(e))
            finally:
                _lock.release()
        threading.Thread(target=work, daemon=True).start()
        return jsonify(started=job)

    @app.get("/api/methodology")
    def methodology():
        return jsonify(fa=fa.METHODS, not_computed=fa.NOT_COMPUTED, fa_thresholds=config.FA, ta_thresholds=config.TA,
                       risk=dict(per_trade=config.RISK_PER_TRADE, max_weight=config.MAX_WEIGHT))

    return app

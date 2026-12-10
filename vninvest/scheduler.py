"""Bộ lập lịch đơn giản chạy nền (không cần cron). Trạng thái lưu trong DB nên khởi động lại không chạy trùng.

- Sáng (MORNING_TIME, ngày thường): bù dữ liệu còn thiếu, đọc BCTC mới, quét lại, làm mới báo cáo và danh mục
- Cuối ngày (sau EOD_TIME, ngày thường): tải giá cả thị trường, lọc TA → FA, khuyến nghị, cảnh báo, báo cáo, sao lưu
- Danh mục: mỗi PORTFOLIO_REFRESH_HOURS giờ
Job lỗi sẽ được thử lại sau 30 phút. Máy phải đang bật và app đang chạy; mở app muộn thì job của ngày đó chạy bù.
"""
import datetime as dt
import time
import traceback

from . import config, db as dbm, jobs


def _due_hours(db, key, hours, now):
    last = dbm.get_meta(db, key)
    return not last or (now - dt.datetime.fromisoformat(last)).total_seconds() >= hours * 3600


def _once_a_day(db, name, now, fn):
    """Chạy fn tối đa một lần thành công mỗi ngày; nếu lỗi thì thử lại sau 30 phút."""
    day = now.date().isoformat()
    if dbm.get_meta(db, f"{name}_done_day") == day:
        return False
    last_try = dbm.get_meta(db, f"{name}_last_try")
    if last_try and (now - dt.datetime.fromisoformat(last_try)).total_seconds() < 1800:
        return False
    dbm.set_meta(db, f"{name}_last_try", now.isoformat(timespec="seconds"))
    if fn() != "error":
        dbm.set_meta(db, f"{name}_done_day", day)
    return True


def tick(db, now=None, prov=None):
    now = now or dt.datetime.now(jobs.VN)
    ran = []
    minutes = now.hour * 60 + now.minute
    morning = config.MORNING_TIME[0] * 60 + config.MORNING_TIME[1]
    eod = config.EOD_TIME[0] * 60 + config.EOD_TIME[1]
    if now.weekday() < 5 and eod <= minutes and _once_a_day(db, "eod", now, lambda: jobs.job_eod(db, prov)):
        ran.append("eod")
    elif now.weekday() < 5 and morning <= minutes < eod and \
            _once_a_day(db, "morning", now, lambda: jobs.job_morning(db, prov)):
        ran.append("morning")
    if _due_hours(db, "last_portfolio_run", config.PORTFOLIO_REFRESH_HOURS, now):
        jobs.job_portfolio(db, prov)
        ran.append("portfolio")
    return ran


def run_forever(db=None):
    db = db or dbm.connect()
    print("Scheduler đang chạy (Ctrl+C để dừng).")
    while True:
        try:
            ran = tick(db)
            if ran:
                print(time.strftime("%H:%M:%S"), "đã chạy:", ", ".join(ran))
        except Exception:  # noqa: BLE001
            dbm.log_job(db, "scheduler", "error", traceback.format_exc()[-1500:])
        time.sleep(60)

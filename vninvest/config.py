"""Cấu hình trung tâm. Sửa tại đây hoặc ghi đè bằng biến môi trường VNI_*."""
import os

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _detect_onedrive():
    """Tìm thư mục OneDrive: biến VNI_ONEDRIVE, biến môi trường của Windows, rồi quét thư mục người dùng."""
    cands = [os.environ.get(k) for k in ("VNI_ONEDRIVE", "OneDriveConsumer", "OneDriveCommercial", "OneDrive")]
    try:                                   # Windows: đọc vị trí thật của OneDrive từ registry (đúng cả khi đổi ổ đĩa/tên)
        import winreg
        for acc in ("Personal", "Business1"):
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\Microsoft\OneDrive\Accounts\{acc}") as k:
                    cands.append(winreg.QueryValueEx(k, "UserFolder")[0])
            except OSError:
                pass
    except ImportError:
        pass
    home = os.path.expanduser("~")
    try:
        cands += [os.path.join(home, d) for d in sorted(os.listdir(home)) if d.lower().startswith("onedrive")]
    except OSError:
        pass
    for c in cands:
        if c and os.path.isdir(c):
            return c
    return None


ONEDRIVE_DIR = _detect_onedrive()
# CSDL để CỤC BỘ (SQLite trong thư mục đồng bộ dễ hỏng/khóa). Bản sao lưu và báo cáo HTML mới vào OneDrive.
DB_PATH = os.environ.get("VNI_DB", os.path.join(BASE, "data", "vninvest.db"))
OUT_DIR = os.environ.get("VNI_OUT") or (os.path.join(ONEDRIVE_DIR, "VNInvest") if ONEDRIVE_DIR
                                         else os.path.join(BASE, "data", "out"))
BACKUP_KEEP = 7
TOKEN = os.environ.get("VNI_TOKEN", "")      # nếu đặt, giao diện web yêu cầu ?token=... (dùng khi mở cho điện thoại)
TZ = "Asia/Ho_Chi_Minh"
# Việt Nam không có giờ mùa hè -> dùng UTC+7 cố định, không cần gói tzdata trên Windows
from datetime import timezone as _tz, timedelta as _td
VN_TZ = _tz(_td(hours=7), "ICT")
PROVIDER = os.environ.get("VNI_PROVIDER", "vndirect")  # vndirect | mock | csv
HTTP_TIMEOUT = 60          # request giá theo ngày trả ~600 KB, có lúc mất 10-20 giây
HTTP_SLEEP = 0.35          # giây nghỉ giữa các request để không bị chặn

# --- Danh sách theo dõi (tạm thời VN30). HOSE rà soát VN30 định kỳ 6 tháng/lần:
# HÃY ĐỐI CHIẾU LẠI với danh sách chính thức tại hose.vn trước khi dùng thật.
UNIVERSE = ["ACB", "BCM", "BID", "BVH", "CTG", "FPT", "GAS", "GVR", "HDB", "HPG",
            "MBB", "MSN", "MWG", "PLX", "POW", "SAB", "SHB", "SSB", "SSI", "STB",
            "TCB", "TPB", "VCB", "VHM", "VIB", "VIC", "VJC", "VNM", "VPB", "VRE"]
INDEX_SYMBOL = "VNINDEX"

# --- Quét toàn thị trường (HOSE, HNX, UPCOM)
EXCHANGES = ("HOSE", "HNX", "UPCOM")
STOCKS_REFRESH_DAYS = 7            # làm mới danh sách mã niêm yết
SCREEN_MAX_CANDIDATES = 100        # tối đa số mã qua TA được đưa sang bước FA (xếp theo sức mạnh tương đối)
SEED_DAYS = 14                     # lần đầu: tải giá toàn thị trường của ~10 phiên gần nhất để biết mã nào còn thanh khoản
BACKFILL_MIN_VALUE = 3e9           # chỉ tải lịch sử 2 năm cho mã có GTGD TB >= 3 tỷ/phiên (thấp hơn ngưỡng TA 15 tỷ)
BACKFILL_MAX = 700                 # tối đa số mã tải lịch sử mỗi lần chạy
BACKFILL_WORKERS = 4               # số luồng tải song song
FA_MAX_FETCH = 60                  # tối đa số mã tải BCTC mỗi lần chạy (tránh bị chặn)
MORNING_TIME = (8, 30)

# Nhóm ngành (ghi đè; nhóm còn lại lấy từ danh sách mã niêm yết): 'bank' | 'sec' (chứng khoán) | 'ins' (bảo hiểm) | còn lại là phi tài chính
SECTOR = {s: "bank" for s in ["ACB", "BID", "CTG", "HDB", "MBB", "SHB", "SSB", "STB",
                              "TCB", "TPB", "VCB", "VIB", "VPB"]}
SECTOR.update({"SSI": "sec", "BVH": "ins"})

# BCTC quý của Việt Nam thường báo lưu chuyển tiền tệ LŨY KẾ từ đầu năm. Đặt True để app tự tách ra từng quý.
# Cần kiểm chứng với nguồn thật bằng lệnh probe-fin (xem README).
CF_CUMULATIVE = False   # API VNDirect trả LCTT từng quý (đã kiểm chứng: tổng 4 quý FPT = số cả năm)

# --- Lịch chạy (giờ Việt Nam)
PORTFOLIO_REFRESH_HOURS = 8        # cập nhật danh mục mỗi 8 giờ
EOD_TIME = (15, 30)                # chạy sau khi đóng cửa (ATC kết thúc 14:45)
FIN_STALE_DAYS = 3                 # tải lại BCTC nếu dữ liệu cũ hơn N ngày
FIN_QUARTERS = 40                  # số quý BCTC giữ trong CSDL (10 năm: lợi nhuận 7–10 năm cho Buffett, CAGR 5 năm cho PEG)
QPX_QUARTERS = 20                  # số quý lưu giá cuối quý để tính P/E trung bình 5 năm
IND_REFRESH_DAYS = 7               # làm mới phân ngành ICB
FIN_RECENT_DAYS = 135              # quý kết thúc chưa quá N ngày: còn công ty nộp muộn/điều chỉnh → tải lại định kỳ
FIN_RECENT_REFRESH_DAYS = 2        # chu kỳ tải lại các quý gần đây

# --- Phí giao dịch mặc định (có thể ghi đè từng lệnh)
FEE_BUY = 0.0015
FEE_SELL = 0.0015
TAX_SELL = 0.001                   # thuế TNCN 0,1% trên giá trị bán

# --- Quản trị vốn
CAPITAL = 1_000_000_000            # vốn ban đầu (VNĐ), chỉnh được trong giao diện
RISK_PER_TRADE = 0.01              # rủi ro tối đa 1% vốn cho mỗi lệnh
MAX_WEIGHT = 0.20                  # tỷ trọng tối đa 1 mã
LOT = 100

# --- Ngưỡng chấm điểm FA (tham khảo, chỉnh theo khẩu vị rủi ro)
FA = dict(
    growth_good=0.15, growth_ok=0.08,
    roe_good=0.15, roe_ok=0.10, roa_good=0.05, roa_good_bank=0.01,
    peg_good=1.0, peg_ok=1.5, pb_bank_max=3.0,
    nde_good=0.5, nde_ok=1.0, icr_good=5.0, icr_ok=3.0,
    cfo_good=0.8, cfo_ok=0.5,
    gm_drop_good=-0.005, gm_drop_ok=-0.02, wc_gap_good=0.10, wc_gap_ok=0.20,
    dilution_ok=0.05, dilution_bad=0.10,
    rating_candidate=0.78, rating_watch=0.57,
)

# --- Ngưỡng TA / tín hiệu
TA = dict(
    ma_fast=50, ma_slow=200, pivot_lookback=40, vol_breakout=1.5,
    atr_period=14, atr_stop_mult=2.0, trail_mult=3.0,
    min_stop_pct=0.04, max_stop_pct=0.08, rr_target1=2.0, rr_target2=3.0,
    rs_days=63, min_value_avg20=15e9,   # thanh khoản tối thiểu ~15 tỷ đồng/phiên
    pullback_band=0.03,
)

# Số mã tối đa đọc thuyết minh BCTC (OCR) mỗi lần chạy: OCR chậm, kết quả được lưu nên các lần sau chỉ làm mã mới.
NOTES_PER_RUN = int(os.environ.get("VNI_NOTES_PER_RUN", "0"))   # 0 = không tự tải thuyết minh hàng ngày; chỉ tải khi có yêu cầu phân tích một mã

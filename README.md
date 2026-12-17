# VN Invest

Quét toàn thị trường (HOSE, HNX, UPCOM) mỗi sáng và cuối ngày: **lọc kỹ thuật (TA) trước → đọc BCTC của các mã qua TA → chấm cơ bản (FA) 7 chỉ tiêu → rút gọn thành danh sách khuyến nghị mua**, kèm điểm vào, cắt lỗ, mục tiêu, khối lượng gợi ý và cảnh báo cho danh mục đang giữ. Kết quả xem được trên web (máy tính) và trong một trang HTML (điện thoại).

> Công cụ hỗ trợ theo quy tắc, **không phải lời khuyên đầu tư**. Hãy tự kiểm chứng trước khi giao dịch.

## Trạng thái kiểm thử (đọc trước)

- **Đã chạy thật trên máy Windows của bạn (10/12/2026):** tải 1.516 mã niêm yết (412 HOSE, 299 HNX, 805 UPCOM), giá cả thị trường theo ngày, lịch sử 2 năm của 173 mã đủ thanh khoản, VN-Index, BCTC quý (FPT, VPL...), chạy cả phễu TA → FA, ghi báo cáo và sao lưu vào OneDrive. Mất khoảng 1 phút. 52 bài kiểm thử qua (`python -m unittest discover -s tests`), trong đó có bài dùng **mẫu dữ liệu thật** (`tests/fixtures`).
- **Tên miền VNDirect đã đổi:** `finfo-api.vndirect.com.vn` không còn phân giải được; app dùng `api-finfo.vndirect.com.vn` (API giá, danh sách mã, BCTC) và `dchart-api.vndirect.com.vn` (VN-Index). Nếu một ngày VNDirect đổi nữa, chạy `thu-nguon-du-lieu.bat` để thử nhiều nguồn khác (Vietcap, DNSE, VPS, SSI, Yahoo...) và đọc `data\probe-out.txt`.
- **BCTC:** VNDirect trả khoản mục theo mã số (`itemCode`), không có tên. App ánh xạ 17 mã (`fin_map.CODE_KEYS`) đã đối chiếu với FPT (doanh nghiệp), VCB (ngân hàng), SSI (chứng khoán). Số liệu từng quý, không lũy kế.
- **BCTC tải hàng loạt, lưu sẵn trong CSDL (mới):** một lần gọi cho cả thị trường mỗi quý (~1.150 công ty, ~1,5 giây). Đã chạy thật: 12 quý, 213.000 dòng, ~1.140 công ty/quý. Quý cũ chỉ tải **một lần**; 2 quý gần nhất tải lại mỗi 2 ngày (công ty nộp muộn). Chạy lại thì "0 quý tải mới". Toàn bộ xuất ra `OneDrive\VNInvest\bctc-quy.csv` (mở bằng Excel được). Chạy tay: `cap-nhat-bctc.bat`.
- **Chưa kiểm chứng:** bảo hiểm (VNDirect không trả biểu mẫu riêng nên có thể thiếu số liệu), và việc ứng dụng OneDrive trên điện thoại có hiển thị trang HTML hay không.

## Cài và chạy (Windows)

Bấm đúp lần lượt, không cần giải nén hay dòng lệnh:

1. `cai-dat.bat`: cài Python (nếu thiếu), thư viện và chạy kiểm thử.
2. `cap-nhat-ngay.bat`: chạy ngay một lượt cập nhật thật (mất ~1–3 phút, lần đầu lâu hơn). Kết quả ghi ở `data\run-eod.log`.
3. `chay-app.bat`: mở app (dữ liệu thật) tại http://127.0.0.1:8000 và bật lịch tự cập nhật.
4. Muốn xem thử giao diện bằng dữ liệu giả: `xem-thu-du-lieu-mau.bat`.
5. `kiem-tra-tong-the.bat`: chạy kiểm thử + đồng bộ BCTC + một lượt quét + xuất trang web (kết quả ở `data\tong-the.log`).
6. `cap-nhat-bctc.bat`: tải/làm mới BCTC cả thị trường vào CSDL và xuất `bctc-quy.csv` (kết quả ở `data\run-finsync.log`).
7. Công cụ chẩn đoán (hiếm khi cần): `thu-bctc-hang-loat.bat`, `kiem-tra-ket-noi.bat`, `thu-nguon-du-lieu.bat`, `lay-mau-du-lieu.bat`, `lay-danh-muc-bctc.bat`.

Nếu trước đây bạn đã chạy bản cũ của `chay-app.bat` (tự nạp dữ liệu mẫu), hãy xóa `data\vninvest.db` để dùng dữ liệu thật.

Máy phải bật và cửa sổ `chay-app.bat` còn mở thì lịch tự chạy mới hoạt động.

## Luồng dữ liệu

```
VNDirect ─► danh sách mã (HOSE/HNX/UPCOM) ─► giá tất cả mã (theo ngày; lỗi thì từng mã)
                                                   │
                       Phễu 1: có đủ 225 phiên → đủ thanh khoản (GTGD TB20 ≥ 15 tỷ)
                       Phễu 2: TA: xu hướng tăng + RS ≥ VN-Index + (phá nền hoặc nhịp chỉnh MA50)
                                   │  (thường còn vài chục mã)
                                   ▼
                  tải BCTC CHỈ cho các mã này ─► Phễu 3: FA 7 chỉ tiêu, ≥ 57% điểm
                                   │
                                   ▼
        Khuyến nghị mua (vùng mua, cắt lỗ, mục tiêu, khối lượng) + cảnh báo danh mục
                                   │
                  SQLite (data\vninvest.db) ─► web / bao-cao.html / sao lưu OneDrive
```

Lọc TA trước vì chỉ cần bảng giá, chạy được cho cả ~1.600 mã. BCTC cả thị trường đã được đồng bộ sẵn vào CSDL theo quý (không cần tải lại); chỉ khi một mã còn thiếu dữ liệu mới gọi riêng từng mã (tối đa 60 mã/lần).

Giá: mỗi ngày 1 request cho cả thị trường. Lần đầu tải ~10 phiên gần nhất của mọi mã, rồi tải lịch sử 2 năm (song song) chỉ cho mã có GTGD TB ≥ 3 tỷ/phiên (khoảng 170 mã). Mỗi 7 ngày tải lại để cập nhật giá điều chỉnh sau cổ tức/chia tách.

Khi VN-Index dưới MA50 thì app **không khuyến nghị mua mới** (quy tắc bảo vệ vốn), nên danh sách khuyến nghị có thể trống; các mã đạt TA vẫn hiện ở mục "Đạt kỹ thuật nhưng chưa đủ điều kiện mua".

## Lịch tự chạy (giờ Việt Nam)

| Khi nào | Job | Việc làm |
|---|---|---|
| 08:30 ngày thường | sáng | bù dữ liệu còn thiếu, quét lại với phiên gần nhất, kiểm tra cảnh báo danh mục, làm mới báo cáo |
| Sau 15:30 ngày thường | cuối ngày | tải giá cả thị trường, chạy phễu TA → FA, khuyến nghị, cảnh báo, báo cáo, sao lưu |
| Mỗi 8 giờ | danh mục | cập nhật giá các mã đang giữ, kiểm tra cắt lỗ/trailing |

Job lỗi thử lại sau 30 phút. Mở app muộn thì job của ngày đó chạy bù. Buổi sáng thị trường chưa mở nên dữ liệu giá vẫn là phiên hôm trước; ý nghĩa của lượt sáng là chuẩn bị kế hoạch trước giờ giao dịch và bắt dữ liệu bị lỡ. Ngày lễ ứng dụng không biết trước nên có thể thử tải rồi nhận về rỗng.

## Xem trên điện thoại

1. **Báo cáo HTML trong OneDrive:** sau mỗi lần chạy, app ghi `bao-cao.html` (tĩnh, không cần JavaScript) vào thư mục `VNInvest` trong OneDrive. Mở bằng ứng dụng OneDrive trên điện thoại. *Chưa kiểm chứng:* một số ứng dụng OneDrive chỉ hiện mã nguồn HTML; nếu vậy hãy chọn "Mở bằng" trình duyệt hoặc dùng cách 2.
2. **Cùng Wi-Fi:** bấm đúp `chay-app-dien-thoai.bat`, nó in địa chỉ IP và đường dẫn có mã truy cập (`token.txt`). Trên điện thoại mở `http://<IP>:8000/report?token=...`. Mã truy cập ngăn người khác trong cùng Wi-Fi xem hay sửa danh mục. Khi Windows hỏi tường lửa, chọn mạng riêng tư.
3. Ngoài nhà bạn cần VPN riêng (ví dụ Tailscale). Mình chưa thử cách này.

## Chạy khi tắt laptop và dùng trên iPhone (GitHub miễn phí)

Laptop tắt thì không chạy được gì, nên phần cập nhật được chuyển lên GitHub Actions (máy chủ miễn phí của GitHub):

```
GitHub Actions (08:40 và 15:40 giờ VN, thứ 2–6)        iPhone
  tải giá + BCTC ► sàng lọc TA ► FA ► khuyến nghị  ──►  trang web (GitHub Pages) cài như app
  CSDL lưu trong cache của GitHub                        danh mục CỦA BẠN lưu trong máy (localStorage)
```

- **Quyền riêng tư:** trang web chỉ chứa dữ liệu thị trường (khuyến nghị, giá, chỉ số). **Danh mục, giá vốn, vốn của bạn không bao giờ lên GitHub**; chúng nằm trong bộ nhớ của app trên điện thoại. Điện thoại tự đối chiếu danh mục với giá mới để cảnh báo cắt lỗ/trailing/chốt lời/gãy xu hướng.
- **Cài lên iPhone:** mở đường dẫn trang web bằng **Safari** ► nút Chia sẻ ► **Thêm vào Màn hình chính** ► Thêm. App mở toàn màn hình, xem được cả khi mất mạng (dữ liệu của lần cập nhật gần nhất). Danh mục trong app ở tab **Danh mục**; nhớ bấm **Khác ► Sao chép bản sao lưu** định kỳ.
- **Giới hạn cần biết:** (1) GitHub chạy lịch có thể trễ 10–60 phút giờ cao điểm; (2) kho công khai bị GitHub tạm dừng lịch sau 60 ngày không có hoạt động, workflow có bước tự bật lại nhưng *chưa kiểm chứng*, nếu ngừng cập nhật hãy vào tab Actions ► Run workflow; (3) máy chủ GitHub đặt ở Mỹ, VNDirect có thể chặn; (4) cache CSDL bị xóa sau 7 ngày không dùng, khi đó lần chạy kế tiếp tải lại từ đầu (chậm hơn nhưng không mất dữ liệu thị trường).
- **Thiết lập (một lần):** tạo kho GitHub ► đẩy mã nguồn lên ► Settings ► Pages ► Source = *GitHub Actions* ► tab Actions ► Run workflow. Bản chạy tay `export-site` để thử: `python -m vninvest.cli export-site --out site` rồi mở `site\index.html` qua máy chủ cục bộ.

## Tab Kỹ thuật và chỉ số cơ bản mở rộng (trên PWA điện thoại)

- **Kỹ thuật**: chọn nhóm chỉ báo (RSI, MACD, EMA20, đường MA, khối lượng, giá và nền; đã bỏ Bollinger, Stochastic, ADX) rồi chọn điều kiện (VD RSI quá bán < 30) để xem danh sách mã đạt. Mặc định chỉ mã thanh khoản ≥ 15 tỷ/phiên, có thể bỏ chọn. Bấm một mã để xem chi tiết. Bộ lọc chạy trên mọi mã có ≥ 60 phiên dữ liệu.
- **Chỉ số cơ bản mở rộng** (tab Tra cứu và thẻ khuyến nghị): vốn hóa, EV, lợi nhuận, doanh thu, BVPS, tiền/CP, cổ tức, P/E, P/B, P/C, P/S, P/FCF, PEG, EPS và tăng trưởng (năm, quý, so quý trước, CAGR 3 năm), biên lợi nhuận, ROE, ROA, thanh toán hiện hành/nhanh, nợ/vốn chủ, ICR. Bấm một dòng để xem cách tính.
- BCTC giữ 20 quý (`FIN_QUARTERS`) để tính CAGR 3 năm; lần chạy đầu sau khi cập nhật sẽ tải lại toàn bộ.
- **Chưa có nguồn miễn phí cho VN**: P/E dự phóng, EPS năm sau/quý sau, tăng EPS 5 năm tới, CAPE, số nhân viên, ngày IPO, ngày công bố KQKD sắp tới.
- Số cổ phiếu đang lưu hành và cổ tức lấy từ chỉ số VNDirect tính sẵn (endpoint `/ratios`, tải hàng loạt, bảng `ratios` trong CSDL), nên khớp app VNDirect kể cả khi công ty vừa phát hành cổ phiếu thưởng mà BCTC chưa phản ánh. Vốn hóa, P/E, P/B, EPS tính lại từ số cổ phiếu này. Mã chưa có chỉ số VNDirect thì ước: số cổ phiếu = vốn góp / 10.000, cổ tức từ "cổ tức đã trả" trong lưu chuyển tiền tệ.
- ROE = lợi nhuận công ty mẹ 12 tháng / vốn chủ công ty mẹ bình quân 5 mốc cuối quý (chuẩn CFA); ROA = lợi nhuận mẹ / tổng tài sản bình quân 5 mốc. VNDirect tính ROE bằng lợi nhuận mẹ chia TỔNG vốn chủ (gồm cổ đông thiểu số), đã kiểm chứng khớp từng số HPG, POW, VNM, nên ROE của app cao hơn VNDirect khi có nhiều cổ đông thiểu số.
- Chỉ báo kỹ thuật tự tính từ giá (điều chỉnh theo cổ tức/chia tách), đã đối chiếu khớp thư viện `ta` độc lập (RSI, MACD).
- Khác biệt còn lại so với app VNDirect: VNDirect hiển thị EPS 4 quý theo số cổ phiếu cũ (chưa điều chỉnh), còn app này dùng số cổ phiếu hiện tại để EPS khớp P/E.
- Ứng dụng Flask cục bộ và `bao-cao.html` chưa có tab này (chỉ PWA).

## Danh mục kiểu Aladin (tab Danh mục trên PWA)

Tab Danh mục có 6 mục: **Tổng quan** (tài sản, nợ, tài sản ròng, lãi lỗ, phân bổ, cảnh báo), **Cổ phiếu** (vị thế cổ phiếu có cắt lỗ/chốt lời theo app), **Giao dịch** (mua/bán mọi loại tài sản, lãi lỗ đã chốt), **Nợ**, **Rủi ro** (độ biến động, VaR 95%, đóng góp rủi ro, stress test) và **Cân bằng** (tỷ trọng mục tiêu và gợi ý mua/giảm).
- Tích hợp với app: vị thế ở mục Cổ phiếu được tính vào tổng tài sản; giá cổ phiếu/ETF lấy tự động từ dữ liệu app; biến động của cổ phiếu/ETF trong mô hình rủi ro đo từ giá 6 tháng của chính các mã đang nắm (các nhóm khác dùng giả định cố định).
- Dữ liệu Aladin lưu trong điện thoại (khóa `vninvest.aladin.v1`), nằm trong bản sao lưu ở tab Khác. Có thể khôi phục từ JSON sao lưu của Aladin Mini bản cũ.

## Tab Filter: lọc theo trường phái (trên PWA điện thoại)

Năm thẻ, bấm vào thẻ để xem danh sách mã đạt đủ tiêu chí (có thể chọn "Thiếu ≤ 1" hoặc "Thiếu ≤ 2" để xem mã gần đạt). Mỗi mã hiện từng tiêu chí xanh/đỏ kèm số liệu.
- **Peter Lynch**: PEG 0–1, EPS 12 tháng tăng ≥ 15%, lợi nhuận 3 năm tăng ≥ 10%/năm, P/E ≤ 20, nợ vay/vốn chủ ≤ 0,5.
- **Ray Dalio**: nợ vay ròng/vốn chủ ≤ 0,3, thanh toán hiện hành ≥ 1,5, ICR ≥ 5 (hoặc ít vay), dòng tiền tự do dương, biến động giá năm hóa ≤ 35%, giá trên MA200.
- **William O'Neil (CANSLIM)**: EPS quý ≥ +25%, EPS năm ≥ +25%, ROE ≥ 17%, giá cách đỉnh 52 tuần ≤ 15%, khối lượng ≥ 1,4x, mạnh hơn VN-Index ≥ 5 điểm % (63 phiên), thanh khoản đủ, thị trường chung không xấu.
- **Warren Buffett**: ROE ≥ 15%, biên ròng ≥ 10%, nợ vay/vốn chủ ≤ 0,5, ICR ≥ 5, P/E ≤ 15 và P/E×P/B ≤ 22,5, dòng tiền tự do dương, lợi nhuận 3 năm không giảm.
- **Hao** (bộ lọc của bạn): RSI 50–70, giá trên MA50 và MA200, giá trên EMA20 đang dốc lên, khối lượng ≥ 1,2x, giá nền (phá nền / chỉnh về MA50 / sát đỉnh 52 tuần), điểm 7 FA ≥ 57%.
Ngưỡng là cách quy đổi phổ biến sang thị trường Việt Nam, không phải công thức chính thức của các nhà đầu tư này. Sửa ngưỡng ở mảng `FILTERS` trong `pwa/index.html`.

### Thẻ "Tự chọn" và Price Action
- Thẻ **Tự chọn** cho bạn ghép tiêu chí tùy ý: chạm một tiêu chí để thêm, sửa số ngưỡng ngay trong ô, chạm ✕ để bỏ. Có RSI, MACD, EMA, MA, khối lượng, giá và nền, Price Action và 20 tiêu chí FA (định giá, tăng trưởng, sinh lời, sức khỏe, điểm 7 FA). Lựa chọn được lưu trên máy (localStorage), không lưu trên máy chủ.
- **Price Action** (cũng có thành nhóm riêng ở tab Kỹ thuật): nến nhấn chìm tăng/giảm (cần bối cảnh nhịp chỉnh/nhịp tăng trước đó), búa và sao băng (pin bar gần đáy/đỉnh 20 phiên), nến xanh thân dài, gap tăng giữ vững, inside bar, vượt đỉnh 20 phiên, bật từ hỗ trợ 20 phiên, cấu trúc đỉnh đáy xoay (cao dần/thấp dần). Tính trên giá điều chỉnh.

## Phân tích BCTC chi tiết và thuyết minh (trên PWA)

Nút **Phân tích BCTC chi tiết** nằm ở trang chi tiết mã (ô Tìm mã) và ở thẻ khuyến nghị mua.
- **Phân tích bằng quy tắc** từ BCTC quý đã lưu (12 quý): tăng trưởng doanh thu/lợi nhuận, biên gộp và biên ròng, chất lượng lợi nhuận (dòng tiền kinh doanh / lợi nhuận), phải thu và hàng tồn kho tăng nhanh hơn doanh thu, nợ vay, khả năng trả lãi, thanh toán hiện hành. Ngân hàng, chứng khoán, bảo hiểm chỉ có bản rút gọn. Đây là quy tắc cố định, không phải khuyến nghị.
- **Thuyết minh BCTC**: chỉ có trong file BCTC (PDF) mà doanh nghiệp công bố, không có API cấu trúc nào miễn phí. App tải file từ kho tĩnh của Vietstock
  `static2.vietstock.vn/data/{HOSE|HNX|UPCOM}/{năm}/BCTC/VN/QUY {q}/{MÃ}_Baocaotaichinh_Q{q}_{năm}_{Hopnhat|Congtyme}.pdf`,
  dùng lớp chữ của PDF nếu tốt, nếu hỏng hoặc là ảnh scan thì OCR (poppler + tesseract tiếng Việt, 300 dpi, mô hình `tessdata_best`).
  Sau đó tìm các mục phải thu, hàng tồn kho, chi phí XDCB dở dang, vay ngắn/dài hạn, phải trả, dự phòng, bên liên quan, sự kiện sau ngày kết thúc kỳ; so với đầu năm và đối chiếu tổng.
- Giới hạn: số OCR có thể sai (dòng có số hỏng bị loại thay vì đoán; không khớp tổng thì không phát cảnh báo), một số mã không có file ở kho Vietstock, tóm tắt là trích xuất theo quy tắc chứ không phải mô hình ngôn ngữ.
- Tự chạy: mỗi lần chạy hằng ngày đọc tối đa 8 mã khuyến nghị mới (`VNI_NOTES_PER_RUN`), kết quả lưu trong CSDL nên lần sau bỏ qua. Đọc ngay một mã: Actions → *Cập nhật dữ liệu…* → Run workflow → ô `symbols` (VD `HPG POW`), hoặc `python -m vninvest.cli notes HPG --force` trên máy có tesseract và poppler.

## OneDrive

- **CSDL SQLite để cục bộ** (`data\vninvest.db`). Đặt trực tiếp trong thư mục OneDrive dễ gây khóa/hỏng file khi OneDrive đồng bộ lúc đang ghi.
- **Báo cáo và sao lưu vào OneDrive:** `VNInvest\bao-cao.html`, `VNInvest\bao-cao-YYYY-MM-DD.html` (30 bản gần nhất) và các bản sao lưu `vninvest-YYYYMMDD.db` (7 bản gần nhất, tạo bằng API sao lưu của SQLite nên an toàn khi đang chạy).
- App tự tìm thư mục OneDrive (biến môi trường của Windows, thư mục `OneDrive*` trong thư mục người dùng). Nếu không tìm thấy, nó ghi vào `data\out`. Chỉ định tay: đặt biến `VNI_ONEDRIVE` (thư mục OneDrive) hoặc `VNI_OUT` (thư mục xuất bất kỳ).
- Khôi phục: chép file `.db` sao lưu thành `data\vninvest.db` khi app đang tắt.

## Danh mục và giá vốn của bạn

**Mình không tìm thấy API công khai của VNDirect để lấy danh mục/giá vốn theo tài khoản cá nhân** (SSI, DNSE, TCBS, PHS có, VNDirect thì không thấy; chưa chứng minh là không tồn tại). Cách thay thế:
- Tab **Danh mục** → ô **Nhập danh mục từ công ty chứng khoán**: dán mỗi dòng `Mã  Khối lượng  Giá vốn` (copy từ bảng danh mục của VNDirect). Có dòng tiêu đề ngăn bằng Tab thì nhận cột theo tên. Nhập lại sẽ thay danh sách đã nhập trước đó, các lệnh bạn tự thêm được giữ.
- Hoặc dòng lệnh: `python -m vninvest.cli import-portfolio file.csv --capital 500000000`.
- Đặt "Vốn ban đầu" đúng (tổng tiền + giá trị cổ phiếu) để tiền mặt và tỷ trọng tính đúng.

## Nguồn dữ liệu

| Dữ liệu | Nguồn | Dự phòng |
|---|---|---|
| Danh sách mã + sàn | VNDirect `api-finfo /v4/stocks` ✔ | `import-universe file.csv` (cột `symbol,exchange[,name]`), không có thì quét tạm VN30 |
| Giá tất cả mã theo ngày | VNDirect `/v4/stock_prices?q=date:...` ✔ (~1.560 dòng/ngày) | tải từng mã (finfo → dchart); mã kém thanh khoản chỉ làm mới thứ Hai |
| Giá một mã, VN-Index | VNDirect api-finfo / dchart ✔ | `import-prices MÃ file.csv` |
| BCTC quý | VNDirect `/v4/financial_statements` ✔ (hàng loạt theo quý) | `import-fin file.csv` (cùng định dạng với `bctc-quy.csv`) |

Giá ATO/ATC: giá mở cửa = giá khớp ATO, đóng cửa = giá khớp ATC. API công khai không trả khối lượng ATO/ATC riêng nên hai cột đó để trống (cần API của SSI FastConnect hoặc DNSE nếu muốn). Dữ liệu là cuối ngày, không phải từng tick. Không dùng gói `vnstock` vì trang PyPI của gói bị cách ly tại thời điểm tra cứu.

## 7 chỉ tiêu cơ bản (chi tiết ở tab Phương pháp)

1. Tăng trưởng LNST: CAGR 3 năm của LNST mẹ TTM (hoặc YoY).
2. ROE kèm ROA: LNST TTM / vốn chủ bình quân; / tổng tài sản bình quân.
3. P/E và PEG (P/B cho ngân hàng): EPS = LNST TTM / (vốn góp / 10.000).
4. Nợ ròng/VCSH và ICR.
5. CFO/LNST và FCF (LCTT quý lũy kế được tách thành từng quý).
6. Biên gộp và chất lượng doanh thu (tồn kho, phải thu so với doanh thu).
7. Pha loãng + 3 cờ quản trị bạn tự tick (kiểm toán, bên liên quan, nội bộ).

Mỗi chỉ tiêu 0/1/2 điểm. ≥ 78%: Ứng viên; 57–77%: Theo dõi; dưới 57%: Bỏ qua. Ngân hàng, chứng khoán, bảo hiểm (nhận diện theo tên công ty) tự bỏ chỉ tiêu 4–6.

**Chưa tính được:** NIM, nợ xấu, bao phủ nợ xấu, CAR của ngân hàng; lợi nhuận bất thường; số cổ phiếu lưu hành thực; dự phóng của analyst. FA của ngân hàng vì vậy chỉ dựa trên 4 chỉ tiêu.

## TA và quy tắc vào/thoát

- **Qua TA:** giá > MA50 và > MA200 (MA200 không dốc xuống), RS 63 phiên ≥ VN-Index, GTGD TB20 ≥ 15 tỷ, **và** (đóng cửa vượt đỉnh 40 phiên với KL ≥ 1,5x TB20, chưa vượt quá 5%, **hoặc** nhịp chỉnh ±3% quanh MA50 với nến xanh). Không mua mã đang trần hoặc sàn.
- **Khuyến nghị mua:** qua TA + FA ≥ 57% + VN-Index trên MA50 + không có cờ đỏ FA.
- **Cắt lỗ:** giá vào − 2 ATR(14), kẹp 4–8%. **Mục tiêu:** 2R và 3R. **Khối lượng:** rủi ro ≤ 1% vốn, tỷ trọng ≤ 20%, làm tròn lô 100.
- **Thoát:** chạm cắt lỗ/trailing (3 ATR dưới đỉnh khi đã lãi ≥ 1R); thủng MA200 hoặc MA50 với KL lớn; đạt 2R thì chốt 1/3 và dời cắt lỗ về hòa vốn; FA xấu đi hoặc PEG > 2; vượt tỷ trọng; giá sàn.

Giới hạn thanh khoản mặc định 15 tỷ đồng/phiên sẽ loại hầu hết UPCOM và nhiều mã HNX; chỉnh `config.TA["min_value_avg20"]` nếu muốn.

## Dòng lệnh (tùy chọn)

Chạy trong Command Prompt: `cd %USERPROFILE%\Documents\vn-invest-app` rồi `.venv\Scripts\activate`.

```
python -m vninvest.cli run eod            # chạy ngay job cuối ngày (cũng: morning, portfolio, fundamentals, universe)
python -m vninvest.cli report             # ghi lại bao-cao.html
python -m vninvest.cli backup             # sao lưu CSDL
python -m vninvest.cli probe-universe     # kiểm tra danh sách mã và giá theo ngày
python -m vninvest.cli run finsync        # đồng bộ BCTC cả thị trường + xuất csv
python -m vninvest.cli fin-status         # thống kê BCTC đang lưu
python -m vninvest.cli probe-fin FPT      # kiểm tra ánh xạ khoản mục BCTC
```

## Cấu trúc

```
vninvest/
  config.py     ngưỡng, lịch, đường dẫn OneDrive
  providers.py  VNDirect (danh sách mã, giá theo ngày/từng mã, BCTC) + dữ liệu mẫu
  screen.py     phễu toàn sàn: TA → BCTC → FA
  fa.py, ta.py, fin_map.py
  signals.py    khuyến nghị vào/thoát + cảnh báo
  portfolio.py  giá vốn bình quân, lãi/lỗ, nhập danh mục
  jobs.py, scheduler.py
  report.py     báo cáo HTML tĩnh
  web.py, static/index.html, cli.py
tests/
```

## Cập nhật mỗi giờ, hướng dẫn hành động và giá trực tiếp

- **Lịch tự chạy (GitHub Actions, giờ Việt Nam, thứ Hai–thứ Sáu):** 8:40 (`morning`), mỗi giờ 9:05, 10:05 … 15:05 (`intraday`) và 15:40 (`eod`). Lượt `intraday` chỉ lấy giá tạm tính của phiên hôm nay (một request cho cả thị trường), chạy lại bộ lọc TA/FA và xuất lại trang web; không tải BCTC/thuyết minh và không lưu cache CSDL (nến tạm tính sẽ được ghi đè bằng số chốt phiên ở lượt `eod`). Trong phiên, khối lượng chỉ là tạm tính nên các tín hiệu dựa trên khối lượng có thể chưa đủ. GitHub có thể trễ vài phút so với giờ hẹn.
- **Chạy tay:** `python -m vninvest.cli run intraday` hoặc chạy workflow với `mode = intraday`.
- **Tab Kỹ thuật:** mỗi thẻ và mỗi nhóm có chú thích "nên làm gì" (rê chuột để xem trên máy tính, bấm vào để hiện khung giải thích dưới hàng thẻ trên điện thoại). Nội dung theo tài liệu "Ngưỡng mua theo RSI, EMA20 và Price Action": RSI 50–65 là vùng mua tốt, RSI > 70 là quá mua (không mua đuổi, rủi ro T+2), RSI < 30 là quá bán (không bắt dao rơi), kết hợp 3 lớp xu hướng + động lượng + kích hoạt. Đây là quy ước thực hành, chưa kiểm định bằng dữ liệu và không phải khuyến nghị.
- **Tab Khác → "Tải dữ liệu mới":** mỗi lần bấm, app tải lại data/stocks/fund (bỏ qua bộ nhớ đệm) và giá trực tiếp của các mã đang giữ, rồi báo giờ tải và bản dữ liệu có mới hơn hay không.
- **Danh mục → Cổ phiếu:** nhập mã, ngày mua, khối lượng, giá mua (đồng/cp), cắt lỗ tùy chọn. Thẻ vị thế hiện ngày mua và trạng thái T+2 (chưa tính ngày lễ). Lãi/lỗ dùng giá mới nhất: app gọi trực tiếp API công khai của VNDirect (cho phép gọi từ trình duyệt) cho các mã đang giữ khi mở app, khi bấm "Cập nhật giá" và mỗi 2 phút trong giờ giao dịch; mất mạng thì dùng giá chốt trong dữ liệu. Dấu ● xanh cạnh giá nghĩa là giá trực tiếp. Ngày mua cũng được đưa vào mục Aladin.

## Nạp / rút vốn theo ngày

Danh mục → **Vốn**: ghi từng khoản nạp vốn, rút vốn (có ngày, số tiền, ghi chú) hoặc thu từ bán cổ phiếu/cổ tức (vào tiền mặt nhưng không tính là vốn). Vốn hiện tại = vốn ban đầu (tab Khác) + nạp − rút, và được dùng để tính khối lượng gợi ý, tỷ trọng. "Sổ tiền mặt theo ngày" cộng thêm tiền mua cổ phiếu theo ngày mua ở mục Cổ phiếu để ra tiền mặt cuối mỗi ngày. Dữ liệu nằm trên điện thoại và nằm trong bản sao lưu/khôi phục.

## Phân tích BCTC kiểu chuyên gia

Nút "Phân tích BCTC chi tiết" (tab Tra cứu hoặc thẻ khuyến nghị) giờ cho một báo cáo theo cấu trúc của nhà phân tích: kết luận chung và điểm từng nhóm; (1) tăng trưởng 4 quý và độ tăng tốc; (2) phân rã DuPont của ROE (biên × vòng quay × đòn bẩy) và nguyên nhân ROE đổi; (3) chất lượng lợi nhuận (dòng tiền/lợi nhuận, chỉ số dồn tích, dòng tiền tự do); (4) số ngày thu tiền và tồn kho; (5) cấu trúc vốn (nợ vay ròng, trả lãi, thanh khoản; ngân hàng có phần riêng); (6) đọc thuyết minh (mức tập trung của từng mục, cảnh báo); (7) định giá so với ROE (giả định chi phí vốn 12%, tăng trưởng 5%); kèm danh sách cần theo dõi và câu hỏi đặt ra. Tất cả là quy tắc cố định, không có mô hình AI chạy trong app. Nút **"Sao chép gói phân tích cho Claude"** tạo sẵn lời nhắc "đóng vai chuyên gia Phố Wall" kèm số liệu 8 quý, chỉ số, thuyết minh và 10 yêu cầu phân tích, để dán vào Claude lấy bản diễn giải sâu.

## Claude phân tích BCTC theo yêu cầu (không tải hàng loạt)

Toàn văn BCTC và thuyết minh **chỉ được tải khi bạn yêu cầu phân tích một mã**; app không còn tự đọc thuyết minh hàng ngày (`VNI_NOTES_PER_RUN=0`). Số liệu BCTC dạng bảng của cả thị trường vẫn lấy từ API VNDirect như trước (nhẹ).

Luồng: (1) trong app, mở mã rồi bấm "Phân tích BCTC chi tiết" → "Yêu cầu Claude phân tích", GitHub mở sẵn trang tạo issue `Phân tích BCTC: MÃ`, bạn bấm "Submit new issue"; (2) workflow `phan-tich.yml` (chỉ nhận issue của chủ repo) tải toàn văn BCTC có thuyết minh từ kho Vietstock vào `insights/src/` và gắn nhãn `cho-claude`; (3) Claude đọc gói đó theo `insights/WORKER.md`, viết `insights/MÃ.json`, đăng lên app (chạy `update.yml` mode `publish`) và đóng issue; (4) mở lại mã trong app để xem "Phân tích của Claude". Có thể chạy tay: `python -m vninvest.cli fulltext HPG`.

## Đồng bộ máy tính ↔ điện thoại
Tab Khác → "Đồng bộ máy tính ↔ điện thoại". Dữ liệu (vị thế, nạp/rút vốn, giao dịch/nợ Aladin) được mã hóa AES-GCM bằng mật khẩu riêng của bạn rồi lưu trong một Gist bí mật của chính tài khoản GitHub của bạn (cần token chỉ có quyền gist, tạo một lần trên mỗi thiết bị). Cách gộp: cộng dồn theo mã từng khoản, khoản sửa sau thắng, chỉ xóa ở nơi kia khi bạn tự xóa đúng khoản đó; mất cả loạt dữ liệu do lỗi lưu trữ không bị coi là xóa.

## Bộ lọc trường phái (cập nhật 12/2026)
- **PEG** = P/E ÷ % tăng EPS kép 5 năm (thiếu dữ liệu thì 3 năm); không áp dụng cho DN lỗ/lợi nhuận giảm; không còn dùng tăng trưởng 1 năm thay thế. EPS "điều chỉnh" = LNST công ty mẹ ÷ số cổ phiếu hiện tại (EPS trên BCTC cũ không điều chỉnh cổ phiếu thưởng). Điểm 7 FA vẫn giữ cách tính PEG cũ (CAGR lợi nhuận 3 năm) để không làm đổi khuyến nghị ở tab Mua.
- **Peter Lynch** thêm: tiền mặt ròng > 0, tiền mặt ròng/vốn hóa ≥ 10%, P/E loại tiền mặt ≤ % tăng EPS, chênh lệch tăng tồn kho − tăng doanh thu ≤ +5 điểm %, số ngày tồn kho không tăng quá 15%.
- **O'Neil**: C thêm doanh thu quý ≥ 25% (hoặc tăng tốc 3 quý); A = EPS tăng ≥ 25% mỗi năm trong 3 năm; N thêm "không quá 5% trên điểm mua"; S thêm giá tăng và đóng cửa nửa trên biên độ; L = RS Rating ≥ 80; M = VN-Index trên MA50, MA50 dốc lên, MA50 trên MA200.
- **Buffett**: ROE ≥ 15% mọi năm 3–5 năm; thêm biên gộp ổn định/tăng 5 năm và cao hơn trung vị ngành (ICB VNDirect); P/E ≤ 20 và thấp hơn P/E trung bình 3–5 năm của chính mã (thay quy tắc Graham); FCF/LN ≥ 0,75 hoặc Capex/LN ≤ 50% (3–5 năm); lợi nhuận 7–10 năm giảm không quá 2 năm và tăng trưởng kép dương.
- Dữ liệu mới: BCTC giữ 40 quý (10 năm), bảng `qpx` (giá cuối quý cho P/E lịch sử), bảng `ind` (phân ngành ICB). Chỉ thêm bảng/khóa, không xóa dữ liệu cũ.

# PROJECT CONTEXT: Slay the Spire 1 (No-Mod) Realtime Overlay

## 1. Mục tiêu & Nguyên tắc cốt lõi (Bắt buộc tuân thủ)
- **100% Không Mod (No-Mod):** Tuyệt đối không cài `ModTheSpire`, `BaseMod` hay `CommunicationMod` vào game để giữ nguyên trạng thái game sạch (`isModded = false`), đảm bảo ghi điểm lên **Steam Leaderboard** và mở khóa **Steam Achievements** bình thường.
- **Chạy ngoài bằng Python + Computer Vision (`RapidOCR` + `OpenCV`) + Đọc `.autosave`:** Chỉ đọc hình ảnh từ màn hình và giải mã XOR file lưu cục bộ của Steam.
- **Ngôn ngữ hiển thị UI:** Tiếng Anh hoàn toàn trên Overlay và Control Panel.
- **Hiệu năng & Tài nguyên:** Tuyệt đối không làm nghẽn Windows hay tụt FPS game (hạ mức ưu tiên tiến trình `BELOW_NORMAL_PRIORITY_CLASS`, giới hạn luồng ONNX `intra_op_num_threads=2`, chỉ quét khi cửa sổ game active và đang trong chế độ Combat).

---

## 2. Môi trường & Thư viện đang dùng
- **OS:** Windows 10/11 (64-bit), IDE: VS Code.
- **Python:** Phiên bản **3.12** (bắt buộc dùng 3.12 vì `onnxruntime` chưa hỗ trợ Python 3.15).
- **Thư viện đã cài:** `mss`, `opencv-python`, `pillow`, `rapidocr_onnxruntime`.
- **Cài đặt màn hình trong game:** Chế độ **Windowed** (code tự động xóa thanh tiêu đề và kéo giãn thành Fake Borderless `ScreenWidth x (ScreenHeight - 1)` để tránh lỗi Direct Flip của OpenGL/LWJGL đè mất Overlay).

---

## 3. Cấu trúc dự án hiện tại (5 tệp Python + 1 thư mục dữ liệu)

```text
SlayTheSpire_Overlay/
├── main.py              # Khởi tạo UI Overlay, Control Panel, luồng bắt banner Turn & luồng quét chính
├── win32_utils.py       # Win32 API 64-bit: Always-on-top, xuyên thấu chuột, giữ Alt để kéo, Fake Borderless
├── asset_extractor.py   # Tự giải nén icon Relic & Potion từ desktop-1.0.jar khi game cập nhật
├── vision_base.py       # Lớp cơ sở: Lazy-load OCR, cache khung hình, đọc .autosave, bắt banner Player Turn
├── vision_scanner.py    # Lớp quét trận đấu cuốn chiếu: Energy, Quái vật, Bài trên tay, Relic + Counters
├── PROJECT_CONTEXT.md   # Tài liệu ngữ cảnh dự án này
└── overlay_data/        # Thư mục tự sinh (nên đưa vào .gitignore)
    ├── asset_version.json # Lưu chữ ký kích thước+mtime của desktop-1.0.jar & ngày giờ giải nén cuối
    ├── relic_icons/       # Icon Relic gốc (nạp lẻ theo yêu cầu on-demand, không load hết lúc mở app)
    ├── potion_icons/      # Icon Potion gốc
    └── debug_crops/       # Ảnh cắt kiểm tra tọa độ (khi bật Save Debug Crops hoặc mở comment debug)
```

---

## 4. Chi tiết kỹ thuật các tính năng đã hoàn thiện

### A. Giao diện & Điều khiển (`main.py` & `win32_utils.py`)
- **Overlay chính (`self.root`):** Không viền, bán trong suốt (`alpha=0.88`), luôn nổi trên cùng (`HWND_TOPMOST`).
- **Xuyên thấu chuột (`WS_EX_TRANSPARENT`):** Chuột đi xuyên qua Overlay chạm thẳng vào game, giữ nguyên 100% con trỏ chuột (cursor) đặc trưng của *Slay the Spire*.
- **Giữ phím `Alt` (`0x12`) để di chuyển:** Khi nhấn giữ `Alt`, tạm tắt `WS_EX_TRANSPARENT` để dùng chuột trái kéo thả Overlay; thả `Alt` ra tự động khóa lại.
- **Cửa sổ Control Panel riêng (`self.ctrl_win`):** Cửa sổ Windows bình thường (không Always-on-Top), chứa các nút: `Reset Turn Counter`, `Save Debug Crops`, và `Close Overlay [X]`.
- **Khởi động tức thì & Cập nhật cuốn chiếu (Progressive Streaming):** UI mở ngay trong `<0.2s`, model OCR nạp ngầm ở luồng nền (`lazy_load_models`). Khi quét trận đấu, từng nhóm chỉ số (Energy -> Draw/Discard & Player Stats -> Enemies -> Hand -> Relics/Potions) được đẩy lên UI ngay khi xong và đánh thức tức thì qua `_action_event` mỗi khi người chơi click chuột đánh bài.

### B. Nhận diện `Player Turn` & Số lượt (`vision_base.py` -> `check_turn_banner_fast`)
- Chạy trên luồng phụ siêu nhẹ (~30Hz), **chỉ kích hoạt khi `self.in_combat == True`** (tránh chụp nhầm logo ở Main Menu).
- **Lọc kép 2 tầng không dùng OCR liên tục:**
  1. Kiểm tra dải pixel màu vàng đặc trưng của chữ `Player Turn` (`Blue < 95, Green > 165, Red > 205`, độ rộng ngang `>= 360px` ở tỷ lệ 1080p) để loại bỏ tia lửa tấn công hẹp.
  2. Kiểm tra sự tồn tại của điểm ảnh trắng (`RGB > 175`) ở dải phụ bên dưới (`Y=74..152` trong khung crop `475, 640, 640, 160`) để loại bỏ `Enemy Turn` (vốn không có chữ phụ bên dưới).
- Khi thỏa cả 2 điều kiện mới gọi `banner_ocr` đọc dòng phụ (`1st turn`, `2nd turn`, `8th turn`...).
- *(Khối code lưu ảnh `turn_sub_*.png` và ghi `turn_debug.log` hiện đang được comment out sẵn trong `check_turn_banner_fast` để mở lại nhanh bằng `Ctrl + /` khi cần).*

### C. Các thông số trận đấu đang hiển thị (`vision_scanner.py`)
- **Top Bar:** `HP` (`80/80`), `Gold` (`99g`), `Floor` (`F1`) — dùng vùng quét rộng + Regex để tự động thích ứng dù Save Slot đã mở khóa khung 3 Key (Act 4) hay chưa.
- **Turn / Energy:** Hiển thị dạng `8th turn | 3/3`. Tự động tắt chế độ combat khi không thấy Energy trong 5 khung hình liên tiếp (lúc mở Map, xem Deck, Shop, Event).
- **Player Stats:** Các con số Block / Buff / Debuff dưới chân nhân vật.
- **Draw / Discard:** Số lá bài còn lại ở chồng rút và chồng bỏ.
- **Hand (`X/10`):** Quét vùng `Y=550..965` (bao phủ cả lá bài nhô cao khi rê chuột hover qua), lọc bỏ dòng mô tả bên dưới lá bài đang phóng to, sắp xếp từ trái sang phải và đối chiếu mờ (`difflib`) với danh sách bài trong Deck từ file `.autosave`.
- **Enemies:** Tách riêng từng con quái từ trái sang phải (`Enemy 1`, `Enemy 2`...) ghép cặp tọa độ ngang `cx` giữa thanh máu (`XX/YY`) và sát thương Intent trên đầu.
- **Relics & Potions:** Đọc danh sách từ `.autosave` (chỉ đọc lại khi `mtime` của file save thay đổi), nạp lẻ từng icon PNG khi cần (`_get_template_on_demand`) và chỉ chạy OCR vào góc dưới phải của ô Relic nếu có pixel số cộng dồn màu trắng sáng (`np.max(gray_c) >= 190`).

---

## 5. Các tính năng & Tinh chỉnh có thể làm tiếp (Backlog)
1. **Tinh chỉnh độ chính xác nhận diện `Hand (X/10)` khi cầm 8–10 lá bài xếp khít nhau:** Kiểm tra ảnh `overlay_data/debug_crops/hand_cards.png` khi cầm đầy tay bài để tối ưu ngưỡng `cutoff` hoặc vùng cắt tiêu đề thẻ.
2. **Hiển thị chi tiết Intent của Quái vật (Phân biệt Attack, Defend/Block, Buff, Debuff):** Hiện tại mới đọc số sát thương (`Attack 7`, `Attack 6x2`), các chiêu không gây sát thương đang gộp chung là `Buff/Debuff` — có thể thêm nhận diện biểu tượng (icon) trên đầu quái để phân biệt rõ `Block`, `Buff`, `Debuff`, `Stun/Sleep`.
3. **Tra cứu mô tả nhanh (Tooltip) hoặc gợi ý chỉ số:** Hiển thị tổng sát thương quái chuẩn bị đánh vào người chơi (`Total Incoming Damage` trừ đi `Player Block` hiện có) để tính toán nhanh lượng máu mất trong lượt.
4. **Cải thiện giao diện Overlay (UI Polish):** Tùy chỉnh màu sắc cảnh báo (ví dụ tô đỏ dòng `Total Incoming Damage` nếu sát thương quái lớn hơn Block hiện tại), hoặc thêm thanh trượt chỉnh độ trong suốt trên `Control Panel`.

# ReupStudio

Quy trình re-upload chia **2 tab**, có bước chỉnh ảnh thủ công ở giữa:

1. **Tab 1 – Tải MP3 + thumbnail**: nhập URL kênh → sắp xếp (mới/phổ biến/cũ) →
   **Lấy danh sách** (chế độ phổ biến lấy 1 request để tránh 429) → tích chọn
   video → tải **MP3 + thumbnail vào cùng 1 thư mục** (cùng tên gốc, không thư
   mục con), **đa luồng**.
2. **(Thủ công)** Bạn dùng AI ngoài để chỉnh lại từng ảnh thumbnail, **lưu đè
   đúng tên cũ** vào thư mục cũ.
3. **Tab 2 – Dựng video**: chọn thư mục MP3+ảnh → **kiểm tra ghép cặp** (báo lỗi
   nếu MP3/ảnh chưa map) → chọn thư mục lưu → (tuỳ chọn) chèn nhạc nền vào mốc
   **ngẫu nhiên trong khoảng %** bạn nhập → chọn **hiệu ứng động** → **dựng video**
   (đa luồng).

## Hiệu ứng động (Tab 2)

- **Sóng nhạc** — audio-reactive (ffmpeg `showwaves`), đặt **góc dưới phải** có lề.
- **Tuyết rơi / Lá bay / Sao lấp lánh / Đốm sáng / Mưa rơi / Nốt nhạc bay** — hạt
  phủ toàn màn (overlay clip lặp liền mạch).

Không bật hiệu ứng → ghép cực nhanh (ảnh tĩnh + copy thẳng MP3). Có hiệu ứng →
encode lại (chậm hơn), chạy **song song nhiều video** để bù tốc độ.

## Chạy từ mã nguồn

Yêu cầu: **Python 3.9+**, **ffmpeg**, và **deno** (JS runtime cho yt-dlp).

```bash
# Ubuntu
sudo apt install -y python3 python3-venv python3-pip ffmpeg
curl -fsSL https://deno.land/install.sh | sh        # JS runtime cho yt-dlp
cd reup-studio
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

Bản `.exe` (Windows) build sẵn ở [Releases](../../releases) đã **nhúng ffmpeg +
deno**, chạy trực tiếp không cần cài gì.

## Bị YouTube chặn bot?

Chọn **Cookie trình duyệt** = trình duyệt đã đăng nhập YouTube. Nếu không đọc
được cookie (vd Chrome 127+ trên Windows) tool sẽ tự bỏ qua và chạy tiếp.

## Cấu trúc

```text
reup-studio/
├── main.py            # Khởi động app
├── ui.py              # Giao diện PySide6 (2 tab)
├── downloader.py      # Tab 1: liệt kê + tải MP3/thumbnail (đa luồng)
├── video_builder.py   # Tab 2: ghép cặp + dựng video (đa luồng)
├── effects.py         # Hiệu ứng hạt (overlay clip)
├── make_video.py      # Ghép ảnh+audio + hạt + sóng nhạc
├── audio_mix.py       # Chèn nhạc nền theo % mốc
├── procutil.py        # Ẩn console ffmpeg trên Windows
├── assets/font.ttc
├── requirements.txt
└── .github/workflows/build.yml
```

## Lưu ý

- Chỉ dùng cho nội dung bạn có quyền sử dụng; tôn trọng bản quyền và Điều khoản
  dịch vụ của YouTube.

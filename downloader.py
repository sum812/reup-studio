"""Tab 1: liệt kê kênh (chống 429) + tải MP3 và thumbnail vào CÙNG 1 thư mục.

- ListWorker: lấy danh sách video (popular qua playlist 'popular uploads' để
  tránh quét từng video -> tránh 429).
- DownloadWorker: tải song song nhiều video (đa luồng), mỗi video xuất
  "<NN> - <title>.mp3" + "<NN> - <title>.jpg" CÙNG TÊN GỐC, KHÔNG thư mục con,
  để bước dựng video (Tab 2) ghép cặp theo tên.
"""
import os
import shutil
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from PySide6.QtCore import QThread, Signal

try:
    from yt_dlp import YoutubeDL
except ImportError:
    YoutubeDL = None

YT_VIEWCOUNT_EXTRACTOR_ARGS = {"youtube": {"player_client": ["android"]}}
# yt-dlp 2026 cần EJS solver + JS runtime (deno) để giải mã format YouTube.
YT_REMOTE_COMPONENTS = {"ejs:github"}


def _ensure_js_runtime_on_path():
    cur = os.environ.get("PATH", "")
    cands = [os.path.expanduser("~/.deno/bin"), "/usr/local/bin",
             os.path.expanduser("~/.local/bin")]
    if getattr(sys, "frozen", False):
        cands.insert(0, getattr(sys, "_MEIPASS", os.path.dirname(sys.executable)))
    for p in cands:
        if p and os.path.isdir(p) and p not in cur.split(os.pathsep):
            os.environ["PATH"] = p + os.pathsep + cur
            cur = os.environ["PATH"]


_ensure_js_runtime_on_path()


def has_js_runtime():
    return any(shutil.which(x) for x in ("deno", "node", "bun", "qjs"))


def get_ffmpeg_location():
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    return None


def normalize_channel_url(url):
    url = (url or "").strip().rstrip("/")
    if not url:
        return url
    for tab in ("/videos", "/streams", "/shorts", "/featured",
                "/playlists", "/community"):
        if url.endswith(tab):
            url = url[: -len(tab)]
            break
    return url + "/videos"


def _skip_live_filter(info):
    if info.get("live_status") in ("is_live", "is_upcoming", "post_live"):
        return "Bỏ qua: video đang/sắp phát trực tiếp (livestream)."
    return None


def cookie_opts(browser):
    b = (browser or "").strip().lower()
    return {"cookiesfrombrowser": (b,)} if b else {}


def resolve_cookies(browser, log=print):
    """Đọc được cookie thì dùng; không (vd Chrome Windows mã hoá) thì bỏ qua."""
    b = (browser or "").strip()
    if not b:
        return ""
    try:
        from yt_dlp.cookies import extract_cookies_from_browser

        class _Silent:
            def debug(self, *a, **k):
                pass
            info = warning = error = debug

        extract_cookies_from_browser(b, logger=_Silent())
        return b
    except Exception as ex:  # noqa: BLE001
        tail = (str(ex).strip().splitlines() or [str(ex)])[-1][:120]
        log(f"  ⚠ Không đọc được cookie '{b}' ({tail}). Tiếp tục KHÔNG dùng cookie.")
        return ""


def friendly_error(msg):
    low = (msg or "").lower()
    if "not a bot" in low or "sign in to confirm" in low:
        return ("YouTube chặn bot. Chọn 'Cookie trình duyệt' đã đăng nhập YouTube.")
    if "429" in low or "too many requests" in low:
        return ("Bị giới hạn tần suất (429). Đợi vài phút rồi thử lại.")
    if "requested format is not available" in low:
        return ("Không lấy được luồng audio (thiếu JS runtime 'deno' hoặc bị "
                "YouTube giới hạn). Cài deno và/hoặc bật cookie.")
    return "\n".join((msg or "").strip().splitlines()[-3:])


# --------------------------------------------------------------------------- #
class ListWorker(QThread):
    log = Signal(str)
    listed = Signal(list)
    failed = Signal(str)

    def __init__(self, channel_url, sort_mode, cookies_browser=""):
        super().__init__()
        self.channel_url = channel_url
        self.sort_mode = sort_mode
        self.cookies_browser = cookies_browser
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        if YoutubeDL is None:
            self.failed.emit("Chưa cài đặt yt-dlp (pip install yt-dlp).")
            return
        try:
            self.cookies_browser = resolve_cookies(self.cookies_browser, self.log.emit)
            if self.sort_mode == "popular":
                ordered = self._popular_videos()
            else:
                entries = self._list_videos()
                ordered = (list(reversed(entries))
                           if self.sort_mode == "oldest" else entries)
            if self._cancel:
                self.failed.emit("Đã hủy.")
                return
            if not ordered:
                self.failed.emit("Không tìm thấy video nào trong kênh.")
                return
            self.listed.emit(ordered)
        except Exception as ex:  # noqa: BLE001
            self.failed.emit(friendly_error(str(ex)))

    def _flat_opts(self):
        return {
            "extract_flat": "in_playlist", "skip_download": True,
            "quiet": True, "no_warnings": True, "ignoreerrors": True,
            **cookie_opts(self.cookies_browser),
        }

    def _list_videos(self):
        url = normalize_channel_url(self.channel_url)
        self.log.emit(f"Đang lấy danh sách video từ: {url}")
        with YoutubeDL(self._flat_opts()) as ydl:
            info = ydl.extract_info(url, download=False)
        entries = [e for e in (info.get("entries") or []) if e]
        self.log.emit(f"Tìm thấy {len(entries)} video.")
        return entries

    def _channel_id(self):
        opts = dict(self._flat_opts(), playlistend=1)
        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(normalize_channel_url(self.channel_url),
                                    download=False) or {}
        return info.get("channel_id")

    def _popular_videos(self):
        cid = self._channel_id()
        if self._cancel:
            return []
        if cid and len(cid) > 2:
            pid = "UULP" + cid[2:]
            self.log.emit("Đang lấy danh sách video phổ biến (top theo view)...")
            try:
                with YoutubeDL(self._flat_opts()) as ydl:
                    p = ydl.extract_info(
                        f"https://www.youtube.com/playlist?list={pid}",
                        download=False) or {}
                ents = [e for e in (p.get("entries") or []) if e]
                if ents:
                    self.log.emit(f"Tìm thấy {len(ents)} video phổ biến (sắp theo view).")
                    return ents
            except Exception as ex:  # noqa: BLE001
                self.log.emit(f"  ⚠ Không lấy được playlist phổ biến ({ex}).")
        self.log.emit("Chuyển sang quét lượt xem từng video (chậm hơn)...")
        entries = self._list_videos()
        return self._rank_by_views(entries) if entries else []

    def _rank_by_views(self, entries):
        total = len(entries)
        self.log.emit(f"Đang phân tích lượt xem của {total} video...")
        views = {}
        done = 0
        with ThreadPoolExecutor(max_workers=3) as pool:
            futs = {pool.submit(self._fetch_view_count, e): e for e in entries}
            for fut in as_completed(futs):
                if self._cancel:
                    break
                vid, vc = fut.result()
                views[vid] = vc or 0
                done += 1
                if done % 20 == 0 or done == total:
                    self.log.emit(f"  Đã phân tích {done}/{total} video...")
        for e in entries:
            e["view_count"] = views.get(e.get("id"), 0)
        return sorted(entries, key=lambda e: e.get("view_count", 0), reverse=True)

    def _fetch_view_count(self, entry):
        vid = entry.get("id")
        opts = {
            "skip_download": True, "quiet": True, "no_warnings": True,
            "ignoreerrors": True, "extractor_args": YT_VIEWCOUNT_EXTRACTOR_ARGS,
            **cookie_opts(self.cookies_browser),
        }
        try:
            with YoutubeDL(opts) as ydl:
                info = ydl.extract_info(
                    f"https://www.youtube.com/watch?v={vid}", download=False)
            return vid, (info or {}).get("view_count")
        except Exception:  # noqa: BLE001
            return vid, None


# --------------------------------------------------------------------------- #
class DownloadWorker(QThread):
    """Tải song song MP3 + thumbnail vào CÙNG 1 thư mục (không thư mục con)."""
    log = Signal(str)
    progress = Signal(int, int)
    finished_signal = Signal(bool, str)

    def __init__(self, entries, out_dir, cookies_browser="", workers=3):
        super().__init__()
        self.entries = list(entries)
        self.out_dir = out_dir
        self.cookies_browser = cookies_browser
        self.workers = max(1, int(workers))
        self._cancel = False
        self._slow_warned = False
        self._lock = threading.Lock()
        self._done = 0
        self._ok = 0

    def cancel(self):
        self._cancel = True

    def _abort_hook(self, d):
        """yt-dlp gọi liên tục khi tải; bấm Hủy -> ném lỗi để ngắt ngay.

        Tiện thể cảnh báo khi YouTube bóp tốc độ (để thấy rõ bottleneck).
        """
        if self._cancel:
            try:
                from yt_dlp.utils import DownloadCancelled
                raise DownloadCancelled("Đã hủy.")
            except ImportError:
                raise KeyboardInterrupt("Đã hủy.")
        if d.get("status") == "downloading":
            spd = d.get("speed") or 0
            if 0 < spd < 80 * 1024 and not self._slow_warned:
                self._slow_warned = True
                self.log.emit("  🐢 YouTube đang bóp tốc độ (<80KB/s) — đây là lý "
                              "do tải lâu. Đang tự lấy URL mới để né.")

    def run(self):
        if YoutubeDL is None:
            self.finished_signal.emit(False, "Chưa cài đặt yt-dlp.")
            return
        try:
            if not self.entries:
                self.finished_signal.emit(False, "Chưa chọn video nào để tải.")
                return
            self.cookies_browser = resolve_cookies(self.cookies_browser, self.log.emit)
            if not has_js_runtime():
                self.log.emit("⚠ Chưa thấy JS runtime (deno). Nếu tải lỗi, cài: "
                              "curl -fsSL https://deno.land/install.sh | sh")
            os.makedirs(self.out_dir, exist_ok=True)
            total = len(self.entries)
            self.log.emit(f"==> Tải {total} video (MP3+thumbnail) vào: {self.out_dir}")
            self.log.emit(f"    Đa luồng: {self.workers} video cùng lúc.")
            self.progress.emit(0, total)

            t0 = time.time()
            pool = ThreadPoolExecutor(max_workers=self.workers)
            try:
                futs = [pool.submit(self._download_one, e, i)
                        for i, e in enumerate(self.entries, 1)]
                for _ in as_completed(futs):
                    if self._cancel:
                        break
            finally:
                # Bỏ hàng đợi ngay; tải đang chạy bị progress_hook ngắt giữa chừng.
                pool.shutdown(wait=False, cancel_futures=True)

            elapsed = time.time() - t0
            mm, ss = divmod(int(elapsed), 60)
            if self._cancel:
                self.finished_signal.emit(
                    False, f"Đã hủy. Xong {self._ok}/{total} trong {mm}m{ss:02d}s.")
            else:
                self.finished_signal.emit(
                    True, f"Xong! Tải {self._ok}/{total} video trong {mm}m{ss:02d}s.")
        except Exception as ex:  # noqa: BLE001
            self.finished_signal.emit(False, f"Lỗi: {ex}")
        finally:
            shutil.rmtree(os.path.join(self.out_dir, ".tmp"), ignore_errors=True)

    def _tick(self, ok, total, title):
        with self._lock:
            self._done += 1
            if ok:
                self._ok += 1
            self.progress.emit(self._done, total)

    def _download_one(self, entry, index=1):
        if self._cancel:
            return False
        total = len(self.entries)
        title = entry.get("title") or entry.get("id") or "video"
        vid = entry.get("url") or entry.get("webpage_url") or entry.get("id")
        if vid and not str(vid).startswith("http"):
            vid = f"https://www.youtube.com/watch?v={vid}"

        # Tên file: "NN - <title>" -> .mp3 và .jpg cùng tên gốc, CÙNG thư mục.
        stem = f"{index:02d} - %(title).70B"
        opts = {
            "format": "bestaudio[ext=m4a]/bestaudio/best",
            "outtmpl": os.path.join(self.out_dir, stem + ".%(ext)s"),
            "paths": {"home": self.out_dir,
                      "temp": os.path.join(self.out_dir, ".tmp")},
            "postprocessors": [
                {"key": "FFmpegExtractAudio", "preferredcodec": "mp3",
                 "preferredquality": "192"},
                {"key": "FFmpegThumbnailsConvertor", "format": "jpg"},
            ],
            "writethumbnail": True,
            "quiet": True, "no_warnings": True, "ignoreerrors": False,
            "match_filter": _skip_live_filter,
            "remote_components": YT_REMOTE_COMPONENTS,
            "progress_hooks": [self._abort_hook],
            # --- Chống YouTube bóp tốc độ (n-throttling) khi tải nhiều ---
            # Tốc độ tụt dưới 100KB/s -> bỏ URL bị bóp, lấy URL mới rồi tải tiếp.
            "throttledratelimit": 100 * 1024,
            "retries": 10, "fragment_retries": 10, "extractor_retries": 3,
            "file_access_retries": 5,
            **cookie_opts(self.cookies_browser),
        }
        ff = get_ffmpeg_location()
        if ff:
            opts["ffmpeg_location"] = ff

        self.log.emit(f"  ⬇ [{index:02d}] Đang tải: {title}")
        t = time.time()
        try:
            with YoutubeDL(opts) as ydl:
                info = ydl.extract_info(vid, download=True)
            if not info:
                self.log.emit(f"  ⚠ [{index:02d}] Bỏ qua/không tải được: {title}")
                self._tick(False, total, title)
                return False
            self.log.emit(f"  ✓ [{index:02d}] {title}  ({time.time()-t:.1f}s)")
            self._tick(True, total, title)
            return True
        except Exception as ex:  # noqa: BLE001
            if not self._cancel:
                self.log.emit(f"  ❌ [{index:02d}] {title}: {friendly_error(str(ex))}")
            self._tick(False, total, title)
            return False

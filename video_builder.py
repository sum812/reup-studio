"""Tab 2: dựng lại video từ thư mục chứa MP3 + ảnh (đã chỉnh tay).

- Ghép cặp MP3 <-> ảnh theo TÊN GỐC; báo lỗi nếu có file chưa map.
- Tuỳ chọn chèn nhạc nền vào 1 mốc ngẫu nhiên trong khoảng [from%, to%].
- Tuỳ chọn hiệu ứng động (hạt + sóng nhạc).
- Dựng song song nhiều video (đa luồng) để tận dụng CPU.
"""
import os
import random
import re
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from PySide6.QtCore import QThread, Signal

import procutil

AUDIO_EXTS = (".mp3", ".m4a", ".wav", ".flac", ".aac", ".ogg", ".opus")
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp")


def get_ffmpeg_location():
    import sys
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    return None


def pair_files(folder):
    """Ghép cặp theo tên gốc. Trả (pairs, problems).

    pairs: list (stem, audio_path, image_path).
    problems: list mô tả file chưa ghép cặp (mp3 thiếu ảnh / ảnh thiếu mp3).
    """
    audios, images = {}, {}
    for name in os.listdir(folder):
        full = os.path.join(folder, name)
        if not os.path.isfile(full):
            continue
        stem, ext = os.path.splitext(name)
        ext = ext.lower()
        if ext in AUDIO_EXTS:
            audios[stem] = full
        elif ext in IMAGE_EXTS:
            images[stem] = full

    pairs, problems = [], []
    for stem in sorted(audios):
        if stem in images:
            pairs.append((stem, audios[stem], images[stem]))
        else:
            problems.append(f"MP3 thiếu ảnh: {os.path.basename(audios[stem])}")
    for stem in sorted(images):
        if stem not in audios:
            problems.append(f"Ảnh thiếu MP3: {os.path.basename(images[stem])}")
    return pairs, problems


def _ff_duration(path, ffmpeg_dir, reg=None):
    """Lấy độ dài audio (giây) bằng ffmpeg (khỏi cần ffprobe)."""
    ff = os.path.join(ffmpeg_dir, "ffmpeg") if ffmpeg_dir else "ffmpeg"
    cmd = [ff, "-i", path]
    if reg is not None:
        res = reg.run(cmd, capture_output=True, text=True, **procutil.spawn_kwargs())
    else:
        res = subprocess.run(cmd, capture_output=True, text=True,
                             **procutil.spawn_kwargs())
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.?\d*)", res.stderr or "")
    if not m:
        return 0.0
    hh, mm, ss = m.groups()
    return int(hh) * 3600 + int(mm) * 60 + float(ss)


class VideoBuildWorker(QThread):
    log = Signal(str)
    progress = Signal(int, int)
    finished_signal = Signal(bool, str)

    def __init__(self, in_dir, out_dir, effects=None, music_dir="", n_songs=0,
                 pct_from=50, pct_to=60, workers=2, encoder="nvenc"):
        super().__init__()
        self.in_dir = in_dir
        self.out_dir = out_dir
        self.effects = effects or []
        self.music_dir = music_dir
        self.n_songs = int(n_songs)
        self.pct_from = float(pct_from)
        self.pct_to = float(pct_to)
        self.workers = max(1, int(workers))
        self.encoder = encoder
        self.reg = procutil.ProcReg()
        self._cancel = False
        self._lock = threading.Lock()
        self._done = 0
        self._ok = 0
        self._overlay = None

    def cancel(self):
        self._cancel = True
        self.reg.cancel()  # kill ffmpeg đang chạy -> hủy gần như tức thì

    def run(self):
        try:
            if not (self.in_dir and os.path.isdir(self.in_dir)):
                self.finished_signal.emit(False, "Thư mục nguồn không hợp lệ.")
                return
            pairs, problems = pair_files(self.in_dir)
            if problems:
                self.log.emit("❌ Có file chưa ghép cặp (MP3 ↔ ảnh):")
                for p in problems[:30]:
                    self.log.emit("   • " + p)
                if len(problems) > 30:
                    self.log.emit(f"   ... và {len(problems)-30} mục nữa.")
                self.finished_signal.emit(
                    False, f"Dừng: {len(problems)} file chưa map. Hãy bổ sung "
                           "ảnh/MP3 cho khớp tên rồi chạy lại.")
                return
            if not pairs:
                self.finished_signal.emit(False, "Không tìm thấy cặp MP3+ảnh nào.")
                return

            os.makedirs(self.out_dir, exist_ok=True)
            total = len(pairs)
            fx = self.effects or ["(không)"]
            enc = "NVENC/GPU" if self.encoder == "nvenc" else "libx264/CPU"
            self.log.emit(f"==> Dựng {total} video vào: {self.out_dir}")
            self.log.emit(f"    Hiệu ứng: {', '.join(fx)} | Đa luồng: {self.workers}"
                          f" | Mã hoá: {enc}")
            if self.music_dir and self.n_songs > 0:
                self.log.emit(f"    Chèn {self.n_songs} bài vào "
                              f"{self.pct_from:.0f}-{self.pct_to:.0f}% video.")
            self.progress.emit(0, total)

            # Overlay hạt giống hệt nhau cho mọi video (seed cố định) -> dựng
            # MỘT lần rồi dùng chung, khỏi tạo lại 75 lần (rất tốn).
            self._prepare_overlay()
            if self._cancel:
                self.finished_signal.emit(False, "Đã hủy.")
                return

            t0 = time.time()
            pool = ThreadPoolExecutor(max_workers=self.workers)
            try:
                futs = [pool.submit(self._build_one, p, total) for p in pairs]
                for _ in as_completed(futs):
                    if self._cancel:
                        break
            finally:
                # wait=False + cancel_futures: bỏ hàng đợi, không chờ job đang chạy
                # (ffmpeg của chúng đã bị kill trong cancel()).
                pool.shutdown(wait=False, cancel_futures=True)

            elapsed = time.time() - t0
            mm, ss = divmod(int(elapsed), 60)
            if self._cancel:
                self.finished_signal.emit(
                    False, f"Đã hủy. Xong {self._ok}/{total} trong {mm}m{ss:02d}s.")
            else:
                self.finished_signal.emit(
                    True, f"Xong! Dựng {self._ok}/{total} video trong {mm}m{ss:02d}s.")
        except Exception as ex:  # noqa: BLE001
            self.finished_signal.emit(False, f"Lỗi: {ex}")
        finally:
            shutil.rmtree(os.path.join(self.out_dir, ".tmp"), ignore_errors=True)

    def _prepare_overlay(self):
        """Dựng clip overlay hạt MỘT lần (dùng chung cho tất cả video)."""
        import effects as fx
        particle = [e for e in self.effects if e in fx.PARTICLE]
        if not particle:
            return
        ff = get_ffmpeg_location()
        path = os.path.join(self.out_dir, ".tmp", "_overlay.mov")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        try:
            self._overlay = fx.make_overlay_clip(
                particle, path, ffmpeg_dir=ff, size=(1280, 720),
                fps=15, dur=4, log=self.log.emit)
        except Exception as ex:  # noqa: BLE001
            self.log.emit(f"  ⚠ Lỗi tạo overlay dùng chung ({ex}).")
            self._overlay = None

    def _tick(self, ok, total):
        with self._lock:
            self._done += 1
            if ok:
                self._ok += 1
            self.progress.emit(self._done, total)

    def _build_one(self, pair, total):
        if self._cancel:
            return
        stem, audio, image = pair
        ff = get_ffmpeg_location()
        emit = self.log.emit
        t = time.time()
        video_audio = audio

        # --- Chèn nhạc nền (nếu có) ---
        if self.music_dir and self.n_songs > 0:
            try:
                import audio_mix
                dur = _ff_duration(audio, ff, self.reg)
                if dur > 0:
                    pct = random.uniform(min(self.pct_from, self.pct_to),
                                         max(self.pct_from, self.pct_to))
                    combined = os.path.join(self.out_dir, ".tmp", stem + "_mix.mp3")
                    os.makedirs(os.path.dirname(combined), exist_ok=True)
                    video_audio = audio_mix.insert_songs(
                        audio, dur, self.music_dir, self.n_songs, combined,
                        percents=[pct], ffmpeg_dir=ff, log=emit, reg=self.reg)
                else:
                    emit(f"  ⚠ [{stem}] Không đọc được độ dài audio — bỏ chèn nhạc.")
            except ImportError:
                emit("  ⚠ Thiếu module audio_mix.")

        # --- Ghép video ---
        try:
            import make_video as mv
            out = os.path.join(self.out_dir, stem + ".mp4")
            r = mv.make_video(image, video_audio, out, ffmpeg_dir=ff,
                              effects=self.effects, log=emit,
                              overlay_path=self._overlay, encoder=self.encoder,
                              reg=self.reg)
            ok = bool(r)
        except Exception as ex:  # noqa: BLE001
            emit(f"  ❌ [{stem}] Lỗi dựng video: {ex}")
            ok = False
        emit(f"  ⏱ [{stem}] {time.time()-t:.1f}s")
        self._tick(ok, total)

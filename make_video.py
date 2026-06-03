"""Ghép 1 ảnh tĩnh + MP3 thành video MP4, kèm hiệu ứng động (hạt + sóng nhạc).

- Hạt rơi (tuyết/lá/sao/đốm/mưa/nốt nhạc): overlay clip trong suốt phủ toàn màn.
- Sóng nhạc: ffmpeg showwaves dựng TỪ AUDIO -> đặt GÓC DƯỚI PHẢI (có lề).
- Không hiệu ứng: ghép cực nhanh (ảnh tĩnh + COPY thẳng MP3).
"""
import os
import subprocess

import procutil

WAVE = "wave"  # tên hiệu ứng sóng nhạc (xử lý bằng ffmpeg, không phải overlay hạt)
WAVE_W, WAVE_H, WAVE_MARGIN = 660, 200, 46


def _ffmpeg(ffmpeg_dir, name="ffmpeg"):
    return os.path.join(ffmpeg_dir, name) if ffmpeg_dir else name


def _looks_like_clean_stop(returncode, stderr, out_path):
    if returncode == 0:
        return True
    if not (out_path and os.path.exists(out_path)):
        return False
    try:
        if os.path.getsize(out_path) <= 0:
            return False
    except OSError:
        return False
    return "exiting normally, received signal 15" in (stderr or "").lower()


def make_video(image_path, audio_path, out_path, ffmpeg_dir=None,
               size="1280x720", effects=None, log=print):
    """Tạo MP4 từ ảnh + audio (+ hiệu ứng). Trả out_path/None."""
    if not (image_path and os.path.exists(image_path)):
        log("  ⚠ Không có ảnh để ghép video.")
        return None
    if not (audio_path and os.path.exists(audio_path)):
        log("  ⚠ Không có audio để ghép video.")
        return None

    effects = list(effects or [])
    wave = WAVE in effects
    import effects as _fx
    particle_names = [e for e in effects if e in _fx.PARTICLE]

    w, h = size.split("x")
    scalepad = (f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
                f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1")
    ff = _ffmpeg(ffmpeg_dir)

    # --- Không hiệu ứng: đường nhanh (ảnh tĩnh + copy MP3) ---
    if not wave and not particle_names:
        cmd = [ff, "-y", "-nostdin",
               "-loop", "1", "-framerate", "2", "-i", image_path,
               "-i", audio_path,
               "-c:v", "libx264", "-preset", "ultrafast", "-tune", "stillimage",
               "-crf", "26", "-pix_fmt", "yuv420p",
               "-vf", scalepad + ",format=yuv420p", "-g", "240",
               "-c:a", "copy", "-shortest", "-movflags", "+faststart", out_path]
        log("  Đang ghép ảnh + audio (không hiệu ứng)...")
        return _run(cmd, out_path, None, log)

    # --- Có hiệu ứng: dựng filter_complex, encode lại ---
    overlay = None
    if particle_names:
        try:
            overlay = _fx.make_overlay_clip(
                particle_names, out_path + ".fxov.mov", ffmpeg_dir=ffmpeg_dir,
                size=(int(w), int(h)), fps=15, dur=4, log=log)
        except Exception as ex:  # noqa: BLE001
            log(f"  ⚠ Lỗi tạo overlay hạt ({ex}).")

    inputs = ["-loop", "1", "-framerate", "15", "-i", image_path]
    idx = 1
    ov_idx = None
    if overlay:
        inputs += ["-stream_loop", "-1", "-i", overlay]
        ov_idx = idx
        idx += 1
    inputs += ["-i", audio_path]
    a_idx = idx

    fc = [f"[0:v]{scalepad}[v0]"]
    cur = "v0"
    if ov_idx is not None:
        fc.append(f"[{cur}][{ov_idx}:v]overlay=shortest=0[v1]")
        cur = "v1"
    if wave:
        # Thanh bar EQ to kiểu Avee player: render ÍT bar (54) rồi phóng to kiểu
        # khối (neighbor) -> thanh dày, dễ thấy; trắng, bán trong suốt.
        fc.append(
            f"[{a_idx}:a]showfreqs=s=54x{WAVE_H}:mode=bar:ascale=cbrt:"
            f"fscale=log:win_size=1024:colors=white,"
            f"scale={WAVE_W}:{WAVE_H}:flags=neighbor,"
            f"format=rgba,colorchannelmixer=aa=0.92[wv]")
        fc.append(
            f"[{cur}][wv]overlay=W-w-{WAVE_MARGIN}:H-h-{WAVE_MARGIN}:"
            f"shortest=0[v2]")
        cur = "v2"
    fc.append(f"[{cur}]format=yuv420p[vout]")

    cmd = [ff, "-y", "-nostdin", *inputs,
           "-filter_complex", ";".join(fc),
           "-map", "[vout]", "-map", f"{a_idx}:a",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "25",
           "-pix_fmt", "yuv420p", "-r", "15", "-g", "150",
           "-c:a", "copy", "-shortest", "-movflags", "+faststart", out_path]
    log("  Đang ghép video kèm hiệu ứng (encode lại)...")
    return _run(cmd, out_path, overlay, log)


def _run(cmd, out_path, overlay, log):
    res = subprocess.run(cmd, check=False, capture_output=True, text=True,
                         **procutil.spawn_kwargs())
    if overlay and os.path.exists(overlay):
        try:
            os.remove(overlay)
        except OSError:
            pass
    err = (res.stderr or "").strip()
    if _looks_like_clean_stop(res.returncode, err, out_path):
        log(f"  🎬 Đã xuất video: {os.path.basename(out_path)}")
        return out_path
    err = "\n".join(err.splitlines()[-8:]) if err else f"exit {res.returncode}"
    log(f"  ⚠ Lỗi ffmpeg: {err}")
    return None

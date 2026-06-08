"""Chèn nhạc của người dùng vào audio chính tại (các) MỐC % do user chọn.

Khác sound-tool (cố định 70-80%): ở amigos người dùng nhập % độ dài video
(0-100). Hỗ trợ một hoặc nhiều mốc, cách nhau dấu phẩy (vd "75" hoặc "30,75").
Kết quả: audio gốc bị "chèn" thêm các bài nhạc tại đúng các mốc đó.
"""
import os
import random
import subprocess

import procutil

AUDIO_EXTS = (".mp3", ".m4a", ".wav", ".flac", ".aac", ".ogg", ".opus", ".wma")


def list_songs(folder):
    if not folder or not os.path.isdir(folder):
        return []
    return [os.path.join(folder, n) for n in sorted(os.listdir(folder))
            if n.lower().endswith(AUDIO_EXTS)]


def parse_percents(text):
    """'30, 75' -> [30.0, 75.0]; chỉ giữ giá trị hợp lệ trong (0,100)."""
    out = []
    for part in str(text or "").replace(";", ",").split(","):
        part = part.strip().rstrip("%").strip()
        if not part:
            continue
        try:
            v = float(part)
        except ValueError:
            continue
        if 0 < v < 100:
            out.append(v)
    return sorted(set(out))


def _ffmpeg(ffmpeg_dir, name="ffmpeg"):
    return os.path.join(ffmpeg_dir, name) if ffmpeg_dir else name


def insert_songs(main_audio, main_duration, music_dir, n_songs, out_path,
                 percents=None, ffmpeg_dir=None, log=print, reg=None):
    """Chèn `n_songs` bài ngẫu nhiên vào audio chính tại các mốc `percents`.

    - Nếu nhiều mốc: các bài được rải đều (round-robin) vào từng mốc.
    - Trả về out_path nếu có chèn; trả về main_audio nếu không chèn / lỗi.
    """
    songs = list_songs(music_dir)
    if not songs or n_songs <= 0:
        return main_audio
    if not main_duration or main_duration <= 0:
        log("  ⚠ Không rõ độ dài audio — bỏ qua chèn nhạc.")
        return main_audio

    # percents có thể là list số (vd [55.3]) hoặc chuỗi (vd "30,75").
    if isinstance(percents, (list, tuple)):
        pcts = sorted({float(p) for p in percents if 0 < float(p) < 100})
    else:
        pcts = parse_percents(percents)
    if not pcts:
        pcts = [75.0]
    cuts = sorted({round(p / 100.0 * main_duration, 2) for p in pcts})

    pick = random.sample(songs, min(n_songs, len(songs)))
    # Rải bài vào từng mốc theo round-robin (mốc đầu nhận phần dư).
    buckets = [[] for _ in cuts]
    for i, song in enumerate(pick):
        buckets[i % len(cuts)].append(song)

    where = ", ".join(f"~{c/main_duration*100:.0f}% ({c:.0f}s)" for c in cuts)
    names = ", ".join(os.path.basename(p) for p in pick)
    log(f"  🎵 Chèn {len(pick)} bài NỐI ĐUÔI NHAU từ mốc {where}: {names}")

    fmt = "aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo"
    inputs = ["-i", main_audio]
    for p in pick:
        inputs += ["-i", p]
    # index của từng bài trong danh sách input ffmpeg (sau main_audio = 0).
    song_idx = {id(p): i + 1 for i, p in enumerate(pick)}

    fc = []
    # Cắt audio chính thành các đoạn [0:c0], [c0:c1], ..., [ck:end].
    bounds = [0.0] + cuts + [main_duration]
    nseg = len(bounds) - 1
    fc.append("[0:a]asplit=%d%s" % (nseg, "".join(f"[m{i}]" for i in range(nseg))))
    seg_labels = []
    for i in range(nseg):
        a, b = bounds[i], bounds[i + 1]
        lbl = f"seg{i}"
        if i == nseg - 1:
            fc.append(f"[m{i}]atrim=start={a},asetpts=PTS-STARTPTS,{fmt}[{lbl}]")
        else:
            fc.append(f"[m{i}]atrim={a}:{b},asetpts=PTS-STARTPTS,{fmt}[{lbl}]")
        seg_labels.append(lbl)

    # Chuẩn hoá từng bài nhạc.
    snorm = {}
    for p in pick:
        idx = song_idx[id(p)]
        lbl = f"s{idx}"
        fc.append(f"[{idx}:a]{fmt}[{lbl}]")
        snorm[id(p)] = lbl

    # Ghép: seg0 + (nhạc mốc 0) + seg1 + (nhạc mốc 1) + ... + seg_cuối.
    order = [seg_labels[0]]
    for i in range(len(cuts)):
        for song in buckets[i]:
            order.append(snorm[id(song)])
        order.append(seg_labels[i + 1])
    fc.append("".join(f"[{x}]" for x in order)
              + f"concat=n={len(order)}:v=0:a=1[out]")

    cmd = [_ffmpeg(ffmpeg_dir), "-y", *inputs,
           "-filter_complex", ";".join(fc), "-map", "[out]",
           "-c:a", "libmp3lame", "-b:a", "192k", out_path]
    try:
        if reg is not None:
            reg.run(cmd, check=True, capture_output=True, **procutil.spawn_kwargs())
        else:
            subprocess.run(cmd, check=True, capture_output=True,
                           **procutil.spawn_kwargs())
        return out_path
    except subprocess.CalledProcessError as ex:
        if reg is not None and reg.cancelled:
            return main_audio
        err = (ex.stderr or b"").decode("utf-8", "ignore")[-400:]
        log(f"  ⚠ Lỗi chèn nhạc (giữ audio gốc): {err}")
        return main_audio

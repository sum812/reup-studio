"""Hiệu ứng ĐỘNG dạng hạt: tạo clip overlay trong suốt (.mov qtrle) lặp liền mạch.

Các hiệu ứng hạt (phủ toàn màn): tuyết, lá bay, sao lấp lánh, đốm sáng, mưa,
nốt nhạc. Riêng "sóng nhạc" (audio-reactive) do make_video xử lý bằng ffmpeg
showwaves nên KHÔNG nằm ở đây.
"""
import math
import os
import random
import subprocess

import procutil
from PIL import Image, ImageDraw, ImageFilter, ImageFont

# Hiệu ứng hạt (tạo bằng overlay clip). "wave" tách riêng (xử lý ở make_video).
PARTICLE = ("snow", "leaves", "sparkle", "bokeh", "rain", "notes")
EFFECT_LABELS = {
    "wave": "Sóng nhạc (theo audio)",
    "snow": "Tuyết rơi",
    "leaves": "Lá bay",
    "sparkle": "Sao lấp lánh",
    "bokeh": "Đốm sáng",
    "rain": "Mưa rơi",
    "notes": "Nốt nhạc bay",
}


def _font(size):
    here = os.path.dirname(os.path.abspath(__file__))
    for p in (os.path.join(here, "assets", "font.ttc"),
              "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"):
        try:
            if os.path.exists(p):
                return ImageFont.truetype(p, size, index=0)
        except Exception:  # noqa: BLE001
            pass
    return ImageFont.load_default()


def _star_sprite(size, color):
    s = size * 2
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    c = s / 2
    d.polygon([(c, 0), (c * 1.16, c), (c, s), (c * 0.84, c)], fill=color)
    d.polygon([(0, c), (c, c * 0.84), (s, c), (c, c * 1.16)], fill=color)
    d.line([(c, c * 0.4), (c, c * 1.6)], fill=color, width=max(1, size // 12))
    d.line([(c * 0.4, c), (c * 1.6, c)], fill=color, width=max(1, size // 12))
    return img.resize((size, size), Image.LANCZOS)


def _leaf_sprite(size, color):
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(img).ellipse(
        [size * 0.2, size * 0.04, size * 0.8, size * 0.96], fill=color)
    return img


def _note_sprite(size, color, ch):
    img = Image.new("RGBA", (size * 2, size * 2), (0, 0, 0, 0))
    f = _font(int(size * 1.6))
    ImageDraw.Draw(img).text((size * 0.2, 0), ch, font=f, fill=color)
    return img.crop(img.getbbox() or (0, 0, size, size))


def _make_specs(names, W, H, rnd):
    specs = []
    for name in names:
        if name == "bokeh":
            for _ in range(44):
                specs.append(dict(kind="bokeh", x=rnd.randint(0, W),
                                  y=rnd.randint(0, H), r=rnd.randint(22, 64),
                                  cyc=rnd.randint(1, 3), ph=rnd.random()))
        elif name == "sparkle":
            for _ in range(90):
                specs.append(dict(kind="sparkle", x=rnd.randint(0, W),
                                  y=rnd.randint(0, H), sz=rnd.randint(16, 40),
                                  cyc=rnd.randint(1, 3), ph=rnd.random(),
                                  spin=rnd.choice([-1, 1])))
        elif name == "rain":
            for _ in range(220):
                specs.append(dict(kind="rain", x=rnd.randint(0, W),
                                  y0=rnd.uniform(0, H), ln=rnd.randint(18, 38),
                                  passes=rnd.randint(3, 5), slope=rnd.randint(2, 6)))
        elif name == "notes":
            for _ in range(60):
                specs.append(dict(kind="notes", x=rnd.randint(0, W),
                                  y0=rnd.uniform(0, H), sz=rnd.randint(28, 52),
                                  ch=rnd.choice(["♪", "♫", "♩"]),
                                  col=(255, 255, 255, 225),
                                  passes=rnd.randint(1, 2), drift=rnd.randint(20, 60),
                                  dcyc=rnd.randint(1, 2), ph=rnd.random()))
        else:  # snow / leaves
            cnt = 170 if name == "snow" else 95
            for _ in range(cnt):
                if name == "snow":
                    sz = rnd.randint(4, 12)
                    col = (255, 255, 255, rnd.randint(170, 250))
                else:
                    sz = rnd.randint(20, 38)
                    col = (rnd.randint(205, 245), rnd.randint(110, 165),
                           rnd.randint(30, 70), 230)
                specs.append(dict(kind=name, x=rnd.randint(0, W),
                                  y0=rnd.uniform(0, H), sz=sz, col=col,
                                  passes=rnd.randint(1, 3), drift=rnd.randint(15, 55),
                                  dcyc=rnd.randint(1, 2), ph=rnd.random(),
                                  rot=rnd.choice([-2, -1, 1, 2])))
    return specs


def make_overlay_clip(names, out_path, ffmpeg_dir=None, size=(1280, 720),
                      fps=15, dur=4, log=print):
    """Tạo clip overlay hạt rơi trong suốt (.mov qtrle) lặp liền mạch."""
    names = [n for n in (names or []) if n in PARTICLE]
    if not names:
        return None
    import tempfile
    W, H = size
    span = H + 80
    rnd = random.Random(99)
    specs = _make_specs(names, W, H, rnd)
    nframes = max(2, int(fps * dur))
    tmpdir = tempfile.mkdtemp(prefix="fxframes_")
    for f in range(nframes):
        t = f / nframes
        frame = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        bok = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        bd = ImageDraw.Draw(bok)
        rd = ImageDraw.Draw(frame)
        for s in specs:
            k = s["kind"]
            if k == "bokeh":
                a = int(70 * (0.5 + 0.5 * math.sin(2 * math.pi * (t * s["cyc"] + s["ph"]))))
                r = s["r"]
                bd.ellipse([s["x"] - r, s["y"] - r, s["x"] + r, s["y"] + r],
                           fill=(255, 255, 235, max(0, a)))
            elif k == "sparkle":
                tw = 0.5 + 0.5 * math.sin(2 * math.pi * (t * s["cyc"] + s["ph"]))
                a = int(60 + 195 * tw)
                sz = max(4, int(s["sz"] * (0.45 + 0.55 * tw)))
                sp = _star_sprite(sz, (255, 248, 210, a))
                sp = sp.rotate(360 * s["spin"] * t, expand=False)
                frame.alpha_composite(sp, (s["x"] - sz // 2, s["y"] - sz // 2))
            elif k == "rain":
                y = (s["y0"] + s["passes"] * span * t) % span - 40
                rd.line([(s["x"], y), (s["x"] - s["slope"], y + s["ln"])],
                        fill=(200, 220, 255, 150), width=2)
            elif k == "notes":
                y = (s["y0"] - s["passes"] * span * t) % span - 40
                x = s["x"] + s["drift"] * math.sin(2 * math.pi * (t * s["dcyc"] + s["ph"]))
                frame.alpha_composite(_note_sprite(s["sz"], s["col"], s["ch"]),
                                      (int(x), int(y)))
            else:  # snow / leaves
                y = (s["y0"] + s["passes"] * span * t) % span - 40
                x = s["x"] + s["drift"] * math.sin(2 * math.pi * (t * s["dcyc"] + s["ph"]))
                if k == "snow":
                    r = s["sz"]
                    rd.ellipse([x - r, y - r, x + r, y + r], fill=s["col"])
                else:
                    sp = _leaf_sprite(s["sz"], s["col"]).rotate(360 * s["rot"] * t)
                    frame.alpha_composite(sp, (int(x), int(y)))
        if any(s["kind"] == "bokeh" for s in specs):
            frame = Image.alpha_composite(frame, bok.filter(ImageFilter.GaussianBlur(6)))
        frame.save(os.path.join(tmpdir, f"f{f:04d}.png"))

    ff = os.path.join(ffmpeg_dir, "ffmpeg") if ffmpeg_dir else "ffmpeg"
    cmd = [ff, "-y", "-framerate", str(fps),
           "-i", os.path.join(tmpdir, "f%04d.png"),
           "-c:v", "qtrle", "-pix_fmt", "argb", out_path]
    try:
        subprocess.run(cmd, check=True, capture_output=True,
                       **procutil.spawn_kwargs())
        log(f"  ✨ Overlay hạt: {', '.join(EFFECT_LABELS[n] for n in names)}")
        return out_path
    except subprocess.CalledProcessError as ex:
        err = (ex.stderr or b"").decode("utf-8", "ignore")[-300:]
        log(f"  ⚠ Lỗi tạo overlay: {err}")
        return None
    finally:
        import shutil
        shutil.rmtree(tmpdir, ignore_errors=True)

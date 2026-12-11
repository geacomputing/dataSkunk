"""Animated skunk with transparent PNG, GIF and favicon."""

import numpy as np
import matplotlib.pyplot as plt

from pathlib import Path
from matplotlib.patches import Polygon
from matplotlib.backends.backend_agg import FigureCanvasAgg
from scipy.ndimage import map_coordinates
from PIL import Image, ImageDraw

# CONFIGURATION

ENABLE_PUFF = True
FPS = 30
N = 90
SIZE = 600
OUTPUT = "skunk_complete.gif"

OUTPUT_DIR = Path(__file__).parent

# COLORS

D = "#20262e"
B = "#1b2128"
M = "#292f38"
W = "#f0f0f2"
T = "#009e91"
L = "#fdfdfd"

# FIGURE

fig, ax = plt.subplots(figsize=(4, 4), dpi=SIZE / 4)

fig.subplots_adjust(0, 0, 1, 1)
fig.patch.set_alpha(0)
ax.patch.set_alpha(0)

ax.set(
    xlim=(-130, 1285),
    ylim=(1240, -175),
    aspect="equal"
)

ax.axis("off")


def poly(c, *p, outline=False):
    ax.add_patch(
        Polygon(
            p,
            closed=True,
            facecolor=c,
            edgecolor=L if outline else c,
            linewidth=0.5 if outline else 0.15,
            zorder=1
        )
    )

def line(*p, c=L, w=.5):
    x, y = zip(*p)

    ax.plot(
        x, y,
        color=c,
        lw=w,
        solid_capstyle="round",
        solid_joinstyle="round"
    )


# TAIL

poly(D, (32,442), (162,204), (306,103), (555,84),
     (695,180), (778,326), (700,548), (465,725),
     (314,887), (255,811), (241,731), (320,590),
     (215,462))

poly(B, (306,103), (555,84), (600,185))
poly(W, (306,103), (600,185), (535,395), (478,280))
poly(W, (600,185), (704,387), (535,395))
poly(W, (187,280), (478,280), (288,374), (32,442))
poly(B, (32,442), (288,374), (215,462))
poly(B, (288,374), (478,280), (454,589))
poly(B, (478,280), (535,395), (454,589))
poly(W, (535,395), (704,387), (454,589))

poly(W, (704,387), (503,680), (370,747),
     (314,887), (299,713), (454,589))

poly(B, (241,731), (299,713), (314,887), (255,811))

for p in [
    [(32,442), (187,280), (306,103), (478,280),
     (187,280), (288,374), (215,462)],

    [(288,374), (454,589), (478,280)],

    [(555,87), (600,185), (535,395),
     (704,387), (778,326)],

    [(704,387), (454,589), (299,713), (320,590)],

    [(241,731), (307,813)],

    [(299,713), (314,887), (465,725)],

    [(454,589), (370,747)]
]:
    line(*p)


# FAR LEGS

poly(B, (435,1039), (600,1015), (512,1083),
     (527,1119), (568,1135), (579,1168),
     (465,1168), (449,1136))

poly(M, (449,1136), (512,1083), (527,1119),
     (568,1135), (579,1168), (465,1168))

poly(B, (780,975), (882,921), (843,1118),
     (890,1134), (907,1168), (813,1168),
     (754,1060))

poly("#007f78", (780,975), (882,921), (843,1118))


# MAIN BODY

poly(D, (314,887), (370,827), (465,725),
     (540,704), (617,699), (766,730),
     (879,619), (1020,595), (1090,614),
     (1119,650), (1138,731), (1160,761),
     (1201,791), (1190,815), (1133,829),
     (960,835), (882,921), (745,1071),
     (752,1129), (777,1143), (788,1168),
     (700,1168), (660,1044), (544,992),
     (313,1104), (322,1128), (350,1150),
     (359,1168), (232,1168), (237,1131),
     (294,1013))

poly(B, (314,887), (465,725), (540,704),
     (649,736), (475,772), (370,827))

poly(W, (314,887), (475,772), (649,736),
     (748,764), (766,730), (959,620),
     (1076,649), (1046,612), (1090,614),
     (1072,635), (1160,781), (1134,826),
     (1080,716), (1003,698), (982,665),
     (928,653), (897,713), (943,758),
     (851,798), (784,813), (529,842),
     (416,881), (294,1013))

poly(T, (766,730), (879,619), (959,620))

poly(B, (897,713), (928,653), (982,665),
     (1003,698), (945,699), (943,758))

poly(M, (943,758), (1003,698), (1080,716),
     (1160,781), (1134,826), (1090,823))

poly(B, (943,758), (1090,823), (1134,826),
     (960,835), (791,886), (851,798))

poly(W, (1067,757), (1085,742), (1101,770))

poly("#00a99a", (1160,781), (1201,791), (1171,798))

poly("#00776f", (1171,798), (1201,791),
     (1190,815), (1178,819))

poly(B, (294,1013), (416,881), (529,842),
     (313,1104), (258,1168), (232,1168))

poly(D, (529,842), (544,992), (313,1104))
poly(B, (529,842), (694,938), (544,992))
poly(T, (544,992), (694,938), (660,1044))

poly(M, (694,938), (791,886), (960,835),
     (882,921), (745,1071))

poly(B, (694,938), (745,1071), (752,1129),
     (777,1143), (788,1168), (700,1168),
     (660,1044))

for p in [
    [(314,887), (475,772), (649,831)],
    [(540,704), (649,736)],
    [(475,772), (416,881)],

    [(258,1168), (313,1104), (529,842),
     (694,938), (791,886), (960,835)],

    [(313,1104), (544,992)],
    [(694,938), (660,1044)],
    [(694,938), (745,1071), (882,921)],
    [(745,1071), (752,1129)],
    [(791,886), (897,713)],
    [(943,758), (945,699), (1003,698)],
    [(1134,826), (1160,781)]
]:
    line(*p)

line((529,842), (544,992), (694,938), c="#36d5c9")


# RENDER THE ENTIRE SKUNK AS ONE RGBA SURFACE

canvas = FigureCanvasAgg(fig)
canvas.draw()

original = np.asarray(canvas.buffer_rgba()).copy()

HEIGHT, WIDTH = original.shape[:2]

Y, X = np.mgrid[0:HEIGHT, 0:WIDTH]

x = -130 + X / (WIDTH - 1) * 1415
y = -175 + Y / (HEIGHT - 1) * 1415


# SMOOTH DEFORMATION FIELD

def smooth(v):
    v = np.clip(v, 0, 1)
    return v * v * (3 - 2 * v)


tail_weight = (
    smooth((850 - y) / 550)
    * smooth((820 - x) / 250)
)

head_weight = (
    smooth((x - 790) / 300)
    * smooth((940 - y) / 250)
)

body_weight = (
    smooth((y - 650) / 150)
    * smooth((1100 - y) / 250)
    * smooth((x - 300) / 200)
    * smooth((950 - x) / 200)
)


# PREMULTIPLIED ALPHA
# Prevents dark fringes during interpolation.

source = original.astype(np.float32) / 255.0
source[:, :, :3] *= source[:, :, 3:4]


# ANIMATION

def animate(frame):

    phase = 2 * np.pi * frame / N

    # Gentle tail movement

    tail_angle = (
        0.035 * np.sin(phase)
        + 0.008 * np.sin(2 * phase + 0.5)
    )

    # Subtle head movement

    head_angle = 0.018 * np.sin(phase + 0.8)

    # Breathing

    breathing = 2.0 * np.sin(phase)

    # Continuous displacement field

    dx = (
        -(y - 850) * tail_angle * tail_weight
        -(y - 800) * head_angle * head_weight
    )

    dy = (
        (x - 325) * tail_angle * tail_weight
        + (x - 850) * head_angle * head_weight
        + breathing * body_weight
    )

    sample_x = X - dx * (WIDTH - 1) / 1415
    sample_y = Y - dy * (HEIGHT - 1) / 1415

    coordinates = [sample_y, sample_x]

    result = np.empty_like(source)

    for channel in range(4):

        result[:, :, channel] = map_coordinates(
            source[:, :, channel],
            coordinates,
            order=1,
            mode="constant",
            cval=0,
            prefilter=False
        )

    # Restore straight alpha

    alpha = result[:, :, 3:4]

    result[:, :, :3] = np.divide(
        result[:, :, :3],
        alpha,
        out=np.zeros_like(result[:, :, :3]),
        where=alpha > 1e-6
    )

    result = np.clip(result * 255, 0, 255)
    result = result.astype(np.uint8)

    skunk = Image.fromarray(result)

    if ENABLE_PUFF:
        skunk = add_puff(skunk, frame)

    return skunk


# PUFF ANIMATION

def add_puff(skunk, frame):

    background = Image.new(
        "RGBA",
        (WIDTH, HEIGHT),
        (0, 0, 0, 0)
    )

    t = (frame / N - 0.18) % 1

    for i in range(7):

        u = (t - i * 0.045) / 0.58

        if not 0 < u < 1:
            continue

        cx = 300 - 340 * u
        cy = 875 - 100 * u + 22 * np.sin(i * 2.4)

        radius = 12 + 45 * u + 8 * (i % 3)

        px = (cx + 130) / 1415 * WIDTH
        py = (cy + 175) / 1415 * HEIGHT
        r = radius / 1415 * WIDTH

        opacity = int(
            180 * np.sin(np.pi * u) ** 0.8
        )

        particle = Image.new(
            "RGBA",
            (WIDTH, HEIGHT),
            (0, 0, 0, 0)
        )

        draw = ImageDraw.Draw(particle)

        draw.ellipse(
            (px-r, py-r, px+r, py+r),
            fill=(0, 170, 131, opacity)
        )

        background = Image.alpha_composite(
            background,
            particle
        )

    return Image.alpha_composite(
        background,
        skunk
    )


# SHARED GIF PALETTE
# Avoids frame-to-frame color changes.

def create_palette():

    artwork = Image.fromarray(original).convert("RGB")

    sample = Image.new(
        "RGB",
        (WIDTH, HEIGHT + 20)
    )

    sample.paste(artwork, (0, 0))

    draw = ImageDraw.Draw(sample)

    draw.rectangle(
        (0, HEIGHT, WIDTH, HEIGHT + 20),
        fill=(0, 170, 131)
    )

    palette = sample.quantize(
        colors=255,
        method=Image.Quantize.MEDIANCUT,
        dither=Image.Dither.NONE
    )

    colors = palette.getpalette()

    # Reserve index 255 for transparency.

    colors = colors[:765]
    colors += [0] * (765 - len(colors))
    colors += colors[:3]

    palette.putpalette(colors)

    return palette


def gif_frame(image, palette):

    rgba = np.asarray(image)

    transparent = rgba[:, :, 3] < 128

    indexed = image.convert("RGB").quantize(
        palette=palette,
        dither=Image.Dither.NONE
    )

    pixels = np.asarray(indexed).copy()

    pixels[pixels == 255] = 0
    pixels[transparent] = 255

    output = Image.fromarray(pixels, mode="P")
    output.putpalette(palette.getpalette())

    output.info["transparency"] = 255

    return output


# STATIC PNG AND FAVICON

def export_static():

    image = Image.fromarray(original)

    bounds = image.getbbox()

    if bounds:
        image = image.crop(bounds)

    image.save(OUTPUT_DIR / "skunk.png")

    # Preserve proportions inside a square favicon.

    icon = Image.new(
        "RGBA",
        (256, 256),
        (0, 0, 0, 0)
    )

    thumbnail = image.copy()

    thumbnail.thumbnail(
        (240, 240),
        Image.Resampling.LANCZOS
    )

    offset = (
        (256 - thumbnail.width) // 2,
        (256 - thumbnail.height) // 2
    )

    icon.paste(thumbnail, offset)

    icon.save(
        OUTPUT_DIR / "favicon.ico",
        format="ICO",
        sizes=[
            (16, 16),
            (32, 32),
            (48, 48),
            (64, 64),
            (128, 128),
            (256, 256)
        ]
    )


# MAIN

if __name__ == "__main__":

    export_static()

    palette = create_palette()

    frames = []

    for frame in range(N):

        print(
            f"Rendering frame {frame + 1}/{N}",
            flush=True
        )

        frames.append(
            gif_frame(
                animate(frame),
                palette
            )
        )

    # GIF delays have a resolution of 10 ms.
    # Alternate delays to approximate 30 FPS.

    durations = [
        10 * (
            round((i + 1) * 100 / FPS)
            - round(i * 100 / FPS)
        )
        for i in range(N)
    ]

    frames[0].save(
        OUTPUT_DIR / OUTPUT,
        save_all=True,
        append_images=frames[1:],
        duration=durations,
        loop=0,
        transparency=255,
        disposal=2,
        optimize=False
    )

    plt.close(fig)

    print("\nExport completed:")
    print(OUTPUT_DIR / "skunk.png")
    print(OUTPUT_DIR / "favicon.ico")
    print(OUTPUT_DIR / OUTPUT)
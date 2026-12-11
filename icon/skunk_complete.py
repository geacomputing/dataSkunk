"""Animated skunk with transparent PNG, GIF and favicon."""

# Import numpy for use in this module.
import numpy as np
# Import matplotlib.pyplot for use in this module.
import matplotlib.pyplot as plt

# Import Path for use in this module.
from pathlib import Path
# Import Polygon for use in this module.
from matplotlib.patches import Polygon
# Import FigureCanvasAgg for use in this module.
from matplotlib.backends.backend_agg import FigureCanvasAgg
# Import map_coordinates for use in this module.
from scipy.ndimage import map_coordinates
# Import Image, ImageDraw for use in this module.
from PIL import Image, ImageDraw

# CONFIGURATION

# Frame count and frame rate define the length of one seamless animation loop.
# Disable the puff to render only the moving character.
ENABLE_PUFF = False
# Update FPS for the current operation.
FPS = 30
# Update N for the current operation.
N = 90
# Update SIZE for the current operation.
SIZE = 600
# Update OUTPUT for the current operation.
OUTPUT = "skunk_complete.gif"

# Update OUTPUT_DIR for the current operation.
OUTPUT_DIR = Path(__file__).parent

# COLORS

# Update D for the current operation.
D = "#20262e"
# Update B for the current operation.
B = "#1b2128"
# Update M for the current operation.
M = "#292f38"
# Update W for the current operation.
W = "#f0f0f2"
# Update T for the current operation.
T = "#009e91"
# Update L for the current operation.
L = "#fdfdfd"

# FIGURE

# Update (fig, ax) for the current operation.
fig, ax = plt.subplots(figsize=(4, 4), dpi=SIZE / 4)

# Call fig.subplots_adjust to perform this step.
fig.subplots_adjust(0, 0, 1, 1)
# Call fig.patch.set_alpha to perform this step.
fig.patch.set_alpha(0)
# Call ax.patch.set_alpha to perform this step.
ax.patch.set_alpha(0)

# Call ax.set to perform this step.
ax.set(
    xlim=(-130, 1285),
    ylim=(1240, -175),
    aspect="equal"
)

# Call ax.axis to perform this step.
ax.axis("off")


# Artwork is assembled from layered polygons in reference-image coordinates.
# Outlines and individual facets give the otherwise flat silhouette depth.
def poly(c, *p, outline=False):
    # Call ax.add_patch to perform this step.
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
    # Update (x, y) for the current operation.
    x, y = zip(*p)

    # Call ax.plot to perform this step.
    ax.plot(
        x, y,
        color=c,
        lw=w,
        solid_capstyle="round",
        solid_joinstyle="round"
    )


# TAIL

# Add a colored facet to the artwork.
poly(D, (32,442), (162,204), (306,103), (555,84),
     (695,180), (778,326), (700,548), (465,725),
     (314,887), (255,811), (241,731), (320,590),
     (215,462))

# Add a colored facet to the artwork.
poly(B, (306,103), (555,84), (600,185))
# Add a colored facet to the artwork.
poly(W, (306,103), (600,185), (535,395), (478,280))
# Add a colored facet to the artwork.
poly(W, (600,185), (704,387), (535,395))
# Add a colored facet to the artwork.
poly(W, (187,280), (478,280), (288,374), (32,442))
# Add a colored facet to the artwork.
poly(B, (32,442), (288,374), (215,462))
# Add a colored facet to the artwork.
poly(B, (288,374), (478,280), (454,589))
# Add a colored facet to the artwork.
poly(B, (478,280), (535,395), (454,589))
# Add a colored facet to the artwork.
poly(W, (535,395), (704,387), (454,589))

# Add a colored facet to the artwork.
poly(W, (704,387), (503,680), (370,747),
     (314,887), (299,713), (454,589))

# Add a colored facet to the artwork.
poly(B, (241,731), (299,713), (314,887), (255,811))

# Process each p in turn.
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
    # Draw an outline or detail on the artwork.
    line(*p)


# FAR LEGS

# Add a colored facet to the artwork.
poly(B, (435,1039), (600,1015), (512,1083),
     (527,1119), (568,1135), (579,1168),
     (465,1168), (449,1136))

# Add a colored facet to the artwork.
poly(M, (449,1136), (512,1083), (527,1119),
     (568,1135), (579,1168), (465,1168))

# Add a colored facet to the artwork.
poly(B, (780,975), (882,921), (843,1118),
     (890,1134), (907,1168), (813,1168),
     (754,1060))

# Add a colored facet to the artwork.
poly("#007f78", (780,975), (882,921), (843,1118))


# MAIN BODY

# Add a colored facet to the artwork.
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

# Add a colored facet to the artwork.
poly(B, (314,887), (465,725), (540,704),
     (649,736), (475,772), (370,827))

# Add a colored facet to the artwork.
poly(W, (314,887), (475,772), (649,736),
     (748,764), (766,730), (959,620),
     (1076,649), (1046,612), (1090,614),
     (1072,635), (1160,781), (1134,826),
     (1080,716), (1003,698), (982,665),
     (928,653), (897,713), (943,758),
     (851,798), (784,813), (529,842),
     (416,881), (294,1013))

# Add a colored facet to the artwork.
poly(T, (766,730), (879,619), (959,620))

# Add a colored facet to the artwork.
poly(B, (897,713), (928,653), (982,665),
     (1003,698), (945,699), (943,758))

# Add a colored facet to the artwork.
poly(M, (943,758), (1003,698), (1080,716),
     (1160,781), (1134,826), (1090,823))

# Add a colored facet to the artwork.
poly(B, (943,758), (1090,823), (1134,826),
     (960,835), (791,886), (851,798))

# Add a colored facet to the artwork.
poly(W, (1067,757), (1085,742), (1101,770))

# Add a colored facet to the artwork.
poly("#00a99a", (1160,781), (1201,791), (1171,798))

# Add a colored facet to the artwork.
poly("#00776f", (1171,798), (1201,791),
     (1190,815), (1178,819))

# Add a colored facet to the artwork.
poly(B, (294,1013), (416,881), (529,842),
     (313,1104), (258,1168), (232,1168))

# Add a colored facet to the artwork.
poly(D, (529,842), (544,992), (313,1104))
# Add a colored facet to the artwork.
poly(B, (529,842), (694,938), (544,992))
# Add a colored facet to the artwork.
poly(T, (544,992), (694,938), (660,1044))

# Add a colored facet to the artwork.
poly(M, (694,938), (791,886), (960,835),
     (882,921), (745,1071))

# Add a colored facet to the artwork.
poly(B, (694,938), (745,1071), (752,1129),
     (777,1143), (788,1168), (700,1168),
     (660,1044))

# Process each p in turn.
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
    # Draw an outline or detail on the artwork.
    line(*p)

# Draw an outline or detail on the artwork.
line((529,842), (544,992), (694,938), c="#36d5c9")


# RENDER THE ENTIRE SKUNK AS ONE RGBA SURFACE

# Rasterize once, then deform this shared image for each animation frame.
# This avoids rebuilding hundreds of vector shapes for every frame.
canvas = FigureCanvasAgg(fig)
# Call canvas.draw to perform this step.
canvas.draw()

# Update original for the current operation.
original = np.asarray(canvas.buffer_rgba()).copy()

# Update (HEIGHT, WIDTH) for the current operation.
HEIGHT, WIDTH = original.shape[:2]

# Update (Y, X) for the current operation.
Y, X = np.mgrid[0:HEIGHT, 0:WIDTH]

# Update x for the current operation.
x = -130 + X / (WIDTH - 1) * 1415
# Update y for the current operation.
y = -175 + Y / (HEIGHT - 1) * 1415


# SMOOTH DEFORMATION FIELD

# Smoothstep produces gradual transitions between moving and stationary areas,
# avoiding visible seams where tail, head, and body deformations overlap.
def smooth(v):
    # Update v for the current operation.
    v = np.clip(v, 0, 1)
    # Return the result to the caller.
    return v * v * (3 - 2 * v)


# Update tail_weight for the current operation.
tail_weight = (
    smooth((850 - y) / 550)
    * smooth((820 - x) / 250)
)

# Update head_weight for the current operation.
head_weight = (
    smooth((x - 790) / 300)
    * smooth((940 - y) / 250)
)

# Update body_weight for the current operation.
body_weight = (
    smooth((y - 650) / 150)
    * smooth((1100 - y) / 250)
    * smooth((x - 300) / 200)
    * smooth((950 - x) / 200)
)


# PREMULTIPLIED ALPHA
# Prevents dark fringes during interpolation.

# Update source for the current operation.
source = original.astype(np.float32) / 255.0
# Update source[:, :, :3] for the current operation.
source[:, :, :3] *= source[:, :, 3:4]


# ANIMATION

# Convert the frame index to a periodic phase, then resample the premultiplied
# image through the combined deformation field for a continuous loop.
def animate(frame):

    # Update phase for the current operation.
    phase = 2 * np.pi * frame / N

    # Gentle tail movement

    # Update tail_angle for the current operation.
    tail_angle = (
        0.035 * np.sin(phase)
        + 0.008 * np.sin(2 * phase + 0.5)
    )

    # Subtle head movement

    # Update head_angle for the current operation.
    head_angle = 0.018 * np.sin(phase + 0.8)

    # Breathing

    # Update breathing for the current operation.
    breathing = 2.0 * np.sin(phase)

    # Continuous displacement field

    # Update dx for the current operation.
    dx = (
        -(y - 850) * tail_angle * tail_weight
        -(y - 800) * head_angle * head_weight
    )

    # Update dy for the current operation.
    dy = (
        (x - 325) * tail_angle * tail_weight
        + (x - 850) * head_angle * head_weight
        + breathing * body_weight
    )

    # Update sample_x for the current operation.
    sample_x = X - dx * (WIDTH - 1) / 1415
    # Update sample_y for the current operation.
    sample_y = Y - dy * (HEIGHT - 1) / 1415

    # Update coordinates for the current operation.
    coordinates = [sample_y, sample_x]

    # Update result for the current operation.
    result = np.empty_like(source)

    # Process each channel in turn.
    for channel in range(4):

        # Update result[:, :, channel] for the current operation.
        result[:, :, channel] = map_coordinates(
            source[:, :, channel],
            coordinates,
            order=1,
            mode="constant",
            cval=0,
            prefilter=False
        )

    # Restore straight alpha

    # Update alpha for the current operation.
    alpha = result[:, :, 3:4]

    # Update result[:, :, :3] for the current operation.
    result[:, :, :3] = np.divide(
        result[:, :, :3],
        alpha,
        out=np.zeros_like(result[:, :, :3]),
        where=alpha > 1e-6
    )

    # Update result for the current operation.
    result = np.clip(result * 255, 0, 255)
    # Update result for the current operation.
    result = result.astype(np.uint8)

    # Update skunk for the current operation.
    skunk = Image.fromarray(result)

    # Check whether ENABLE_PUFF.
    if ENABLE_PUFF:
        # Update skunk for the current operation.
        skunk = add_puff(skunk, frame)

    # Return the result to the caller.
    return skunk


# PUFF ANIMATION

# Composite short-lived particles behind the character. Each particle has a
# staggered phase so the puff spreads and fades over successive frames.
def add_puff(skunk, frame):

    # Update background for the current operation.
    background = Image.new(
        "RGBA",
        (WIDTH, HEIGHT),
        (0, 0, 0, 0)
    )

    # Update t for the current operation.
    t = (frame / N - 0.18) % 1

    # Process each i in turn.
    for i in range(7):

        # Update u for the current operation.
        u = (t - i * 0.045) / 0.58

        # Check whether not 0 < u < 1.
        if not 0 < u < 1:
            # Skip the rest of this iteration.
            continue

        # Update cx for the current operation.
        cx = 300 - 340 * u
        # Update cy for the current operation.
        cy = 875 - 100 * u + 22 * np.sin(i * 2.4)

        # Update radius for the current operation.
        radius = 12 + 45 * u + 8 * (i % 3)

        # Update px for the current operation.
        px = (cx + 130) / 1415 * WIDTH
        # Update py for the current operation.
        py = (cy + 175) / 1415 * HEIGHT
        # Update r for the current operation.
        r = radius / 1415 * WIDTH

        # Update opacity for the current operation.
        opacity = int(
            180 * np.sin(np.pi * u) ** 0.8
        )

        # Update particle for the current operation.
        particle = Image.new(
            "RGBA",
            (WIDTH, HEIGHT),
            (0, 0, 0, 0)
        )

        # Update draw for the current operation.
        draw = ImageDraw.Draw(particle)

        # Call draw.ellipse to perform this step.
        draw.ellipse(
            (px-r, py-r, px+r, py+r),
            fill=(0, 170, 131, opacity)
        )

        # Update background for the current operation.
        background = Image.alpha_composite(
            background,
            particle
        )

    # Return the result to the caller.
    return Image.alpha_composite(
        background,
        skunk
    )


# SHARED GIF PALETTE
# Avoids frame-to-frame color changes.

# Build one palette for all frames and reserve the last index for transparent
# pixels; a shared palette reduces visible color flicker in the GIF.
def create_palette():

    # Update artwork for the current operation.
    artwork = Image.fromarray(original).convert("RGB")

    # Update sample for the current operation.
    sample = Image.new(
        "RGB",
        (WIDTH, HEIGHT + 20)
    )

    # Call sample.paste to perform this step.
    sample.paste(artwork, (0, 0))

    # Update draw for the current operation.
    draw = ImageDraw.Draw(sample)

    # Call draw.rectangle to perform this step.
    draw.rectangle(
        (0, HEIGHT, WIDTH, HEIGHT + 20),
        fill=(0, 170, 131)
    )

    # Update palette for the current operation.
    palette = sample.quantize(
        colors=255,
        method=Image.Quantize.MEDIANCUT,
        dither=Image.Dither.NONE
    )

    # Update colors for the current operation.
    colors = palette.getpalette()

    # Reserve index 255 for transparency.

    # Update colors for the current operation.
    colors = colors[:765]
    # Update colors for the current operation.
    colors += [0] * (765 - len(colors))
    # Update colors for the current operation.
    colors += colors[:3]

    # Call palette.putpalette to perform this step.
    palette.putpalette(colors)

    # Return the result to the caller.
    return palette


# Quantize against the shared palette and explicitly map transparent pixels
# to the reserved index, since GIF supports indexed rather than full alpha.
def gif_frame(image, palette):

    # Update rgba for the current operation.
    rgba = np.asarray(image)

    # Update transparent for the current operation.
    transparent = rgba[:, :, 3] < 128

    # Update indexed for the current operation.
    indexed = image.convert("RGB").quantize(
        palette=palette,
        dither=Image.Dither.NONE
    )

    # Update pixels for the current operation.
    pixels = np.asarray(indexed).copy()

    # Update pixels[pixels == 255] for the current operation.
    pixels[pixels == 255] = 0
    # Update pixels[transparent] for the current operation.
    pixels[transparent] = 255

    # Update output for the current operation.
    output = Image.fromarray(pixels, mode="P")
    # Call output.putpalette to perform this step.
    output.putpalette(palette.getpalette())

    # Update output.info['transparency'] for the current operation.
    output.info["transparency"] = 255

    # Return the result to the caller.
    return output


# STATIC PNG AND FAVICON

# Crop transparent margins for the static assets and write icon variants.
def export_static():

    # Update image for the current operation.
    image = Image.fromarray(original)

    # Update bounds for the current operation.
    bounds = image.getbbox()

    # Check whether bounds.
    if bounds:
        # Update image for the current operation.
        image = image.crop(bounds)

    # Call image.save to perform this step.
    image.save(OUTPUT_DIR / "skunk.png")

    # Preserve proportions inside a square favicon.

    # Update icon for the current operation.
    icon = Image.new(
        "RGBA",
        (256, 256),
        (0, 0, 0, 0)
    )

    # Update thumbnail for the current operation.
    thumbnail = image.copy()

    # Call thumbnail.thumbnail to perform this step.
    thumbnail.thumbnail(
        (240, 240),
        Image.Resampling.LANCZOS
    )

    # Update offset for the current operation.
    offset = (
        (256 - thumbnail.width) // 2,
        (256 - thumbnail.height) // 2
    )

    # Call icon.paste to perform this step.
    icon.paste(thumbnail, offset)

    # Call icon.save to perform this step.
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

# Check whether __name__ == '__main__'.
if __name__ == "__main__":

    # Render static assets first, then encode all frames with looping enabled.
    export_static()

    # Update palette for the current operation.
    palette = create_palette()

    # Update frames for the current operation.
    frames = []

    # Process each frame in turn.
    for frame in range(N):

        # Report progress or an error to the console.
        print(
            f"Rendering frame {frame + 1}/{N}",
            flush=True
        )

        # Call frames.append to perform this step.
        frames.append(
            gif_frame(
                animate(frame),
                palette
            )
        )

    # GIF delays have a resolution of 10 ms.
    # Alternate delays to approximate 30 FPS.

    # Update durations for the current operation.
    durations = [
        10 * (
            round((i + 1) * 100 / FPS)
            - round(i * 100 / FPS)
        )
        for i in range(N)
    ]

    # Call frames[0].save to perform this step.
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

    # Call plt.close to perform this step.
    plt.close(fig)

    # Report progress or an error to the console.
    print("\nExport completed:")
    # Report progress or an error to the console.
    print(OUTPUT_DIR / "skunk.png")
    # Report progress or an error to the console.
    print(OUTPUT_DIR / "favicon.ico")
    # Report progress or an error to the console.
    print(OUTPUT_DIR / OUTPUT)
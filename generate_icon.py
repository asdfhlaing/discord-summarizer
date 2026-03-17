"""Generate an animated GIF icon for the Discord Summarizer Bot."""

import sys
import math

sys.path.insert(0, r"C:\Users\atmhl\.copilot\installed-plugins\anthropic-agent-skills\example-skills\skills\slack-gif-creator")

from PIL import Image, ImageDraw
from core.gif_builder import GIFBuilder
from core.frame_composer import create_gradient_background
from core.easing import interpolate

SIZE = 128
NUM_FRAMES = 24
FPS = 12

# Colors
BG_TOP = (88, 101, 242)      # Discord blurple
BG_BOTTOM = (45, 50, 80)     # Dark navy
LINE_COLORS = [
    (255, 255, 255),          # White
    (200, 210, 255),          # Light blue-white
    (170, 190, 255),          # Soft blue
    (220, 225, 255),          # Pale blue
    (190, 200, 255),          # Mid blue
]
SUMMARY_COLOR = (255, 220, 100)   # Gold/yellow for summary
SPARKLE_COLOR = (255, 255, 200)   # Warm sparkle


def draw_rounded_rect(draw, bbox, radius, fill, outline=None, width=1):
    """Draw a rounded rectangle."""
    x1, y1, x2, y2 = bbox
    draw.rounded_rectangle(bbox, radius=radius, fill=fill, outline=outline, width=width)


def draw_chat_lines(draw, lines_data, alpha=1.0):
    """Draw chat message lines."""
    for x, y, w, color in lines_data:
        r, g, b = color
        # Blend with background for alpha effect
        r = int(r * alpha)
        g = int(g * alpha)
        b = int(b * alpha)
        draw.rounded_rectangle(
            [x, y, x + w, y + 4],
            radius=2,
            fill=(r, g, b),
        )


builder = GIFBuilder(width=SIZE, height=SIZE, fps=FPS)

# Define the chat lines (x, y, width, color)
chat_lines = [
    (20, 22, 70, LINE_COLORS[0]),
    (20, 32, 55, LINE_COLORS[1]),
    (20, 42, 85, LINE_COLORS[2]),
    (20, 52, 45, LINE_COLORS[3]),
    (20, 62, 65, LINE_COLORS[4]),
    (20, 72, 50, LINE_COLORS[0]),
    (20, 82, 75, LINE_COLORS[1]),
    (20, 92, 40, LINE_COLORS[2]),
]

for i in range(NUM_FRAMES):
    t = i / (NUM_FRAMES - 1)  # 0.0 to 1.0
    frame = create_gradient_background(SIZE, SIZE, BG_TOP, BG_BOTTOM)
    draw = ImageDraw.Draw(frame)

    # Draw a subtle document/chat panel background
    draw.rounded_rectangle(
        [12, 14, 116, 114],
        radius=10,
        fill=(30, 35, 65),
        outline=(100, 110, 180),
        width=2,
    )

    if t < 0.4:
        # Phase 1: Chat lines appear with stagger
        phase_t = t / 0.4
        for idx, (x, y, w, color) in enumerate(chat_lines):
            line_t = max(0.0, min(1.0, (phase_t - idx * 0.08) / 0.3))
            eased = interpolate(0, 1, line_t, "ease_out")
            # Slide in from left
            actual_x = interpolate(-40, x, line_t, "ease_out")
            draw.rounded_rectangle(
                [actual_x, y, actual_x + w * eased, y + 4],
                radius=2,
                fill=color,
            )

    elif t < 0.65:
        # Phase 2: Lines converge to center
        phase_t = (t - 0.4) / 0.25
        center_y = 58
        for idx, (x, y, w, color) in enumerate(chat_lines):
            eased = interpolate(0, 1, phase_t, "ease_in_out")
            new_y = interpolate(y, center_y, eased, "ease_in_out")
            # Fade out
            alpha = max(0, 1.0 - eased * 0.7)
            r, g, b = color
            faded = (int(r * alpha), int(g * alpha), int(b * alpha))
            # Shrink width
            new_w = interpolate(w, 30, eased, "ease_in")
            draw.rounded_rectangle(
                [x, new_y, x + new_w, new_y + 4],
                radius=2,
                fill=faded,
            )

    elif t < 0.85:
        # Phase 3: Summary line expands with glow
        phase_t = (t - 0.65) / 0.2
        eased = interpolate(0, 1, phase_t, "ease_out")

        # Glow behind summary
        glow_size = int(eased * 8)
        if glow_size > 0:
            glow_color = (255, 220, 100, 40)
            draw.rounded_rectangle(
                [20 - glow_size, 54 - glow_size, 20 + 88 * eased + glow_size, 66 + glow_size],
                radius=6,
                fill=(80, 70, 30),
            )

        # Summary line
        summary_w = interpolate(0, 88, eased, "ease_out")
        draw.rounded_rectangle(
            [20, 54, 20 + summary_w, 66],
            radius=4,
            fill=SUMMARY_COLOR,
        )

        # Small detail lines below
        if phase_t > 0.3:
            sub_t = (phase_t - 0.3) / 0.7
            sub_eased = interpolate(0, 1, sub_t, "ease_out")
            draw.rounded_rectangle(
                [24, 72, 24 + 60 * sub_eased, 76],
                radius=2,
                fill=(180, 190, 220),
            )
        if phase_t > 0.5:
            sub_t2 = (phase_t - 0.5) / 0.5
            sub_eased2 = interpolate(0, 1, sub_t2, "ease_out")
            draw.rounded_rectangle(
                [24, 82, 24 + 45 * sub_eased2, 86],
                radius=2,
                fill=(160, 170, 200),
            )

    else:
        # Phase 4: Summary holds with sparkles
        phase_t = (t - 0.85) / 0.15

        # Glow
        draw.rounded_rectangle(
            [12, 46, 108, 74],
            radius=6,
            fill=(80, 70, 30),
        )

        # Summary line
        draw.rounded_rectangle(
            [20, 54, 108, 66],
            radius=4,
            fill=SUMMARY_COLOR,
        )

        # Detail lines
        draw.rounded_rectangle([24, 72, 84, 76], radius=2, fill=(180, 190, 220))
        draw.rounded_rectangle([24, 82, 69, 86], radius=2, fill=(160, 170, 200))

        # Sparkles
        sparkle_positions = [(95, 38), (30, 42), (100, 80), (45, 98)]
        for sx, sy in sparkle_positions:
            pulse = math.sin(phase_t * math.pi * 2 + sx) * 0.5 + 0.5
            size = int(2 + pulse * 3)
            # Cross sparkle
            draw.line([(sx - size, sy), (sx + size, sy)], fill=SPARKLE_COLOR, width=2)
            draw.line([(sx, sy - size), (sx, sy + size)], fill=SPARKLE_COLOR, width=2)

    builder.add_frame(frame)

output_path = r"C:\Users\atmhl\source\repos\discord-summarizer\bot-icon.gif"
info = builder.save(output_path, num_colors=64, remove_duplicates=True)
print(f"\nDone! Icon saved to: {output_path}")

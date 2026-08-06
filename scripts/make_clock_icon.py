"""Generate assets/clock_icon.ico — the executable's icon.

A clock, at the user's request. Drawn rather than sourced: an icon is generic, so
generating one is fine, whereas Contoso's logo is theirs and is never fabricated.

Multiple sizes in one .ico on purpose. Windows picks a size per context — 16px in
the title bar, 32px in the taskbar, 256px in Explorer's large-icon view — and a
single-size icon gets scaled by the OS, which looks visibly rough at the small
end where it is seen most.

Run: python scripts/make_clock_icon.py
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "assets" / "clock_icon.ico"

# Drawn at 1024 and downsampled, so the small sizes come from a supersampled
# source rather than from redrawing thin strokes that would alias badly.
CANVAS = 1024
SIZES = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]

# Contoso's palette, so the exe icon and the app header agree.
RIM = (81, 99, 158, 255)          # #51639e  brand
FACE = (255, 255, 255, 255)
HANDS = (63, 79, 130, 255)        # #3f4f82  brand deep
TICKS = (81, 99, 158, 255)


def draw_clock(size: int = CANVAS) -> Image.Image:
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    pad = size * 0.06
    box = (pad, pad, size - pad, size - pad)
    rim_width = int(size * 0.075)

    draw.ellipse(box, fill=FACE, outline=RIM, width=rim_width)

    centre = size / 2
    radius = centre - pad - rim_width

    # Four cardinal ticks only. Twelve would disappear into mush at 16px, which
    # is the size this icon is seen at most often.
    tick_len, tick_w = radius * 0.16, max(2, int(size * 0.035))
    for dx, dy in ((0, -1), (1, 0), (0, 1), (-1, 0)):
        start = (centre + dx * (radius * 0.78), centre + dy * (radius * 0.78))
        end = (centre + dx * (radius * 0.78 - tick_len * -1 * (dx or dy) * (dx or dy)),
               centre + dy * (radius * 0.78 - tick_len * -1))
        # Simple inward tick from the rim.
        end = (centre + dx * (radius * 0.62), centre + dy * (radius * 0.62))
        draw.line([start, end], fill=TICKS, width=tick_w)

    # 10:10 — the conventional clock pose, and it keeps both hands clear of the
    # ticks so they stay legible when downsampled.
    hour_len, minute_len = radius * 0.48, radius * 0.72
    hand_w = max(3, int(size * 0.05))
    draw.line([(centre, centre),
               (centre - hour_len * 0.5, centre - hour_len * 0.86)],
              fill=HANDS, width=hand_w)
    draw.line([(centre, centre),
               (centre + minute_len * 0.42, centre - minute_len * 0.9)],
              fill=HANDS, width=max(2, int(hand_w * 0.8)))

    hub = size * 0.035
    draw.ellipse((centre - hub, centre - hub, centre + hub, centre + hub),
                 fill=HANDS)
    return image


def main() -> int:
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    master = draw_clock()
    master.save(TARGET, format="ICO", sizes=SIZES)

    written = Image.open(TARGET)
    print(f"wrote {TARGET}")
    print(f"  bytes: {TARGET.stat().st_size}")
    print(f"  sizes: {sorted(written.info.get('sizes', []))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

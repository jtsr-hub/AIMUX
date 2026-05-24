#!/usr/bin/env python3
"""Render an asciinema ``.cast`` to a PNG (final state) and animated GIF.

Minimal but real: handles the ANSI SGR subset AIMUX actually uses (bold,
dim, 8-color foreground, reset). Skips cursor movement, scroll, and other
VT100 quirks the AIMUX cast file does not emit.

Usage:
    python3 demos/scripts/cast_to_image.py
    # produces docs/images/comparison.png  (final state)
    # produces docs/images/comparison.gif  (8 cumulative slides)
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parents[2]
CAST_PATH = REPO_ROOT / "demos" / "comparison.cast"
PNG_PATH = REPO_ROOT / "docs" / "images" / "comparison.png"
GIF_PATH = REPO_ROOT / "docs" / "images" / "comparison.gif"

FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
FONT_PX = 14
LINE_GAP = 2
PAD = 18
BG = (24, 24, 28)              # dark slate
FG = (235, 235, 235)

# 8-color palette (ANSI fg 30-37 / bright 90-97). Bright variants are used by
# the cast script's `\033[1;3xm` (bold + color).
ANSI_8 = {
    30: (40, 40, 40),    31: (220, 80, 80),     32: (90, 200, 90),    33: (220, 200, 90),
    34: (90, 130, 220),  35: (190, 90, 200),    36: (90, 200, 220),   37: (220, 220, 220),
    90: (110, 110, 110), 91: (255, 100, 100),   92: (130, 230, 130),  93: (250, 220, 110),
    94: (130, 170, 255), 95: (230, 130, 240),   96: (130, 230, 250),  97: (255, 255, 255),
}

# Single SGR token: ESC [ ... m, e.g., "1;33", "0", "36".
ANSI_RE = re.compile(r"\x1b\[([0-9;]*)m")


def _resolve_style(codes: list[int]) -> tuple[tuple[int, int, int], bool, bool]:
    """Reduce a sequence of SGR ints to (color, bold, dim)."""
    color = FG
    bold = False
    dim = False
    bright_next = False
    for n in codes:
        if n == 0:
            color, bold, dim, bright_next = FG, False, False, False
        elif n == 1:
            bold = True
            bright_next = True
        elif n == 2:
            dim = True
        elif n == 22:
            bold, dim, bright_next = False, False, False
        elif 30 <= n <= 37:
            base = n + 60 if bright_next else n
            color = ANSI_8.get(base, FG)
        elif 90 <= n <= 97:
            color = ANSI_8.get(n, FG)
    if dim and not bold:
        color = tuple(int(c * 0.55) for c in color)
    return color, bold, dim


def _parse_chunks(text: str) -> list[tuple[str, tuple[int, int, int], bool]]:
    """Walk through *text*, splitting on ANSI escapes.

    Returns a list of (literal_text, color, bold). Newlines are kept inside
    the literal_text so the caller can wrap on '\\n'.
    """
    out: list[tuple[str, tuple[int, int, int], bool]] = []
    pos = 0
    cur_color, cur_bold = FG, False
    for match in ANSI_RE.finditer(text):
        if match.start() > pos:
            out.append((text[pos:match.start()], cur_color, cur_bold))
        codes_str = match.group(1)
        codes = [int(c) for c in codes_str.split(";") if c] if codes_str else [0]
        cur_color, cur_bold, _ = _resolve_style(codes)
        pos = match.end()
    if pos < len(text):
        out.append((text[pos:], cur_color, cur_bold))
    return out


def _render(text: str, *, width: int = 120) -> Image.Image:
    chunks = _parse_chunks(text)
    font_regular = ImageFont.truetype(FONT_PATH, FONT_PX)
    try:
        font_bold = ImageFont.truetype(FONT_PATH.replace("DejaVuSansMono.ttf", "DejaVuSansMono-Bold.ttf"), FONT_PX)
    except OSError:
        font_bold = font_regular  # fall back if bold not present
    # Measure: monospace, so each char is constant width.
    ch_w = font_regular.getlength("M")
    ch_h = FONT_PX + LINE_GAP

    # First pass: count lines.
    full_text = "".join(c[0] for c in chunks)
    lines = full_text.split("\n")
    # Trim trailing empty lines.
    while lines and not lines[-1].strip():
        lines.pop()
    line_count = max(len(lines), 1)

    img_w = int(PAD * 2 + ch_w * width)
    img_h = int(PAD * 2 + ch_h * line_count)
    img = Image.new("RGB", (img_w, img_h), BG)
    draw = ImageDraw.Draw(img)

    # Second pass: walk chunks again, advancing x/y.
    x_px = PAD
    y_px = PAD
    for body, color, bold in chunks:
        for ch in body:
            if ch == "\n":
                x_px = PAD
                y_px += ch_h
                continue
            if ch == "\r":
                x_px = PAD
                continue
            font = font_bold if bold else font_regular
            draw.text((x_px, y_px), ch, font=font, fill=color)
            x_px += ch_w
    return img


def _load_cast_text() -> str:
    with CAST_PATH.open(encoding="utf-8") as f:
        f.readline()  # header
        return "".join(json.loads(line)[2] for line in f if line.strip())


def _load_cast_events() -> list[tuple[float, str]]:
    events: list[tuple[float, str]] = []
    with CAST_PATH.open(encoding="utf-8") as f:
        f.readline()
        for line in f:
            if not line.strip():
                continue
            t, kind, data = json.loads(line)
            if kind == "o":
                events.append((float(t), data))
    return events


def _render_png() -> Path:
    img = _render(_load_cast_text())
    PNG_PATH.parent.mkdir(parents=True, exist_ok=True)
    img.save(PNG_PATH, optimize=True)
    return PNG_PATH


def _render_gif(*, frames: int = 8) -> Path:
    events = _load_cast_events()
    total = events[-1][0] if events else 0.0
    cumulative = ""
    frame_imgs: list[Image.Image] = []
    sample_times = [total * (i + 1) / frames for i in range(frames)]
    next_target_idx = 0
    for t, chunk in events:
        cumulative += chunk
        # Sample a frame each time we cross a target time.
        while next_target_idx < len(sample_times) and t >= sample_times[next_target_idx]:
            frame_imgs.append(_render(cumulative))
            next_target_idx += 1
    while len(frame_imgs) < frames:
        frame_imgs.append(_render(cumulative))
    # Normalize sizes (last frame is biggest; pad earlier frames to its size).
    max_w = max(f.width for f in frame_imgs)
    max_h = max(f.height for f in frame_imgs)
    normalized = []
    for f in frame_imgs:
        if (f.width, f.height) == (max_w, max_h):
            normalized.append(f.convert("P", palette=Image.ADAPTIVE))
        else:
            base = Image.new("RGB", (max_w, max_h), BG)
            base.paste(f, (0, 0))
            normalized.append(base.convert("P", palette=Image.ADAPTIVE))
    # Frame durations: hold final frame longer.
    durations = [2000] * (len(normalized) - 1) + [5000]
    GIF_PATH.parent.mkdir(parents=True, exist_ok=True)
    normalized[0].save(
        GIF_PATH,
        save_all=True,
        append_images=normalized[1:],
        duration=durations,
        loop=0,
        optimize=True,
    )
    return GIF_PATH


def main() -> int:
    png = _render_png()
    print(f"wrote {png.relative_to(REPO_ROOT)} ({png.stat().st_size // 1024} KB)")
    gif = _render_gif(frames=8)
    print(f"wrote {gif.relative_to(REPO_ROOT)} ({gif.stat().st_size // 1024} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

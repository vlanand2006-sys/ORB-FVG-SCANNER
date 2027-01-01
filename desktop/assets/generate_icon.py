"""Generate crisp multi-resolution Windows .ico and PNG preview for ORB-FVG Scanner.

Uses 4x supersampling (1024x1024 canvas downsampled with LANCZOS) so every icon frame
(16x16 through 256x256) stays razor-sharp on Windows Desktop, Taskbar, and Start Menu.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ASSETS_DIR = Path(__file__).resolve().parent
OUT_PNG = ASSETS_DIR / "orb-fvg-scanner.png"
OUT_ICO = ASSETS_DIR / "orb-fvg-scanner.ico"
ICO_SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def _draw_vertical_gradient(size: int, top_rgb: tuple[int, int, int], bot_rgb: tuple[int, int, int]) -> Image.Image:
    grad = Image.new("RGBA", (size, size), (0, 0, 0, 255))
    px = grad.load()
    for y in range(size):
        t = y / max(1, size - 1)
        r = int(top_rgb[0] + (bot_rgb[0] - top_rgb[0]) * t)
        g = int(top_rgb[1] + (bot_rgb[1] - top_rgb[1]) * t)
        b = int(top_rgb[2] + (bot_rgb[2] - top_rgb[2]) * t)
        for x in range(size):
            px[x, y] = (r, g, b, 255)
    return grad


def _draw_dashed_line(
    draw: ImageDraw.ImageDraw,
    x1: int,
    x2: int,
    y: int,
    color: tuple[int, int, int, int],
    width: int,
    dash: int,
    gap: int,
) -> None:
    x = x1
    while x < x2:
        draw.line([(x, y), (min(x + dash, x2), y)], fill=color, width=width)
        x += dash + gap


def _draw_candle(
    draw: ImageDraw.ImageDraw,
    cx: int,
    body_w: int,
    wick_top: int,
    wick_bot: int,
    body_top: int,
    body_bot: int,
    fill: tuple[int, int, int, int],
    wick_color: tuple[int, int, int, int],
    wick_w: int,
    radius: int,
) -> None:
    draw.line([(cx, wick_top), (cx, wick_bot)], fill=wick_color, width=wick_w)
    draw.rounded_rectangle(
        [cx - body_w // 2, body_top, cx + body_w // 2, body_bot],
        radius=radius,
        fill=fill,
    )


def render_icon(canvas_size: int = 1024) -> Image.Image:
    s = canvas_size
    scale = s / 512.0
    p = lambda v: int(round(v * scale))

    # Rounded dark navy badge mask
    bg_grad = _draw_vertical_gradient(s, (16, 26, 46), (5, 9, 18))
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle([p(18), p(18), p(494), p(494)], radius=p(106), fill=255)

    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    img.paste(bg_grad, (0, 0), mask)

    overlay = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)

    # Soft blurred ambient emerald/cyan glow inside badge
    od.ellipse([p(150), p(-30), p(510), p(330)], fill=(16, 185, 129, 70))
    od.ellipse([p(250), p(20), p(520), p(290)], fill=(56, 189, 248, 55))
    overlay = overlay.filter(ImageFilter.GaussianBlur(radius=p(56)))
    img = Image.alpha_composite(img, overlay)

    # Keep glow clipped cleanly to rounded badge
    clipped = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    clipped.paste(img, (0, 0), mask)
    img = clipped

    # Draw interior artwork on an alpha-composited layer clipped to the badge
    art = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(art, "RGBA")

    # Subtle horizontal grid lines
    for gy in (152, 256, 360):
        d.line([(p(72), p(gy)), (p(440), p(gy))], fill=(51, 65, 85, 85), width=p(3))

    # Opening Range High (emerald dashed) & Low (rose dashed)
    _draw_dashed_line(d, p(68), p(444), p(312), (16, 185, 129, 225), p(7), p(18), p(12))
    _draw_dashed_line(d, p(68), p(444), p(400), (244, 63, 94, 210), p(7), p(18), p(12))

    # Bullish FVG shaded zone (semi-transparent emerald/cyan glass band)
    d.rounded_rectangle(
        [p(218), p(216), p(434), p(286)],
        radius=p(10),
        fill=(16, 185, 129, 52),
        outline=(52, 211, 153, 180),
        width=p(4),
    )

    # 4 Candlesticks (ORB consolidation -> pre-breakout -> strong breakout expansion -> retest/continuation)
    _draw_candle(
        d, cx=p(122), body_w=p(44), wick_top=p(314), wick_bot=p(398),
        body_top=p(330), body_bot=p(382),
        fill=(244, 63, 94, 255), wick_color=(251, 113, 133, 255), wick_w=p(10), radius=p(8),
    )
    _draw_candle(
        d, cx=p(196), body_w=p(44), wick_top=p(292), wick_bot=p(382),
        body_top=p(310), body_bot=p(362),
        fill=(16, 185, 129, 255), wick_color=(52, 211, 153, 255), wick_w=p(10), radius=p(8),
    )
    _draw_candle(
        d, cx=p(278), body_w=p(52), wick_top=p(138), wick_bot=p(322),
        body_top=p(160), body_bot=p(306),
        fill=(52, 211, 153, 255), wick_color=(110, 231, 183, 255), wick_w=p(12), radius=p(10),
    )
    _draw_candle(
        d, cx=p(366), body_w=p(52), wick_top=p(102), wick_bot=p(256),
        body_top=p(120), body_bot=p(222),
        fill=(56, 189, 248, 255), wick_color=(125, 211, 252, 255), wick_w=p(12), radius=p(10),
    )

    # Subtle shadow + upward breakout trend arrow
    pts = [(p(112), p(254)), (p(212), p(182)), (p(264), p(214)), (p(386), p(104))]
    shadow_pts = [(x, y + p(5)) for x, y in pts]
    d.line(shadow_pts, fill=(5, 9, 18, 175), width=p(18), joint="curve")
    d.line(pts, fill=(56, 189, 248, 255), width=p(13), joint="curve")
    d.polygon([(p(418), p(74)), (p(364), p(88)), (p(402), p(128))], fill=(56, 189, 248, 255))

    img = Image.alpha_composite(img, art)

    # Crisp inner emerald/cyan rim (no harsh outer dark fringe)
    rim = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    ImageDraw.Draw(rim).rounded_rectangle(
        [p(24), p(24), p(488), p(488)],
        radius=p(100),
        outline=(52, 211, 153, 185),
        width=p(7),
    )
    rim_clipped = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    rim_clipped.paste(rim, (0, 0), mask)
    img = Image.alpha_composite(img, rim_clipped)

    return img


def main() -> None:
    master = render_icon(1024)
    preview = master.resize((512, 512), Image.Resampling.LANCZOS)
    preview.save(OUT_PNG, format="PNG")
    # Save multi-resolution Windows ICO with every requested frame size
    master.save(OUT_ICO, format="ICO", sizes=ICO_SIZES)
    print(f"Generated PNG: {OUT_PNG} ({OUT_PNG.stat().st_size} bytes)")
    print(f"Generated ICO: {OUT_ICO} ({OUT_ICO.stat().st_size} bytes) with sizes={ICO_SIZES}")


if __name__ == "__main__":
    main()

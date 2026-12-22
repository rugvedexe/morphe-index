#!/usr/bin/env python3
"""
Generates original responsive Morphe Archive icon assets:
  - docs/favicon.svg (scalable vector)
  - docs/icons/icon-192.png
  - docs/icons/icon-512.png
  - docs/icons/icon-512-maskable.png
  - docs/icons/apple-touch-icon.png (180x180)
  - docs/icon_preview.png (dark showcase sheet)
"""
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
ICONS = DOCS / "icons"

SVG_CONTENT = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="512" height="512">
  <defs>
    <linearGradient id="bg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#1E5AA8"/>
      <stop offset="55%" stop-color="#1280AC"/>
      <stop offset="100%" stop-color="#00AFAE"/>
    </linearGradient>
    <linearGradient id="card" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#FFFFFF"/>
      <stop offset="100%" stop-color="#EAF6FA"/>
    </linearGradient>
    <linearGradient id="mgrad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#1E5AA8"/>
      <stop offset="100%" stop-color="#00AFAE"/>
    </linearGradient>
  </defs>
  <rect x="0" y="0" width="512" height="512" rx="122" fill="url(#bg)"/>
  <!-- Back archive stack cards -->
  <rect x="136" y="76" width="240" height="56" rx="28" fill="#FFFFFF" fill-opacity="0.28"/>
  <rect x="108" y="114" width="296" height="68" rx="30" fill="#FFFFFF" fill-opacity="0.52"/>
  <!-- Front archive vault card -->
  <rect x="82" y="156" width="348" height="278" rx="54" fill="url(#card)"/>
  <!-- Bold rounded M monogram -->
  <path d="M158 368 L158 232 L256 322 L354 232 L354 368"
        fill="none"
        stroke="url(#mgrad)"
        stroke-width="48"
        stroke-linecap="round"
        stroke-linejoin="round"/>
  <!-- Subtle index bar dot accent -->
  <rect x="220" y="388" width="72" height="14" rx="7" fill="#00AFAE" fill-opacity="0.45"/>
</svg>
"""

BLUE = (0x1E, 0x5A, 0xA8, 255)
MID = (0x12, 0x80, 0xAC, 255)
TEAL = (0x00, 0xAF, 0xAE, 255)
WHITE = (0xFF, 0xFF, 0xFF, 255)


def lerp(c0, c1, t):
    return tuple(int(c0[i] + (c1[i] - c0[i]) * t) for i in range(4))


def draw_thick_line_grad(draw, p0, p1, w, c0, c1, steps=80):
    r = w / 2.0
    for i in range(steps + 1):
        t = i / steps
        x = p0[0] + (p1[0] - p0[0]) * t
        y = p0[1] + (p1[1] - p0[1]) * t
        draw.ellipse([x - r, y - r, x + r, y + r], fill=lerp(c0, c1, t))


def render_archive_icon(size: int, rounded: bool = True, inner_scale: float = 1.0) -> Image.Image:
    ss = size * 2
    img = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    px = img.load()
    for y in range(ss):
        for x in range(ss):
            t = (x + y) / max(1, 2 * (ss - 1))
            px[x, y] = lerp(BLUE, MID, t / 0.55) if t < 0.55 else lerp(MID, TEAL, (t - 0.55) / 0.45)

    if rounded:
        mask = Image.new("L", (ss, ss), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, ss - 1, ss - 1], radius=int(ss * 122 / 512), fill=255)
        img.putalpha(mask)

    layer = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    s = ss / 512.0 * inner_scale
    off = (ss - 512.0 * s) / 2.0

    def tx(v): return off + v * s
    def ty(v): return off + v * s
    def tw(v): return v * s

    # Stacked translucent archive cards
    d.rounded_rectangle([tx(136), ty(76), tx(376), ty(144)], radius=tw(28), fill=(255, 255, 255, 72))
    d.rounded_rectangle([tx(108), ty(114), tx(404), ty(192)], radius=tw(30), fill=(255, 255, 255, 134))
    # Front card
    d.rounded_rectangle([tx(82), ty(156), tx(430), ty(434)], radius=tw(54), fill=(248, 252, 255, 255))

    # Bold rounded M monogram with blue -> teal gradient
    draw_thick_line_grad(d, (tx(158), ty(364)), (tx(158), ty(232)), tw(48), BLUE, (0x1B, 0x6A, 0xAB, 255))
    draw_thick_line_grad(d, (tx(158), ty(232)), (tx(256), ty(320)), tw(48), BLUE, (0x10, 0x86, 0xAC, 255))
    draw_thick_line_grad(d, (tx(256), ty(320)), (tx(354), ty(232)), tw(48), (0x10, 0x86, 0xAC, 255), (0x06, 0x9F, 0xAE, 255))
    draw_thick_line_grad(d, (tx(354), ty(232)), (tx(354), ty(364)), tw(48), (0x06, 0x9F, 0xAE, 255), TEAL)

    # Index pill indicator
    d.rounded_rectangle([tx(220), ty(388), tx(292), ty(402)], radius=tw(7), fill=(0, 175, 174, 120))

    img.alpha_composite(layer)
    return img.resize((size, size), Image.Resampling.LANCZOS)


def main():
    ICONS.mkdir(parents=True, exist_ok=True)
    (ROOT / "assets").mkdir(parents=True, exist_ok=True)
    (DOCS / "favicon.svg").write_text(SVG_CONTENT, encoding="utf-8")

    icon_512 = render_archive_icon(512, rounded=True, inner_scale=1.0)
    icon_512.save(ICONS / "icon-512.png")
    icon_512.resize((192, 192), Image.Resampling.LANCZOS).save(ICONS / "icon-192.png")
    icon_512.resize((180, 180), Image.Resampling.LANCZOS).save(ICONS / "apple-touch-icon.png")

    maskable = render_archive_icon(512, rounded=False, inner_scale=0.80)
    maskable.save(ICONS / "icon-512-maskable.png")

    # Preview showcase sheet (squircle, circle, and small favicon sizes)
    sheet = Image.new("RGBA", (860, 340), (18, 20, 26, 255))
    d = ImageDraw.Draw(sheet)
    sheet.alpha_composite(icon_512.resize((220, 220), Image.Resampling.LANCZOS), (40, 50))
    d.text((88, 286), "Rounded 512px", fill=(215, 222, 232, 255))

    # Circle mask preview
    circ = maskable.resize((220, 220), Image.Resampling.LANCZOS)
    cm = Image.new("L", (220, 220), 0)
    ImageDraw.Draw(cm).ellipse([0, 0, 219, 219], fill=255)
    circ.putalpha(cm)
    sheet.alpha_composite(circ, (310, 50))
    d.text((366, 286), "Adaptive Circle", fill=(215, 222, 232, 255))

    # Favicon scale strip
    fx = 580
    for sz in (96, 64, 32, 16):
        sheet.alpha_composite(icon_512.resize((sz, sz), Image.Resampling.LANCZOS), (fx, 160 - sz // 2))
        d.text((fx, 210), f"{sz}px", fill=(160, 170, 185, 255))
        fx += sz + 22
    d.text((612, 286), "Responsive Scale", fill=(215, 222, 232, 255))

    sheet.save(ROOT / "assets" / "icon_preview.png")
    print("Generated Morphe Archive icon suite successfully!")


if __name__ == "__main__":
    main()

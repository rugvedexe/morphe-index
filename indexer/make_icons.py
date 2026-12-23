#!/usr/bin/env python3
"""
Generates original responsive Morphe Index icon assets:
  - docs/favicon.svg (scalable vector)
  - docs/icons/icon-192.png
  - docs/icons/icon-512.png
  - docs/icons/icon-512-maskable.png
  - docs/icons/apple-touch-icon.png (180x180)
  - assets/icon_preview.png (dark showcase sheet)
"""
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
ICONS = DOCS / "icons"

# Original Morphe Index mark: blue->teal rounded squircle, crisp tabbed index card,
# bold rounded M monogram, and three-segment index bar indicator underneath.
SVG_CONTENT = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="512" height="512">
  <defs>
    <linearGradient id="bg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#1E5AA8"/>
      <stop offset="52%" stop-color="#0E84AD"/>
      <stop offset="100%" stop-color="#00AFAE"/>
    </linearGradient>
    <linearGradient id="card" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#FFFFFF"/>
      <stop offset="100%" stop-color="#E7F5F9"/>
    </linearGradient>
    <linearGradient id="mgrad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#1E5AA8"/>
      <stop offset="100%" stop-color="#00AFAE"/>
    </linearGradient>
  </defs>
  <rect x="0" y="0" width="512" height="512" rx="122" fill="url(#bg)"/>
  <!-- Subtle index folder tab backplate -->
  <path d="M114 148 L114 114 C114 96 128 82 146 82 L226 82 C240 82 252 90 258 102 L268 122 L374 122 C392 122 406 136 406 154 L406 178 L114 178 Z" fill="#FFFFFF" fill-opacity="0.34"/>
  <!-- Main crisp white index card -->
  <rect x="78" y="128" width="356" height="308" rx="54" fill="url(#card)"/>
  <!-- Subtle top accent dots (catalog cue) -->
  <circle cx="144" cy="176" r="10" fill="#1E5AA8" fill-opacity="0.28"/>
  <rect x="170" y="168" width="66" height="16" rx="8" fill="#00AFAE" fill-opacity="0.28"/>
  <!-- Bold rounded M monogram -->
  <path d="M158 340 L158 228 L256 308 L354 228 L354 340"
        fill="none"
        stroke="url(#mgrad)"
        stroke-width="46"
        stroke-linecap="round"
        stroke-linejoin="round"/>
  <!-- 3-bar index rows indicator -->
  <rect x="148" y="380" width="96" height="18" rx="9" fill="#1E5AA8" fill-opacity="0.80"/>
  <rect x="256" y="380" width="56" height="18" rx="9" fill="#0E84AD" fill-opacity="0.55"/>
  <rect x="324" y="380" width="40" height="18" rx="9" fill="#00AFAE" fill-opacity="0.45"/>
</svg>
"""

BLUE = (0x1E, 0x5A, 0xA8, 255)
MID = (0x0E, 0x84, 0xAD, 255)
TEAL = (0x00, 0xAF, 0xAE, 255)


def lerp(c0, c1, t):
    return tuple(int(c0[i] + (c1[i] - c0[i]) * t) for i in range(4))


def draw_thick_line_grad(draw, p0, p1, w, c0, c1, steps=80):
    r = w / 2.0
    for i in range(steps + 1):
        t = i / steps
        x = p0[0] + (p1[0] - p0[0]) * t
        y = p0[1] + (p1[1] - p0[1]) * t
        draw.ellipse([x - r, y - r, x + r, y + r], fill=lerp(c0, c1, t))


def render_index_icon(size: int, rounded: bool = True, inner_scale: float = 1.0) -> Image.Image:
    ss = size * 2
    img = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    px = img.load()
    for y in range(ss):
        for x in range(ss):
            t = (x + y) / max(1, 2 * (ss - 1))
            px[x, y] = lerp(BLUE, MID, t / 0.52) if t < 0.52 else lerp(MID, TEAL, (t - 0.52) / 0.48)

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

    # Back folder/index tab drawn onto a single mask so there is no alpha overlap seam
    tab_mask = Image.new("L", (ss, ss), 0)
    tm = ImageDraw.Draw(tab_mask)
    tm.rounded_rectangle([tx(114), ty(82), tx(268), ty(164)], radius=tw(30), fill=88)
    tm.rounded_rectangle([tx(114), ty(118), tx(406), ty(190)], radius=tw(30), fill=88)
    tab_layer = Image.new("RGBA", (ss, ss), (255, 255, 255, 0))
    tab_layer.putalpha(tab_mask)
    layer.alpha_composite(tab_layer)

    # Main crisp white index card
    d.rounded_rectangle([tx(78), ty(128), tx(434), ty(436)], radius=tw(54), fill=(248, 252, 255, 255))

    # Top catalog cue dots
    d.ellipse([tx(134), ty(166), tx(154), ty(186)], fill=(30, 90, 168, 72))
    d.rounded_rectangle([tx(170), ty(168), tx(236), ty(184)], radius=tw(8), fill=(0, 175, 174, 72))

    # Bold rounded M monogram with blue -> teal gradient
    draw_thick_line_grad(d, (tx(158), ty(340)), (tx(158), ty(228)), tw(46), BLUE, (0x1A, 0x6C, 0xAC, 255))
    draw_thick_line_grad(d, (tx(158), ty(228)), (tx(256), ty(308)), tw(46), BLUE, (0x0E, 0x84, 0xAD, 255))
    draw_thick_line_grad(d, (tx(256), ty(308)), (tx(354), ty(228)), tw(46), (0x0E, 0x84, 0xAD, 255), (0x05, 0xA0, 0xAE, 255))
    draw_thick_line_grad(d, (tx(354), ty(228)), (tx(354), ty(340)), tw(46), (0x05, 0xA0, 0xAE, 255), TEAL)

    # 3-bar index rows indicator
    d.rounded_rectangle([tx(148), ty(380), tx(244), ty(398)], radius=tw(9), fill=(30, 90, 168, 204))
    d.rounded_rectangle([tx(256), ty(380), tx(312), ty(398)], radius=tw(9), fill=(14, 132, 173, 140))
    d.rounded_rectangle([tx(324), ty(380), tx(364), ty(398)], radius=tw(9), fill=(0, 175, 174, 115))

    img.alpha_composite(layer)
    return img.resize((size, size), Image.Resampling.LANCZOS)


def main():
    ICONS.mkdir(parents=True, exist_ok=True)
    (ROOT / "assets").mkdir(parents=True, exist_ok=True)
    (DOCS / "favicon.svg").write_text(SVG_CONTENT, encoding="utf-8")

    icon_512 = render_index_icon(512, rounded=True, inner_scale=1.0)
    icon_512.save(ICONS / "icon-512.png")
    icon_512.resize((192, 192), Image.Resampling.LANCZOS).save(ICONS / "icon-192.png")
    icon_512.resize((180, 180), Image.Resampling.LANCZOS).save(ICONS / "apple-touch-icon.png")

    maskable = render_index_icon(512, rounded=False, inner_scale=0.80)
    maskable.save(ICONS / "icon-512-maskable.png")

    # Preview showcase sheet (squircle, circle, and small favicon sizes)
    sheet = Image.new("RGBA", (860, 340), (18, 20, 26, 255))
    d = ImageDraw.Draw(sheet)
    sheet.alpha_composite(icon_512.resize((220, 220), Image.Resampling.LANCZOS), (40, 50))
    d.text((88, 286), "Rounded 512px", fill=(215, 222, 232, 255))

    circ = maskable.resize((220, 220), Image.Resampling.LANCZOS)
    cm = Image.new("L", (220, 220), 0)
    ImageDraw.Draw(cm).ellipse([0, 0, 219, 219], fill=255)
    circ.putalpha(cm)
    sheet.alpha_composite(circ, (310, 50))
    d.text((366, 286), "Adaptive Circle", fill=(215, 222, 232, 255))

    fx = 580
    for sz in (96, 64, 32, 16):
        sheet.alpha_composite(icon_512.resize((sz, sz), Image.Resampling.LANCZOS), (fx, 160 - sz // 2))
        d.text((fx, 210), f"{sz}px", fill=(160, 170, 185, 255))
        fx += sz + 22
    d.text((612, 286), "Responsive Scale", fill=(215, 222, 232, 255))

    sheet.save(ROOT / "assets" / "icon_preview.png")
    print("Generated Morphe Index icon suite successfully!")


if __name__ == "__main__":
    main()

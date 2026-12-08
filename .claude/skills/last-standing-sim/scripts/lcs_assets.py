"""
lcs_assets.py - image helpers for the Last Standing simulation.

  * load_fighter_image()  -> square RGBA, circle-ready (cover crop for photos, contain for logos)
  * dominant_color()      -> a saturated colour representing the image (for ropes / labels)
  * make_placeholder()    -> ORIGINAL monogram emblem (initials in a coloured disc) used when no
                             image is available. Never imitates a real crest.
  * fetch_wikipedia_image() / download() -> network helpers (may be blocked by the sandbox proxy)

CLI:
  python3 lcs_assets.py wiki "Lionel Messi" out/messi.png
  python3 lcs_assets.py url  https://.../logo.png out/logo.png
  python3 lcs_assets.py placeholder "Lionel Messi" "#6CACE4" out/messi_placeholder.png
"""
import colorsys
import io
import json
import os
import re
import sys
import urllib.parse
import urllib.request

from PIL import Image, ImageDraw, ImageFont

UA = "last-standing-sim/1.0 (local video tool)"
FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/inter/Inter-ExtraBold.otf",
    "/usr/share/fonts/opentype/inter/Inter-Bold.otf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
]


def find_font(prefer=None):
    for p in ([prefer] if prefer else []) + FONT_CANDIDATES:
        if p and os.path.exists(p):
            return p
    return None


def hex_to_rgb(h):
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def rgb_to_hex(rgb):
    return "#%02X%02X%02X" % tuple(int(max(0, min(255, round(v)))) for v in rgb[:3])


def lerp_color(a, b, t):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))


def dominant_color(img):
    """Most 'characteristic' saturated colour of an RGBA image (ignores white/black/transparent)."""
    im = img.convert("RGBA").resize((48, 48), Image.LANCZOS)
    buckets = {}
    for r, g, b, a in im.getdata():
        if a < 200:
            continue
        h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        if s < 0.35 or v < 0.25 or v > 0.97:
            continue
        key = int(h * 18) % 18
        w = s * v
        e = buckets.setdefault(key, [0.0, 0.0, 0.0, 0.0])
        e[0] += w
        e[1] += r * w
        e[2] += g * w
        e[3] += b * w
    if not buckets:
        return (90, 90, 90)
    e = max(buckets.values(), key=lambda x: x[0])
    return (e[1] / e[0], e[2] / e[0], e[3] / e[0])


def darken(rgb, f=0.78):
    return tuple(c * f for c in rgb)


def lighten(rgb, f=0.45):
    return tuple(c + (255 - c) * f for c in rgb)


def load_fighter_image(path, kind="auto", size=512, focus=None):
    """Return a square RGBA image `size`x`size`.

    kind: "photo"  -> cover-crop (face/portrait fills the bubble, top-biased crop)
          "logo"   -> contain (whole crest visible with padding)
          "auto"   -> photo if the image is not mostly transparent/white-bordered, else logo
    focus: for photos, (cx, cy, zoom) in relative coordinates: crop centre as a fraction of the
           width/height and crop side as a fraction of the shorter side. Default for portraits is
           (0.5, 0.24, 0.62), i.e. a tight head-and-shoulders crop that stays readable in a small bubble.
    """
    im = Image.open(path).convert("RGBA")
    if kind == "auto":
        alpha = im.getchannel("A")
        has_alpha = alpha.getextrema()[0] < 250
        kind = "logo" if has_alpha else "photo"
        if kind == "photo":
            w, h = im.size
            if abs(w - h) / max(w, h) < 0.05 and max(w, h) <= 700:
                # square small image: could be a crest on white. Check if corners are near-white.
                corners = [im.getpixel(p)[:3] for p in ((2, 2), (w - 3, 2), (2, h - 3), (w - 3, h - 3))]
                if all(min(c) > 235 for c in corners):
                    kind = "logo"
    if kind == "logo":
        pad = int(size * 0.10)
        bbox = im.getbbox()
        if bbox:
            im = im.crop(bbox)
        w, h = im.size
        sc = (size - 2 * pad) / max(w, h)
        im = im.resize((max(1, int(w * sc)), max(1, int(h * sc))), Image.LANCZOS)
        out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        out.alpha_composite(im, ((size - im.width) // 2, (size - im.height) // 2))
        return out
    w, h = im.size
    if focus is None and h > w * 1.1:
        focus = (0.5, 0.24, 0.62)
    if focus is not None:
        cx, cy, zoom = focus
        side = max(8, int(min(w, h) * zoom))
        left = int(min(max(cx * w - side / 2, 0), w - side))
        top = int(min(max(cy * h - side / 2, 0), h - side))
    else:
        side = min(w, h)
        left = (w - side) // 2
        top = (h - side) // 2
    im = im.crop((left, top, left + side, top + side)).resize((size, size), Image.LANCZOS)
    return im


def make_placeholder(name, color, size=512, path=None):
    """Original emblem: coloured disc, lighter inner ring, bold initials. Not a real crest."""
    col = hex_to_rgb(color) if isinstance(color, str) else tuple(color)
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((0, 0, size - 1, size - 1), fill=col + (255,))
    pad = int(size * 0.07)
    d.ellipse((pad, pad, size - 1 - pad, size - 1 - pad), outline=tuple(int(v) for v in lighten(col, 0.6)) + (255,), width=int(size * 0.035))
    words = [w for w in re.split(r"[\s\-_.]+", name) if w]
    letters = (words[0][0] + (words[-1][0] if len(words) > 1 else (words[0][1] if len(words[0]) > 1 else ""))).upper()
    fp = find_font()
    fs = int(size * (0.36 if len(letters) > 1 else 0.5))
    font = ImageFont.truetype(fp, fs) if fp else ImageFont.load_default()
    bb = d.textbbox((0, 0), letters, font=font)
    lum = 0.299 * col[0] + 0.587 * col[1] + 0.114 * col[2]
    txt = (255, 255, 255) if lum < 170 else (40, 40, 40)
    d.text(((size - (bb[2] - bb[0])) / 2 - bb[0], (size - (bb[3] - bb[1])) / 2 - bb[1]), letters, font=font, fill=txt + (255,))
    if path:
        im.save(path)
    return im


def _open(req, timeout=25, tries=6):
    """urlopen with polite retry on HTTP 429/503 (Wikimedia rate-limits shared egress IPs)."""
    import time
    import urllib.error
    for k in range(tries):
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            if e.code in (429, 503) and k < tries - 1:
                wait = e.headers.get("Retry-After")
                time.sleep(min(30.0, float(wait)) if wait and wait.isdigit() else 3.0 * (k + 1))
                continue
            raise


def download(url, out_path, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with _open(req, timeout) as r:
        data = r.read()
    Image.open(io.BytesIO(data)).verify()
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "wb") as f:
        f.write(data)
    return out_path


def fetch_wikipedia_image(title, out_path, lang="en", width=700):
    """Lead image of a Wikipedia article (portrait of a person, crest of a club...)."""
    t = urllib.parse.quote(title.replace(" ", "_"))
    api = f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{t}"
    req = urllib.request.Request(api, headers={"User-Agent": UA})
    with _open(req, 25) as r:
        meta = json.loads(r.read().decode())
    orig = (meta.get("originalimage") or {}).get("source")
    thumb = (meta.get("thumbnail") or {}).get("source")
    if not (orig or thumb):
        raise RuntimeError(f"no lead image for '{title}'")
    # Prefer the original file served by upload.wikimedia.org (no redirect to thumb.wikimedia.org,
    # which sandboxes often do not allow); the engine downsizes it locally anyway.
    last = None
    for cand in (orig, thumb):
        if not cand:
            continue
        try:
            path = download(cand, out_path)
            im = Image.open(path)
            if max(im.size) > 1600:                      # keep files light
                im.thumbnail((1600, 1600), Image.LANCZOS)
                im.save(path)
            return path
        except Exception as e:                           # try the next candidate
            last = e
    raise RuntimeError(f"could not download image for '{title}': {last}")


if __name__ == "__main__":
    if len(sys.argv) < 4:
        print(__doc__)
        sys.exit(1)
    cmd = sys.argv[1]
    try:
        if cmd == "wiki":
            print(fetch_wikipedia_image(sys.argv[2], sys.argv[3]))
        elif cmd == "url":
            print(download(sys.argv[2], sys.argv[3]))
        elif cmd == "placeholder":
            make_placeholder(sys.argv[2], sys.argv[3], path=sys.argv[4])
            print(sys.argv[4])
        else:
            print(__doc__)
    except Exception as e:                               # network blocked, 404...
        print(f"FAILED: {e}", file=sys.stderr)
        sys.exit(2)

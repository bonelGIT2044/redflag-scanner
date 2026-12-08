"""
lcs_render.py - frame renderer for the "Last Standing" rope-bubble game (Pillow only).

Layout space is the 720x1280 reference canvas measured from the source videos; everything is
scaled by (res/720). The arena is drawn on a 2x supersampled RGBA layer for smooth lines.
render(f) is a pure function of (Timeline, frame index) so frames can be rendered in parallel.
"""
import math
import random
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

import lcs_assets as A
import lcs_sim as S

SS = 2
FPS = S.FPS
CX, CY, R0, R_DUEL, RIM_W = S.CX, S.CY, S.R0, S.R_DUEL, S.RIM_W

INK = (86, 74, 46)
PILL_TXT = (251, 242, 215)
MUTED = (128, 116, 79)
LBL = (149, 138, 105)
HANDLE = (113, 102, 69)
BG_TOP, BG_BOT = (239, 236, 220), (227, 222, 201)
DUEL_TOP, DUEL_BOT = (221, 205, 190), (213, 194, 178)
ARENA_C, ARENA_E = (246, 245, 234), (236, 230, 212)
RIM_N, RIM_DUEL = (176, 154, 92), (192, 57, 43)
CUT_GREY = (143, 135, 122)
GOLD = (244, 191, 50)
GREY_TXT = (176, 170, 156)

ROPE_W = 3.4
FADE_FRAMES = 12


def ease_out_cubic(x):
    x = min(1.0, max(0.0, x))
    return 1 - (1 - x) ** 3


def ease_out_back(x, s=1.9):
    x = min(1.0, max(0.0, x))
    return 1 + (s + 1) * (x - 1) ** 3 + s * (x - 1) ** 2


def clamp01(x):
    return min(1.0, max(0.0, x))


def mix(a, b, t):
    t = clamp01(t)
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))


def rgba(c, a=255):
    return (int(c[0]), int(c[1]), int(c[2]), int(max(0, min(255, a))))


@lru_cache(maxsize=64)
def _font(path, size):
    size = max(6, int(round(size)))
    if path:
        return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def _fit_font(path, text, max_w, max_size, min_size=10):
    size = max_size
    while size > min_size:
        f = _font(path, size)
        if f.getlength(text) <= max_w:
            return f
        size -= 1
    return _font(path, min_size)


class Renderer:
    def __init__(self, tl, fighters_assets, out_w=720):
        self.tl = tl
        self.cfg = tl.cfg
        self.n = tl.n
        self.s = out_w / 720.0
        self.W = int(out_w)
        self.H = int(round(1280 * self.s / 2)) * 2
        self.k = self.s * SS
        self.fx = fighters_assets
        self.fonts = {
            "xb": A.find_font("/usr/share/fonts/opentype/inter/Inter-ExtraBold.otf"),
            "b": A.find_font("/usr/share/fonts/opentype/inter/Inter-Bold.otf"),
            "black": A.find_font("/usr/share/fonts/opentype/inter/Inter-Black.otf")
            or A.find_font("/usr/share/fonts/opentype/inter/Inter-ExtraBold.otf"),
        }
        self.duel_layout = self.n == 2
        self.r_bub = float(self.cfg["bubble_radius"])
        # layer geometry (supersampled)
        self.LR = R_DUEL + 16
        self.layer_px = int(round(2 * self.LR * self.k))
        self.layer_origin = (CX - self.LR, CY - self.LR)
        # per-fighter rope arrays
        self.rp = []
        for i in range(self.n):
            arr = np.array(tl.ropes[i], dtype=float).reshape(-1, 4)
            self.rp.append(arr)
        # change tracking for number "pop"
        counts = tl.counts
        self.last_change = np.full(counts.shape, 999, np.int32)
        for i in range(self.n):
            lc = -999
            for f in range(tl.frames):
                if f > 0 and counts[f, i] != counts[f - 1, i]:
                    lc = f
                self.last_change[f, i] = min(999, f - lc)
        # events by kind
        self.ev_wall = [e for e in tl.events if e[1] == "wall"]
        self.ev_elim = {e[2]: e for e in tl.events if e[1] == "elim"}
        self.win_f = tl.win_start
        self.winner = tl.winner
        self.duel_f = tl.duel_frame
        # particles & confetti (deterministic)
        rng = random.Random(tl.seed * 7919 + 13)
        self.elim_particles = {}
        for i, e in self.ev_elim.items():
            ps = []
            for _ in range(30):
                a = rng.random() * 2 * math.pi
                sp = 60 + rng.random() * 340
                ps.append((a, sp, 2.0 + rng.random() * 3.2, rng.randrange(3)))
            self.elim_particles[i] = ps
        self.confetti = []
        for _ in range(150):
            a = -math.pi / 2 + (rng.random() - 0.5) * 3.6
            sp = 250 + rng.random() * 820
            self.confetti.append({
                "vx": math.cos(a) * sp, "vy": math.sin(a) * sp, "rot": rng.random() * 6.28,
                "spin": (rng.random() - 0.5) * 16, "w": 7 + rng.random() * 6, "h": 4 + rng.random() * 3.5,
                "c": rng.randrange(4), "delay": rng.random() * 0.25,
            })
        self._plates = {}
        self._arena_cache = {}
        self._sprite_cache = {}
        self._build_plates()

    # ------------------------------------------------------------------ static plates
    def _gradient(self, top, bot):
        h = np.linspace(0, 1, self.H)[:, None, None]
        arr = np.array(top)[None, None, :] * (1 - h) + np.array(bot)[None, None, :] * h
        arr = np.repeat(arr, self.W, axis=1)
        return arr

    def _build_plates(self):
        s = self.s
        for key, (top, bot) in {"norm": (BG_TOP, BG_BOT), "duel": (DUEL_TOP, DUEL_BOT)}.items():
            arr = self._gradient(top, bot)
            if key == "duel":                                     # warm vignette
                yy, xx = np.mgrid[0:self.H, 0:self.W]
                d = np.hypot((xx - self.W / 2) / (self.W / 2), (yy - self.H * 0.48) / (self.H * 0.55))
                v = np.clip((d - 0.55) / 0.9, 0, 1)[:, :, None] ** 1.5
                arr = arr * (1 - 0.22 * v) + np.array([200, 150, 140]) * (0.22 * v)
            im = Image.fromarray(arr.clip(0, 255).astype(np.uint8), "RGB").convert("RGBA")
            ov = Image.new("RGBA", im.size, (0, 0, 0, 0))
            d = ImageDraw.Draw(ov)
            # banner pill
            d.rounded_rectangle((90 * s, 30 * s, 630 * s, 93 * s), radius=31 * s, fill=rgba(INK))
            ft = _fit_font(self.fonts["xb"], self.cfg["banner"], 420 * s, 29 * s)
            d.text((360 * s, 62 * s), self.cfg["banner"], font=ft, fill=rgba(PILL_TXT), anchor="mm")
            # title
            ft = _fit_font(self.fonts["xb"], self.cfg["title"], 500 * s, 46 * s)
            d.text((360 * s, 135 * s), self.cfg["title"], font=ft, fill=rgba(INK), anchor="mm")
            # handle
            ft = _font(self.fonts["b"], (29 if self.duel_layout else 27) * s)
            d.text((360 * s, 1243 * s), self.cfg["handle"], font=ft, fill=rgba(HANDLE), anchor="mm")
            im.alpha_composite(ov)
            self._plates[key] = im.convert("RGB")

    # ------------------------------------------------------------------ arena base (disc + shadow)
    def _arena_base(self, R):
        key = int(round(R * 2))
        if key in self._arena_cache:
            return self._arena_cache[key]
        k = self.k
        P = self.layer_px
        layer = Image.new("RGBA", (P, P), (0, 0, 0, 0))
        c = P / 2
        # soft shadow
        sh = Image.new("L", (P, P), 0)
        ImageDraw.Draw(sh).ellipse((c - (R + 3) * k, c - (R - 3) * k + 7 * k, c + (R + 3) * k, c + (R + 9) * k + 7 * k - 6 * k), fill=70)
        sh = sh.filter(ImageFilter.GaussianBlur(9 * k))
        layer.paste(Image.new("RGBA", (P, P), (95, 80, 40, 255)), (0, 0), sh)
        # radial gradient disc
        D = int(2 * R * k)
        yy, xx = np.mgrid[0:D, 0:D]
        rr = np.hypot(xx - D / 2 + 0.5, yy - D / 2 + 0.5) / (D / 2)
        t = np.clip(rr, 0, 1)[:, :, None] ** 1.7
        col = np.array(ARENA_C)[None, None, :] * (1 - t) + np.array(ARENA_E)[None, None, :] * t
        alpha = (rr <= 1.0).astype(np.uint8) * 255
        disc = Image.fromarray(np.dstack([col.astype(np.uint8), alpha]), "RGBA")
        layer.alpha_composite(disc, (int(c - D / 2), int(c - D / 2)))
        self._arena_cache[key] = layer
        if len(self._arena_cache) > 80:
            self._arena_cache.pop(next(iter(self._arena_cache)))
        return layer

    # ------------------------------------------------------------------ bubble sprites
    def _sprite(self, i, rp, gray=False, fade=1.0):
        """Bubble sprite for fighter i with radius rp (in layer pixels)."""
        fade = round(fade * 8) / 8.0
        key = (i, int(round(rp * 2)), gray, fade)
        if key in self._sprite_cache:
            return self._sprite_cache[key]
        pad = int(rp * 0.35) + 4
        size = int(2 * rp + 2 * pad)
        sp = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        c = size / 2
        sh = Image.new("L", (size, size), 0)
        ImageDraw.Draw(sh).ellipse((c - rp, c - rp + rp * 0.14, c + rp, c + rp + rp * 0.14), fill=90)
        sh = sh.filter(ImageFilter.GaussianBlur(max(1.0, rp * 0.13)))
        sp.paste(Image.new("RGBA", (size, size), (70, 60, 40, 255)), (0, 0), sh)
        d = ImageDraw.Draw(sp)
        fx = self.fx[i]
        ring = fx["color"] if self.cfg.get("bubble_ring", "club" if not self.duel_layout else "soft") == "club" else (226, 222, 208)
        d.ellipse((c - rp, c - rp, c + rp, c + rp), fill=(253, 252, 247, 255))
        r_layout = rp / self.k
        rw = (2.4 + 0.022 * r_layout) * self.k if not self.duel_layout else (1.9 + 0.02 * r_layout) * self.k
        rw = max(2.0, rw)
        d.ellipse((c - rp, c - rp, c + rp, c + rp), outline=rgba(ring), width=int(round(rw)))
        inner = rp - rw - max(1.0, rp * 0.06)
        img = fx["image"]
        if fx["kind"] == "photo":
            dd = int(2 * inner)
            im = img.resize((dd, dd), Image.LANCZOS)
            mask = Image.new("L", (dd * 2, dd * 2), 0)
            ImageDraw.Draw(mask).ellipse((0, 0, dd * 2 - 1, dd * 2 - 1), fill=255)
            mask = mask.resize((dd, dd), Image.LANCZOS)
            sp.paste(im, (int(c - dd / 2), int(c - dd / 2)), Image.composite(im.getchannel("A"), Image.new("L", im.size, 0), mask) if False else mask)
        else:
            dd = int(2 * inner * 0.98)
            im = img.resize((dd, dd), Image.LANCZOS)
            sp.alpha_composite(im, (int(c - dd / 2), int(c - dd / 2)))
        if gray:
            a = sp.getchannel("A")
            g = sp.convert("L").convert("RGBA")
            g.putalpha(a.point(lambda v: int(v * 0.55 * fade)))
            sp = g
        self._sprite_cache[key] = sp
        if len(self._sprite_cache) > 160:
            self._sprite_cache.pop(next(iter(self._sprite_cache)))
        return sp

    # ------------------------------------------------------------------ helpers
    def _phase(self, f):
        """Return dict with duel_t (0..1), rim radius, win u (sec since win start or None)."""
        tl = self.tl
        win_u = (f - self.win_f) / FPS if f >= self.win_f else None
        if win_u is None:
            duel_t = smoothstep((f - self.duel_f) / 18.0) if self.duel_f >= 0 and f >= self.duel_f else 0.0
            R = tl.radius_arena[f]
        else:
            duel_t = (1 - smoothstep(win_u / 0.7)) if self.duel_f >= 0 else 0.0
            R = R0 + (R_DUEL - R0) * (1 - smoothstep(win_u / 0.8)) if self.duel_f >= 0 else R0
        return duel_t, R, win_u

    def _fighter_state(self, f, i, win_u):
        """Position (layout), radius (layout), and render mode for fighter i at frame f."""
        tl = self.tl
        p = tl.pos[f, i].copy()
        r = self.r_bub
        mode = "alive"
        scale = 1.0
        ef = tl.elim_frame[i]
        if i == self.winner and win_u is not None:
            if self.cfg["finish"] == "wheel":
                e = smoothstep(win_u / 0.7)
                p = p * (1 - e) + np.array([CX, CY]) * e
                r = r * (1 + 0.35 * ease_out_back(win_u / 0.6) )
            else:
                e = ease_out_cubic(win_u / 1.6)
                p = p * (1 - e) + np.array([CX + 2, CY + 2]) * e
                r = r + (0.66 * R0 - r) * e
        elif ef >= 0 and f >= ef:
            a = f - ef
            if self.cfg["ghost"]:
                mode = "ghost"
                scale = 1.0 + 0.25 * math.sin(clamp01(a / 9.0) * math.pi)
            else:
                if a > 14:
                    mode = "gone"
                else:
                    mode = "dying"
                    scale = 1.0 - 0.45 * clamp01(a / 14.0)
        return p, r * scale, mode

    # ------------------------------------------------------------------ main render
    def render(self, f):
        tl, cfg, s, k = self.tl, self.cfg, self.s, self.k
        f = min(max(0, f), tl.frames - 1)
        duel_t, R, win_u = self._phase(f)
        bg = Image.blend(self._plates["norm"], self._plates["duel"], duel_t) if duel_t > 0 else self._plates["norm"]
        frame = bg.convert("RGBA")

        # ---------------- arena layer
        layer = self._arena_base(R).copy()
        d = ImageDraw.Draw(layer)
        P = self.layer_px
        ox, oy = self.layer_origin

        def L(x, y):
            return ((x - ox) * k, (y - oy) * k)

        rim_col = mix(RIM_N, RIM_DUEL, duel_t)
        if win_u is not None:
            rim_col = mix(rim_col, self.fx[self.winner]["color"], smoothstep(win_u / 0.6))
        bgc = mix(ARENA_C, ARENA_E, 0.5)

        pos = tl.pos[f]
        # ropes
        for i in range(self.n):
            arr = self.rp[i]
            if arr.shape[0] == 0:
                continue
            th, born, cut = arr[:, 0], arr[:, 1], arr[:, 2]
            vis = (born <= f) & ((cut < 0) | (f - cut < FADE_FRAMES))
            if win_u is not None and i == self.winner and cfg["finish"] == "wheel":
                vis &= (cut >= 0) | (win_u < 0.35)
            idx = np.flatnonzero(vis)
            if idx.size == 0:
                continue
            ropes_cols = self.fx[i]["rope_colors"]
            ps, _, _ = self._fighter_state(f, i, win_u)
            sx, sy = L(*ps)
            # draw cut ropes first (below), then alive
            cutm = (cut[idx] >= 0) & (cut[idx] <= f)
            for pass_cut in (True, False):
                for j in idx[cutm == pass_cut]:
                    base = ropes_cols[int(arr[j, 3]) % len(ropes_cols)]
                    w = ROPE_W
                    if pass_cut:
                        a = f - arr[j, 2]
                        col = mix(mix(base, CUT_GREY, a / 3.0), bgc, max(0.0, (a - 2) / (FADE_FRAMES - 2)))
                        w *= 1 - 0.4 * clamp01(a / FADE_FRAMES)
                    else:
                        age = f - arr[j, 1]
                        col = base
                        if age < 7 and arr[j, 1] > 0:
                            col = mix(base, (255, 255, 255), 0.55 * (1 - age / 7.0))
                            w *= 1 + 1.1 * (1 - age / 7.0)
                    ex, ey = L(CX + R * math.cos(arr[j, 0]), CY + R * math.sin(arr[j, 0]))
                    d.line((sx, sy, ex, ey), fill=rgba(col), width=max(1, int(round(w * k))))
                    if not pass_cut:
                        rr_ = 1.7 * k
                        d.ellipse((ex - rr_, ey - rr_, ex + rr_, ey + rr_), fill=rgba(col))

        # wheel spokes (winner celebration)
        if win_u is not None and cfg["finish"] == "wheel":
            kspokes = 48
            wp, _, _ = self._fighter_state(f, self.winner, win_u)
            sx, sy = L(*wp)
            cols = self.fx[self.winner]["rope_colors"]
            for q in range(kspokes):
                g = ease_out_cubic((win_u - 0.25 - q * 0.018) / 0.32)
                if g <= 0:
                    continue
                ang = -math.pi / 2 + q * 2 * math.pi / kspokes
                ex, ey = L(wp[0] + (CX + R * math.cos(ang) - wp[0]) * g, wp[1] + (CY + R * math.sin(ang) - wp[1]) * g)
                d.line((sx, sy, ex, ey), fill=rgba(cols[q % len(cols)]), width=max(1, int(round(ROPE_W * k * 0.9))))

        # rim
        c = P / 2
        d.ellipse((c - R * k, c - R * k, c + R * k, c + R * k), outline=rgba(rim_col), width=int(RIM_W * k))
        d.ellipse((c - (R - RIM_W / 2 - 1) * k, c - (R - RIM_W / 2 - 1) * k, c + (R - RIM_W / 2 - 1) * k, c + (R - RIM_W / 2 - 1) * k),
                  outline=rgba(mix(rim_col, (255, 255, 255), 0.55), 120), width=max(1, int(k * 0.8)))

        # bubbles (eliminated ghosts first, winner always on top)
        draw_order = sorted(range(self.n), key=lambda q: (q == self.winner and win_u is not None, bool(tl.alive[f, q])))
        for i in draw_order:
            p, r, mode = self._fighter_state(f, i, win_u)
            if mode == "gone":
                continue
            fade = 1.0
            if mode == "ghost" and win_u is not None:
                fade = 1.0 - clamp01(win_u / 0.9)
                if fade <= 0:
                    continue
            sp = self._sprite(i, r * k, gray=(mode in ("ghost", "dying")), fade=fade)
            x, y = L(*p)
            layer.alpha_composite(sp, (int(round(x - sp.width / 2)), int(round(y - sp.height / 2))))

        # effects layer (alpha shapes on an empty layer)
        fxl = Image.new("RGBA", (P, P), (0, 0, 0, 0))
        fd = ImageDraw.Draw(fxl)
        for (fe, _, i, ex) in self.ev_wall:
            a = f - fe
            if 0 <= a < 16:
                col = self.fx[i]["color"]
                rx, ry = L(CX + R * math.cos(ex["theta"]), CY + R * math.sin(ex["theta"]))
                rad = (self.r_bub * 0.7 + a * 2.1) * k
                fd.ellipse((rx - rad, ry - rad, rx + rad, ry + rad), outline=rgba(col, 210 * (1 - a / 16.0)),
                           width=max(1, int((3.2 - a * 0.13) * k)))
        for i, e in self.ev_elim.items():
            a = f - e[0]
            if 0 <= a < 40:
                col = self.fx[i]["color"]
                ex_, ey_ = L(e[3]["x"], e[3]["y"])
                rad = (8 + 135 * ease_out_cubic(a / 26.0)) * k
                fd.ellipse((ex_ - rad, ey_ - rad, ex_ + rad, ey_ + rad), outline=rgba(col, 230 * (1 - a / 40.0)),
                           width=max(1, int((5.5 - a * 0.11) * k)))
                friction = 0.93
                travel = (1 - friction ** a) / (1 - friction)
                pal = [self.fx[i]["color"], self.fx[i]["rope_colors"][-1], (60, 50, 30)]
                for (ang, sp_, rr, ci) in self.elim_particles[i]:
                    px = e[3]["x"] + math.cos(ang) * sp_ / FPS * travel
                    py = e[3]["y"] + math.sin(ang) * sp_ / FPS * travel
                    qx, qy = L(px, py)
                    fd.ellipse((qx - rr * k, qy - rr * k, qx + rr * k, qy + rr * k), fill=rgba(pal[ci], 230 * (1 - a / 40.0)))
        layer.alpha_composite(fxl)

        small = layer.reduce(SS) if SS > 1 else layer
        frame.alpha_composite(small, (int(round(ox * s)), int(round(oy * s))))

        # ---------------- overlay (texts, legend, confetti)
        ov = Image.new("RGBA", frame.size, (0, 0, 0, 0))
        od = ImageDraw.Draw(ov)
        self._draw_speed(od, f, duel_t, win_u)
        self._draw_legend(ov, od, f, win_u)
        if win_u is not None:
            self._draw_win(ov, od, f, win_u)
        frame.alpha_composite(ov)

        # ---------------- full-frame flashes
        out = frame.convert("RGB")
        for i, e in self.ev_elim.items():
            a = f - e[0]
            if 0 <= a < 16:
                tint = mix(self.fx[i]["color"], (255, 232, 150), 0.55)
                out = Image.blend(out, Image.new("RGB", out.size, tuple(int(v) for v in tint)), 0.34 * (1 - a / 16.0))
        if self.duel_f >= 0 and 0 <= f - self.duel_f < 8:
            out = Image.blend(out, Image.new("RGB", out.size, (255, 255, 255)), 0.28 * (1 - (f - self.duel_f) / 8.0))
        return out

    # ------------------------------------------------------------------ text layers
    def _draw_speed(self, od, f, duel_t, win_u):
        if not self.cfg["speed_label"] or win_u is not None:
            return
        s = self.s
        m = self.tl.speed[f]
        txt = f"SPEED {m:.1f}x"
        ft = _font(self.fonts["b"], 26 * s)
        if duel_t < 1:
            od.text((360 * s, 190 * s), txt, font=ft, fill=rgba(MUTED, 255 * (1 - duel_t)), anchor="mm")
        if duel_t > 0:
            od.text((360 * s, 178 * s), "FINAL DUEL", font=_font(self.fonts["xb"], 30 * s), fill=rgba((139, 26, 26), 255 * duel_t), anchor="mm")
            od.text((360 * s, 215 * s), txt, font=ft, fill=rgba((192, 57, 43), 255 * duel_t), anchor="mm")

    def _wrap(self, text, font, max_w):
        if font.getlength(text) <= max_w or " " not in text:
            return [text]
        words = text.split(" ")
        best = None
        for cut in range(1, len(words)):
            a, b = " ".join(words[:cut]), " ".join(words[cut:])
            w = max(font.getlength(a), font.getlength(b))
            if best is None or w < best[0]:
                best = (w, [a, b])
        return best[1]

    def _draw_legend(self, ov, od, f, win_u):
        s, tl, n = self.s, self.tl, self.n
        label = self.cfg["counter_label"]
        hide_label = win_u is not None and self.cfg["finish"] == "wheel" and win_u > 0.35
        if self.duel_layout:
            if not hide_label:
                od.text((360 * s, 985 * s), label, font=_font(self.fonts["b"], 24 * s), fill=rgba(LBL), anchor="mm")
            xs = [190, 530]
            for i in range(2):
                self._legend_item(ov, od, f, i, xs[i], 1050, logo_r=45, name_size=26, num_size=66, y_name=1122, y_num=1183, col_w=300)
        else:
            od.text((360 * s, 972 * s), label, font=_font(self.fonts["b"], 22 * s), fill=rgba(LBL), anchor="mm")
            colw = min(108.0, 648.0 / n) if n >= 6 else min(160.0, 648.0 / n)
            scale = max(1.0, colw / 108.0) if n < 6 else 1.0
            for i in range(n):
                x = 360 + (i - (n - 1) / 2) * colw
                self._legend_item(ov, od, f, i, x, 1010, logo_r=16 * scale, name_size=17 * scale, num_size=36 * scale,
                                  y_name=1051, y_num=1110, col_w=colw - 6)

    def _legend_item(self, ov, od, f, i, x, y_logo, logo_r, name_size, num_size, y_name, y_num, col_w):
        s, tl = self.s, self.tl
        fx = self.fx[i]
        alive = tl.alive[f, i]
        ef = tl.elim_frame[i]
        fade = 0.0 if alive else smoothstep((f - ef) / 12.0)
        won = (i == self.winner and f >= self.win_f)
        # logo disc (reuse sprite at 1x scale of output)
        rp = logo_r * s
        sp = self._sprite_legend(i, rp, gray=(fade > 0.5))
        if fade > 0 and fade <= 0.5:
            pass
        ov.alpha_composite(sp, (int(round(x * s - sp.width / 2)), int(round(y_logo * s - sp.height / 2))))
        name = fx["short"].upper()
        base_col = fx["label"]
        col = mix(base_col, GREY_TXT, fade)
        ft = _font(self.fonts["xb"], name_size * s)
        lines = self._wrap(name, ft, col_w * s)
        if len(lines) > 1 or not self.duel_layout:
            ft = _fit_font(self.fonts["xb"], max(lines, key=len), col_w * s, name_size * s, 8)
        if len(lines) == 1 or self.duel_layout:
            od.text((x * s, y_name * s), lines[0], font=ft, fill=rgba(col), anchor="mm")
        else:
            lh = name_size * 1.18 * s
            od.text((x * s, y_name * s - lh / 2 + 2 * s), lines[0], font=ft, fill=rgba(col), anchor="mm")
            od.text((x * s, y_name * s + lh / 2 + 2 * s), lines[1], font=ft, fill=rgba(col), anchor="mm")
        # number with pop
        val = int(tl.counts[f, i])
        age = int(self.last_change[f, i])
        pop = 1 + 0.2 * max(0.0, 1 - age / 6.0)
        ncol = mix(base_col, GREY_TXT, fade)
        if age < 4 and alive:
            ncol = mix(ncol, (60, 45, 30), 0.55 * (1 - age / 4.0))
        fn = _font(self.fonts["xb"], num_size * s * pop)
        od.text((x * s, (y_num + (6 if not self.duel_layout else 0) * 0) * s), str(val), font=fn, fill=rgba(ncol), anchor="mm")

    def _sprite_legend(self, i, rp, gray):
        key = ("lg", i, int(round(rp * 2)), gray)
        if key in self._sprite_cache:
            return self._sprite_cache[key]
        big = self._sprite(i, rp * SS, gray=gray)
        sm = big.reduce(SS)
        self._sprite_cache[key] = sm
        return sm

    def _draw_win(self, ov, od, f, win_u):
        s, cfg, tl = self.s, self.cfg, self.tl
        fx = self.fx[self.winner]
        name = cfg["fighters"][self.winner].get("short", cfg["fighters"][self.winner]["name"]).upper()
        text = f"{name} {cfg['win_suffix']}"
        main = fx["color"]
        if cfg["finish"] == "wheel":
            t0 = 0.75
            if win_u >= t0:
                sc = ease_out_back((win_u - t0) / 0.5)
                ft = _fit_font(self.fonts["black"], text, 640 * s, 62 * s)
                w = ft.getlength(text)
                big = Image.new("RGBA", (int(w + 40 * s), int(110 * s)), (0, 0, 0, 0))
                bd = ImageDraw.Draw(big)
                fill = mix(main, (255, 255, 255), 0.12)
                edge = A.darken(main, 0.35)
                bd.text((big.width / 2, big.height / 2), text, font=ft, fill=rgba(fill), anchor="mm", stroke_width=max(2, int(5 * s)), stroke_fill=rgba(edge))
                if sc != 1.0:
                    big = big.resize((max(1, int(big.width * sc)), max(1, int(big.height * sc))), Image.LANCZOS)
                ov.alpha_composite(big, (int(360 * s - big.width / 2), int(972 * s - big.height / 2)))
            # confetti (above everything)
            pal = [main, fx["rope_colors"][-1], GOLD, A.darken(main, 0.55)]
            for cf in self.confetti:
                tt = win_u - 0.3 - cf["delay"]
                if tt < 0 or tt > 3.6:
                    continue
                drag = math.exp(-1.6 * tt)
                x = CX + cf["vx"] * (1 - drag) / 1.6
                y = CY + cf["vy"] * (1 - drag) / 1.6 + 520 * tt * tt * 0.5 * 1.0
                ang = cf["rot"] + cf["spin"] * tt
                wv, hv = cf["w"] * s, cf["h"] * s * (0.35 + 0.65 * abs(math.cos(ang * 0.7)))
                ca, sa = math.cos(ang), math.sin(ang)
                pts = [(x * s + (px * ca - py * sa), y * s + (px * sa + py * ca))
                       for px, py in ((-wv / 2, -hv / 2), (wv / 2, -hv / 2), (wv / 2, hv / 2), (-wv / 2, hv / 2))]
                a = 255 if tt < 3.0 else 255 * (1 - (tt - 3.0) / 0.6)
                od.polygon(pts, fill=rgba(pal[cf["c"]], a))
        else:
            t0 = 0.55
            if win_u >= t0:
                e = ease_out_cubic((win_u - t0) / 0.5)
                ft = _fit_font(self.fonts["xb"], text, 470 * s, 50 * s)
                col = mix((228, 150, 175), main, e)
                od.text((688 * s - (1 - e) * 40 * s, 1172 * s), text, font=ft, fill=rgba(col, 255 * min(1.0, e * 1.6)), anchor="rm")


def smoothstep(x):
    return S.smoothstep(x)


# ---------------------------------------------------------------------- asset preparation
def prepare_fighters(cfg, base_dir="."):
    """Turn config fighters into render assets (image, colours, label colour...)."""
    import os
    out = []
    for fcfg in cfg["fighters"]:
        path = fcfg.get("image")
        kind = fcfg.get("kind", "auto")
        if path and not os.path.isabs(path):
            path = os.path.join(base_dir, path)
        if path and os.path.exists(path):
            img = A.load_fighter_image(path, kind=kind, focus=fcfg.get("focus"))
            k = kind if kind != "auto" else ("logo" if img.getchannel("A").getextrema()[0] < 250 else "photo")
            if kind == "auto":
                # load_fighter_image decided; mirror its decision
                k = "logo" if img.getpixel((0, 0))[3] == 0 or img.getpixel((img.width // 2, 2))[3] == 0 else "photo"
        else:
            col = fcfg.get("color", "#777777")
            img = A.make_placeholder(fcfg["name"], col)
            k = "logo"
            if path:
                print(f"[assets] WARNING image not found for {fcfg['name']}: {path} -> using original monogram placeholder")
        if fcfg.get("color"):
            main = A.hex_to_rgb(fcfg["color"])
        else:
            main = A.dominant_color(img)
        rope = [A.hex_to_rgb(c) for c in fcfg.get("rope_colors", [])] or [main]
        label = A.hex_to_rgb(fcfg["label_color"]) if fcfg.get("label_color") else A.darken(main, 0.86)
        out.append({"image": img, "kind": k, "color": main, "rope_colors": rope, "label": label,
                    "short": fcfg.get("short", fcfg["name"])})
    return out

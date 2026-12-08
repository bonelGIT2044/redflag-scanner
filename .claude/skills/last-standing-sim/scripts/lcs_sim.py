"""
lcs_sim.py - deterministic simulation core for the "Last Standing" rope-bubble game.

Rules (reverse-engineered from reference videos, see references/analysis.md):
  * Every fighter is a bubble (logo/photo) tied to the arena rim by N straight "ropes".
  * Bubbles drift at constant speed (base_speed * speed multiplier) and bounce off the rim.
    The multiplier ramps linearly with video time (1.0x + 0.1x per second) so a game always ends.
  * When a bubble's disc touches a rope owned by ANOTHER fighter, that rope is cut
    (rope owner -1). Bubbles pass through each other: no bubble/bubble collision.
  * When a bubble touches the rim it ties NEW ropes at the contact point (+gain).
  * A fighter whose rope count hits 0 is eliminated. Last fighter alive wins.
  * "Final duel" mode (2-fighter style): once <=2 fighters remain and total ropes are low, the
    arena grows slightly and the look turns red/tense.

The simulation only produces a compact Timeline (positions per frame, rope table, events).
Rendering and audio are pure functions of that Timeline.
"""
import math
import random
from dataclasses import dataclass, field

import numpy as np

FPS = 30
W, H = 720, 1280          # layout space (renderer scales to the output resolution)
CX, CY = 360.0, 610.0     # arena centre
R0 = 320.0                # arena radius (rim centre line)
R_DUEL = 337.0            # arena radius in final-duel mode
RIM_W = 7.0


def smoothstep(x):
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


DEFAULTS = {
    "title": "LAST CLUB STANDING",
    "banner": "COMMENT WHO WILL WIN?",
    "handle": "@yourhandle",
    "counter_label": "LINES LEFT",
    "win_suffix": "WINS!",
    "fighters": [],
    "winner": None,              # fighter name (case-insensitive) or None = whoever wins
    "ropes": None,               # initial ropes per fighter (auto: 100 for 2, 25 otherwise)
    "bubble_radius": None,       # auto: 24 + 0.9*(n-2), capped at 30 (reference: ~24 for 2, ~27 for 6)
    "base_speed": None,          # px/s at 1.0x. auto: 63 for duels (measured ~2.1 px/frame), 50 otherwise
    "speed_ramp": None,          # speed multiplier gain per second. auto: 0.10 (duels, measured), 0.08 otherwise
    "max_speed": 8.0,
    "bounce_jitter_deg": 7.0,
    "wall_gain_hi": None,        # auto: 1 for duels, 3 otherwise
    "wall_gain_lo": 1,
    "wall_gain_threshold": 15,   # rope count at/above which wall_gain_hi applies
    "max_cuts_per_frame": 2,     # per victim, makes cuts "tick" instead of vanishing at once
    "final_duel": "auto",        # auto = on for 2 fighters
    "final_duel_total": 30,      # total ropes at/below which the duel look triggers
    "speed_label": "auto",       # auto = on for 2 fighters
    "finish": "auto",            # "wheel" (confetti + spoke wheel) | "grow" | auto
    "ghost": "auto",             # keep greyed bubble after elimination (auto = on for >=3)
    "duration": [32, 55],        # target game length in seconds (before win screen)
    "win_delay": 0.8,            # seconds between last elimination and win animation
    "win_hold": 3.2,             # seconds of the win screen after the animation
    "res": 720,
    "seed": None,
    "max_tries": 700,
    "bg": "cream",
}


def normalize(cfg):
    c = dict(DEFAULTS)
    c.update(cfg)
    fighters = c["fighters"]
    n = len(fighters)
    if n < 2:
        raise ValueError("need at least 2 fighters")
    if n > 8:
        raise ValueError("max 8 fighters supported")
    auto_duel = n == 2
    if c["ropes"] is None:
        c["ropes"] = 100 if n == 2 else (25 if n <= 6 else 20)
    if c["bubble_radius"] is None:
        c["bubble_radius"] = min(30.0, 24.0 + 0.9 * (n - 2))
    if c["base_speed"] is None:
        c["base_speed"] = 63.0 if n == 2 else 50.0
    if c["speed_ramp"] is None:
        c["speed_ramp"] = 0.10 if n == 2 else 0.08
    if c["wall_gain_hi"] is None:
        c["wall_gain_hi"] = 1 if n == 2 else 3
    for key in ("final_duel", "speed_label"):
        if c[key] == "auto":
            c[key] = auto_duel
    if c["finish"] == "auto":
        c["finish"] = "wheel" if n == 2 else "grow"
    if c["ghost"] == "auto":
        c["ghost"] = n >= 3
    names = [f["name"] for f in fighters]
    if len(set(n_.lower() for n_ in names)) != n:
        raise ValueError("fighter names must be unique")
    if c["winner"] is not None:
        low = [x.lower() for x in names]
        if str(c["winner"]).lower() not in low:
            raise ValueError(f"winner '{c['winner']}' is not one of {names}")
        c["winner_idx"] = low.index(str(c["winner"]).lower())
    else:
        c["winner_idx"] = None
    return c


@dataclass
class Timeline:
    cfg: dict
    seed: int
    n: int
    frames: int                   # total frames incl. win screen
    game_end: int                 # frame at which the last rival is eliminated
    win_start: int                # frame at which the win animation starts
    winner: int
    pos: np.ndarray               # (frames, n, 2) bubble centres, layout px
    counts: np.ndarray            # (frames, n) displayed rope counts
    alive: np.ndarray             # (frames, n) bool
    speed: np.ndarray             # (frames,) speed multiplier
    radius_arena: np.ndarray      # (frames,) rim radius
    ropes: list                   # per fighter: list of (theta, born_frame, cut_frame|-1, color_idx)
    events: list                  # (frame, kind, fighter, extra dict)
    elim_frame: list              # per fighter, -1 if never
    duel_frame: int               # -1 if never
    stats: dict = field(default_factory=dict)


def simulate(cfg, seed, record=True):
    """Run one game. Returns Timeline (or None if it overran max duration)."""
    c = cfg if "winner_idx" in cfg else normalize(cfg)
    rng = random.Random(seed)
    n = len(c["fighters"])
    r = float(c["bubble_radius"])
    ropes0 = int(c["ropes"])
    F_MAX = int(FPS * 150)
    ramp, vmax, v0 = c["speed_ramp"], c["max_speed"], c["base_speed"]
    jit = math.radians(c["bounce_jitter_deg"])
    cap = ropes0 * 6 + 200

    # --- ropes: one contiguous arc of the rim per fighter, in shuffled ring order -----------
    order = list(range(n))
    rng.shuffle(order)
    total0 = ropes0 * n
    off = rng.random() * 2 * math.pi
    th = [np.zeros(cap) for _ in range(n)]
    ralive = [np.zeros(cap, bool) for _ in range(n)]
    nr = [0] * n
    table = [[] for _ in range(n)]            # (theta, born, cut, color_idx) mutable lists
    k = 0
    arc_center = [0.0] * n
    for ci in order:
        a0 = off + k * 2 * math.pi / total0
        for j in range(ropes0):
            t = off + (k + 0.5) * 2 * math.pi / total0
            th[ci][nr[ci]] = t
            ralive[ci][nr[ci]] = True
            table[ci].append([t, 0, -1, nr[ci] % 2])
            nr[ci] += 1
            k += 1
        a1 = off + k * 2 * math.pi / total0
        arc_center[ci] = (a0 + a1) / 2
    count = [ropes0] * n

    # --- bubbles -------------------------------------------------------------------------
    pos = np.zeros((n, 2))
    vdir = np.zeros((n, 2))
    for i in range(n):
        rho = (0.40 + 0.22 * rng.random()) * R0
        ang = arc_center[i] + (rng.random() - 0.5) * 0.5
        pos[i] = (CX + rho * math.cos(ang), CY + rho * math.sin(ang))
        d = rng.random() * 2 * math.pi
        vdir[i] = (math.cos(d), math.sin(d))
    alive = [True] * n
    elim_frame = [-1] * n
    events = []
    duel_frame = -1
    game_end = -1
    win_start = -1
    winner = -1

    P = np.zeros((F_MAX, n, 2)) if record else None
    C = np.zeros((F_MAX, n), np.int32) if record else None
    A = np.zeros((F_MAX, n), bool) if record else None
    S = np.zeros(F_MAX) if record else None
    RA = np.zeros(F_MAX) if record else None
    cuts_total = 0
    walls_total = 0
    lead_changes = 0
    last_leader = -1

    def rim_radius(f):
        if duel_frame < 0:
            return R0
        return R0 + (R_DUEL - R0) * smoothstep((f - duel_frame) / 27.0)

    f = 0
    while f < F_MAX:
        t = f / FPS
        m = min(vmax, 1.0 + ramp * t)
        Rr = rim_radius(f)
        step = v0 * m / FPS
        nsub = max(1, int(math.ceil(step / (0.45 * r))))
        sub = step / nsub
        cuts_this_frame = [0] * n
        n_alive = sum(alive)
        for _ in range(nsub):
            # move + wall
            for i in range(n):
                if not alive[i]:
                    continue
                pos[i] += vdir[i] * sub
                dx, dy = pos[i][0] - CX, pos[i][1] - CY
                dist = math.hypot(dx, dy)
                lim = Rr - RIM_W / 2 - r
                if dist >= lim:
                    nx, ny = dx / dist, dy / dist
                    vx, vy = vdir[i]
                    dot = vx * nx + vy * ny
                    if dot > 0:
                        vx, vy = vx - 2 * dot * nx, vy - 2 * dot * ny
                        a = math.atan2(vy, vx) + (rng.random() * 2 - 1) * jit
                        vx, vy = math.cos(a), math.sin(a)
                        if vx * nx + vy * ny > -0.15:      # keep it heading inward
                            vx, vy = vx - 2 * (vx * nx + vy * ny) * nx, vy - 2 * (vx * nx + vy * ny) * ny
                            nn = math.hypot(vx, vy)
                            vx, vy = vx / nn, vy / nn
                        vdir[i] = (vx, vy)
                        gain = c["wall_gain_hi"] if count[i] >= c["wall_gain_threshold"] else c["wall_gain_lo"]
                        theta = math.atan2(dy, dx)
                        spread = math.radians(1.1)
                        for g in range(gain):
                            tt = theta + (g - (gain - 1) / 2) * spread
                            if nr[i] < cap:
                                th[i][nr[i]] = tt
                                ralive[i][nr[i]] = True
                                table[i].append([tt, f, -1, nr[i] % 2])
                                nr[i] += 1
                                count[i] += 1
                        walls_total += 1
                        events.append((f, "wall", i, {"theta": theta, "gain": gain}))
                    pos[i] = (CX + nx * lim, CY + ny * lim)
            # cuts
            order_i = [i for i in range(n) if alive[i]]
            rng.shuffle(order_i)
            for a in order_i:
                if not alive[a]:
                    continue
                for b in range(n):
                    if b == a or not alive[b]:
                        continue
                    if cuts_this_frame[b] >= c["max_cuts_per_frame"] or nr[b] == 0:
                        continue
                    msk = ralive[b][: nr[b]]
                    if not msk.any():
                        continue
                    tb = th[b][: nr[b]]
                    qx = CX + Rr * np.cos(tb) - pos[b][0]
                    qy = CY + Rr * np.sin(tb) - pos[b][1]
                    px, py = pos[a][0] - pos[b][0], pos[a][1] - pos[b][1]
                    L2 = qx * qx + qy * qy + 1e-9
                    tt = np.clip((px * qx + py * qy) / L2, 0.0, 1.0)
                    d2 = (px - tt * qx) ** 2 + (py - tt * qy) ** 2
                    hit = np.flatnonzero(msk & (d2 <= (r + 1.5) ** 2))
                    if hit.size == 0:
                        continue
                    room = c["max_cuts_per_frame"] - cuts_this_frame[b]
                    if hit.size > room:
                        hit = hit[np.argsort(d2[hit])[:room]]     # closest first
                    for h in hit:
                        ralive[b][h] = False
                        table[b][h][2] = f
                        count[b] -= 1
                        cuts_this_frame[b] += 1
                        cuts_total += 1
                        cx_ = pos[b][0] + tt[h] * qx[h]
                        cy_ = pos[b][1] + tt[h] * qy[h]
                        events.append((f, "cut", b, {"by": a, "x": float(cx_), "y": float(cy_)}))
                        if count[b] <= 0:
                            count[b] = 0
                            alive[b] = False
                            elim_frame[b] = f
                            events.append((f, "elim", b, {"x": float(pos[b][0]), "y": float(pos[b][1]), "by": a}))
                            break
        # state recording
        n_alive = sum(alive)
        if record:
            P[f] = pos
            C[f] = count
            A[f] = alive
            S[f] = m
            RA[f] = Rr
        # leader tracking (drama metric)
        if n_alive >= 2:
            lead = int(np.argmax([count[i] if alive[i] else -1 for i in range(n)]))
            if last_leader != -1 and lead != last_leader:
                lead_changes += 1
            last_leader = lead
        # final duel trigger
        if (c["final_duel"] and duel_frame < 0 and n_alive <= 2
                and sum(count[i] for i in range(n) if alive[i]) <= c["final_duel_total"]):
            duel_frame = f
            events.append((f, "duel", -1, {}))
        # end of game
        if n_alive == 1 and win_start < 0:
            winner = [i for i in range(n) if alive[i]][0]
            game_end = max(e for e in elim_frame)
            win_start = f + int(round(c["win_delay"] * FPS))
            events.append((win_start, "win", winner, {}))
        f += 1
        if win_start >= 0 and f >= win_start:
            break
    if win_start < 0:
        return None
    win_anim = int(FPS * (2.6 if c["finish"] == "wheel" else 2.2))
    total = win_start + win_anim + int(c["win_hold"] * FPS)
    # extend recorded arrays through the win screen (winner keeps its last state)
    if record:
        def ext(a):
            last = a[win_start - 1:win_start] if win_start > 0 else a[:1]
            tail = np.repeat(last, total - win_start, axis=0)
            return np.concatenate([a[:win_start], tail], axis=0)
        P, C, A, S, RA = ext(P[:win_start + 1]), ext(C[:win_start + 1]), ext(A[:win_start + 1]), ext(S[:win_start + 1]), ext(RA[:win_start + 1])
        P, C, A, S, RA = P[:total], C[:total], A[:total], S[:total], RA[:total]
    duration = game_end / FPS
    stats = {
        "game_seconds": duration, "cuts": cuts_total, "wall_hits": walls_total,
        "lead_changes": lead_changes,
        "duel_seconds": ((game_end - duel_frame) / FPS) if duel_frame >= 0 else 0.0,
        "elim_times": [round(x / FPS, 2) if x >= 0 else None for x in elim_frame],
    }
    return Timeline(cfg=c, seed=seed, n=n, frames=total, game_end=game_end, win_start=win_start,
                    winner=winner, pos=P, counts=C, alive=A, speed=S, radius_arena=RA,
                    ropes=table, events=sorted(events, key=lambda e: e[0]), elim_frame=elim_frame,
                    duel_frame=duel_frame, stats=stats)


def find_seed(cfg, verbose=True):
    """Search seeds until the requested winner wins within the target duration window.

    Among acceptable seeds the most dramatic one is kept (lead changes, long duel, duration
    close to the middle of the window). Fully honest physics: nothing is rigged, we only choose
    which of many natural games to publish."""
    c = normalize(cfg)
    lo, hi = c["duration"]
    mid = (lo + hi) / 2
    want = c["winner_idx"]
    base = c["seed"] if c["seed"] is not None else 1
    best, best_score = None, -1e9
    accepted = 0
    for k in range(c["max_tries"]):
        seed = base + k
        tl = simulate(c, seed, record=False)
        if tl is None:
            continue
        if want is not None and tl.winner != want:
            continue
        d = tl.stats["game_seconds"]
        if not (lo <= d <= hi):
            continue
        score = (tl.stats["lead_changes"] * 1.0 + min(tl.stats["duel_seconds"], 20) * 0.15
                 - abs(d - mid) * 0.12)
        accepted += 1
        if score > best_score:
            best, best_score = seed, score
        if accepted >= 6:
            break
    if best is None:
        # relax the duration window: accept any game where the requested winner wins
        for k in range(c["max_tries"]):
            seed = base + k
            tl = simulate(c, seed, record=False)
            if tl is not None and (want is None or tl.winner == want):
                if verbose:
                    print(f"[sim] duration window not met; using seed {seed} ({tl.stats['game_seconds']:.1f}s)")
                return seed
        raise RuntimeError("no seed found: increase max_tries, widen 'duration' or lower 'ropes'")
    if verbose:
        print(f"[sim] chose seed {best} among {accepted} acceptable games")
    return best


if __name__ == "__main__":
    import json
    import sys
    cfg = json.load(open(sys.argv[1]))
    s = find_seed(cfg)
    tl = simulate(normalize(cfg), s)
    print(tl.winner, tl.stats)

"""
lcs_audio.py - procedural sound design for the "Last Standing" simulation (numpy only, no samples).

Sound language reverse-engineered from the reference videos (see references/analysis.md):
  * rope CUT    : very short bell-like pluck (1.0-1.8 kHz + inharmonic partial), pitch per fighter,
                  panned by where the cut happened. Dense cascades are gain-compensated.
  * WALL touch  : soft low "boop" (~330-450 Hz with 2nd/3rd harmonics), pitch drops slightly.
  * ELIMINATION : noise burst + descending glissando (1.5 kHz -> ~180 Hz) + low boom.
  * FINAL DUEL  : riser at trigger, then a tension tone that climbs with the speed multiplier and a
                  heartbeat thump (~65 Hz) that accelerates.
  * WIN         : rising major arpeggio + sustained chord + sparkle + confetti pop.
No background music (none in the references): add one afterwards if desired.
"""
import math
import wave

import numpy as np

SR = 44100
FPS = 30


def _t(n):
    return np.arange(n) / SR


def _env(n, attack=0.002, tau=0.1):
    t = _t(n)
    e = np.exp(-t / tau)
    a = max(1, int(attack * SR))
    e[:a] *= np.linspace(0, 1, a)
    return e


def bell(f, dur, tau, partials=((1.0, 1.0), (2.76, 0.30), (5.40, 0.10)), glide=0.0):
    n = int(dur * SR)
    t = _t(n)
    ph = 2 * np.pi * f * (t + glide * (1 - np.exp(-t / 0.05)) * 0.05)
    sig = np.zeros(n)
    for ratio, amp in partials:
        sig += amp * np.sin(ph * ratio) * np.exp(-t / (tau / (0.6 + 0.4 * ratio)))
    a = max(1, int(0.0015 * SR))
    sig[:a] *= np.linspace(0, 1, a)
    return sig


def noise_burst(dur, tau, lp=4000.0, seed=0, hp=0.0):
    rng = np.random.default_rng(seed)
    n = int(dur * SR)
    x = rng.standard_normal(n)
    spec = np.fft.rfft(x)
    fr = np.fft.rfftfreq(n, 1 / SR)
    shape = 1.0 / (1.0 + (fr / lp) ** 4)
    if hp > 0:
        shape *= 1.0 - 1.0 / (1.0 + (fr / hp) ** 4)
    x = np.fft.irfft(spec * shape, n)
    x /= np.abs(x).max() + 1e-9
    return x * _env(n, 0.001, tau)


def sweep(f0, f1, dur, tau, curve=3.0, harmonics=((1, 1.0), (2, 0.25))):
    n = int(dur * SR)
    t = _t(n)
    x = np.clip(t / dur, 0, 1)
    f = f1 + (f0 - f1) * (1 - x) ** curve if f0 > f1 else f0 + (f1 - f0) * x ** curve
    ph = 2 * np.pi * np.cumsum(f) / SR
    sig = sum(a * np.sin(ph * h) for h, a in harmonics)
    return sig * _env(n, 0.003, tau)


class Mix:
    def __init__(self, seconds):
        self.n = int(seconds * SR)
        self.L = np.zeros(self.n)
        self.R = np.zeros(self.n)
        self.W = np.zeros(self.n)                  # reverb send (mono)

    def add(self, sig, t, gain=1.0, pan=0.0, send=0.0):
        i = int(t * SR)
        if i >= self.n or i < 0:
            return
        m = min(len(sig), self.n - i)
        s = sig[:m] * gain
        a = (pan + 1) * math.pi / 4
        self.L[i:i + m] += s * math.cos(a)
        self.R[i:i + m] += s * math.sin(a)
        if send:
            self.W[i:i + m] += s * send


def _reverb_ir(seconds=0.55, seed=3):
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    t = _t(n)
    ir = rng.standard_normal(n) * np.exp(-t / 0.13)
    spec = np.fft.rfft(ir)
    fr = np.fft.rfftfreq(n, 1 / SR)
    ir = np.fft.irfft(spec / (1 + (fr / 5000.0) ** 2), n)
    ir[: int(0.008 * SR)] *= np.linspace(0, 1, int(0.008 * SR))
    return ir / (np.abs(ir).sum() + 1e-9) * 6.0


def synthesize(tl, path, seed=0):
    n = tl.n
    total = tl.frames / FPS + 1.2
    mix = Mix(total)
    cfg = tl.cfg
    duel = bool(cfg.get("final_duel")) and n == 2
    # pitch per fighter (pentatonic, inspired by the ~1.4 kHz / ~0.7 kHz ticks in the references)
    tick_notes = [1568.0, 1318.5, 1174.7, 1046.5, 1760.0, 1396.9, 1244.5, 1480.0]
    boop_notes = [392.0, 349.2, 440.0, 330.0, 415.3, 370.0, 311.1, 466.2]
    if duel:
        tick_notes = [1560.0, 1396.9]
        boop_notes = [420.0, 392.0]

    # ---- cuts: gain-compensate dense cascades
    cuts = [e for e in tl.events if e[1] == "cut"]
    times = np.array([e[0] / FPS for e in cuts]) if cuts else np.zeros(0)
    last_t = -1.0
    for idx, (fr, _, i, ex) in enumerate(cuts):
        t = fr / FPS
        near = int(((times > t - 0.045) & (times < t + 0.045)).sum()) if times.size else 1
        g = 0.30 / math.sqrt(max(1, near)) * (1.15 if near == 1 else 1.0)
        # slight pitch variation keeps cascades musical rather than machine-gun
        f = tick_notes[i % len(tick_notes)] * (1 + 0.012 * math.sin(idx * 1.7))
        sig = bell(f, 0.16, 0.055, partials=((1.0, 1.0), (2.79, 0.33), (4.1, 0.08)))
        click = noise_burst(0.004, 0.0012, lp=9000.0, seed=idx)
        pan = max(-0.7, min(0.7, (ex["x"] - 360.0) / 360.0 * 0.6))
        mix.add(sig, t, g, pan, send=0.12)
        mix.add(click, t, g * 0.5, pan)
        last_t = t

    # ---- wall touches
    for (fr, _, i, ex) in [e for e in tl.events if e[1] == "wall"]:
        t = fr / FPS
        f0 = boop_notes[i % len(boop_notes)]
        sig = sweep(f0 * 1.07, f0, 0.3, 0.09, curve=2.0, harmonics=((1, 1.0), (2, 0.38), (3, 0.16)))
        pan = max(-0.8, min(0.8, math.cos(ex["theta"]) * 0.7))
        mix.add(sig, t, 0.30, pan, send=0.2)

    # ---- eliminations
    for (fr, _, i, ex) in [e for e in tl.events if e[1] == "elim"]:
        t = fr / FPS
        pan = max(-0.7, min(0.7, (ex["x"] - 360.0) / 360.0 * 0.6))
        big = (i == tl.winner) is False and sum(1 for a in tl.alive[min(fr + 1, tl.frames - 1)] if a) == 1
        mix.add(noise_burst(0.7 if big else 0.45, 0.16 if big else 0.1, lp=5500.0 if big else 3200.0, seed=40 + i), t, 0.42 if big else 0.28, pan, send=0.3)
        mix.add(sweep(1500.0, 180.0, 0.75 if big else 0.55, 0.22, curve=2.6, harmonics=((1, 1.0), (2, 0.3), (3, 0.12))), t, 0.34, pan, send=0.25)
        mix.add(sweep(95.0, 42.0, 0.7, 0.2, curve=2.0, harmonics=((1, 1.0), (2, 0.2))), t, 0.55 if big else 0.4, 0.0)

    # ---- final duel: riser + tension tone + heartbeat
    if tl.duel_frame >= 0:
        t0 = tl.duel_frame / FPS
        mix.add(sweep(300.0, 1500.0, 0.55, 0.5, curve=2.2, harmonics=((1, 1.0), (2, 0.2))), t0, 0.16, 0.0, send=0.2)
        mix.add(noise_burst(0.5, 0.25, lp=6000.0, hp=1200.0, seed=77), t0, 0.1)
        mix.add(sweep(110.0, 55.0, 0.6, 0.25, curve=2.0), t0 + 0.5, 0.5, 0.0)
        t1 = tl.game_end / FPS
        # tension tone: climbs with speed multiplier (reference: ~250 Hz @ 2.7x -> ~1 kHz @ 5x)
        ts = np.arange(int(t0 * SR), min(mix.n, int(t1 * SR)))
        if ts.size:
            tt = ts / SR
            fr_idx = np.clip((tt * FPS).astype(int), 0, tl.frames - 1)
            m = tl.speed[fr_idx]
            f = np.clip(250.0 * (m / 2.7) ** 2.2, 150.0, 1100.0)
            ph = 2 * np.pi * np.cumsum(f) / SR
            vib = 1 + 0.12 * np.sin(2 * np.pi * 5.5 * tt)
            tone = (np.sin(ph) + 0.12 * np.sin(2 * ph)) * 0.022 * vib
            fade = np.minimum(1.0, (tt - t0) / 0.8) * np.minimum(1.0, (t1 - tt) / 0.3)
            mix.L[ts] += tone * fade * 0.8
            mix.R[ts] += tone * fade * 0.8
        t = t0 + 0.6
        while t < t1 - 0.2:
            m = tl.speed[min(tl.frames - 1, int(t * FPS))]
            thump = sweep(88.0, 58.0, 0.14, 0.05, curve=1.5)
            mix.add(thump, t, 0.38, 0.0)
            mix.add(thump, t + 0.17 / max(1.0, m * 0.6), 0.2, 0.0)
            t += 1.0 / (0.7 + 0.22 * m) + 0.12

    # ---- win
    w = tl.win_start / FPS
    notes = [523.25, 659.25, 783.99, 1046.5, 1318.5, 1568.0]
    for k_, f in enumerate(notes):
        mix.add(bell(f, 1.4, 0.55, partials=((1.0, 1.0), (2.0, 0.28), (3.0, 0.1), (4.2, 0.05))), w + 0.05 + k_ * 0.085, 0.2, (k_ - 2.5) * 0.12, send=0.35)
    chord_t = w + 0.05 + len(notes) * 0.085
    n_ch = int(3.0 * SR)
    tt = _t(n_ch)
    chord = np.zeros(n_ch)
    for f, a in ((261.63, 0.5), (329.63, 0.4), (392.0, 0.4), (523.25, 0.5), (659.25, 0.35), (784.0, 0.3), (1046.5, 0.18)):
        chord += a * (np.sin(2 * np.pi * f * tt) + 0.2 * np.sin(2 * np.pi * 2 * f * tt))
    chord *= np.minimum(1.0, tt / 0.04) * np.exp(-tt / 1.15)
    mix.add(chord, chord_t, 0.11, 0.0, send=0.35)
    mix.add(sweep(120.0, 60.0, 0.9, 0.35, curve=2.0), w, 0.35, 0.0)
    if cfg.get("finish") == "wheel":
        mix.add(noise_burst(0.45, 0.12, lp=9000.0, hp=2500.0, seed=5), w + 0.3, 0.22)
        rng = np.random.default_rng(seed + 11)
        for _ in range(16):
            mix.add(bell(float(rng.choice([2093.0, 2637.0, 3136.0, 3520.0])), 0.5, 0.18, partials=((1, 1.0), (2.01, 0.2))),
                    w + 0.35 + rng.random() * 1.6, 0.05 + 0.04 * rng.random(), rng.uniform(-0.6, 0.6), send=0.4)
    else:
        mix.add(sweep(200.0, 900.0, 1.4, 0.8, curve=1.8, harmonics=((1, 1.0), (2, 0.2))), w, 0.12, 0.0, send=0.3)

    # ---- reverb + master
    ir = _reverb_ir()
    nfft = 1 << int(math.ceil(math.log2(mix.n + len(ir))))
    wet = np.fft.irfft(np.fft.rfft(mix.W, nfft) * np.fft.rfft(ir, nfft), nfft)[: mix.n]
    L = mix.L + wet * 0.9
    R = mix.R + wet * 0.9
    out = np.stack([L, R], axis=1)
    out = np.tanh(out * 1.25) / np.tanh(1.25)
    peak = np.abs(out).max()
    if peak > 0:
        out *= 0.89 / peak
    fade = int(0.05 * SR)
    out[-fade:] *= np.linspace(1, 0, fade)[:, None]
    pcm = (out * 32767).astype("<i2")
    with wave.open(path, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())
    return path

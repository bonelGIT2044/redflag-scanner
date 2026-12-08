#!/usr/bin/env python3
"""
make_video.py - build a "Last Standing" rope-bubble simulation video from a JSON config.

  python3 make_video.py config.json -o out.mp4                  # full pipeline
  python3 make_video.py config.json --preview 0,300,-1 -o prev  # PNG previews only (no video)
  python3 make_video.py config.json --seed 42 -o out.mp4        # force an exact game
  python3 make_video.py config.json --search-only               # just report the chosen seed

Pipeline: normalise config -> seed search (winner + duration window) -> simulate ->
parallel frame rendering (Pillow) -> audio synthesis (numpy) -> ffmpeg mux (H.264 + AAC).
"""
import argparse
import json
import multiprocessing as mp
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import lcs_sim as S          # noqa: E402
import lcs_render as R       # noqa: E402

_G = {}


def _init_worker(cfg, seed, res, base_dir):
    tl = S.simulate(cfg, seed, record=True)
    fa = R.prepare_fighters(cfg, base_dir)
    _G["r"] = R.Renderer(tl, fa, out_w=res)


def _render_chunk(args):
    start, end, outdir = args
    r = _G["r"]
    for f in range(start, end):
        r.render(f).save(os.path.join(outdir, f"{f:05d}.png"), compress_level=1)
    return end - start


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("-o", "--out", default="last_standing.mp4")
    ap.add_argument("--seed", type=int, default=None, help="force exact seed (skips the search)")
    ap.add_argument("--res", type=int, default=None, help="output width: 720 (default) or 1080")
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2)))
    ap.add_argument("--preview", default=None, help="comma list of frame numbers (-1 = last) -> PNGs, no video")
    ap.add_argument("--search-only", action="store_true")
    ap.add_argument("--no-audio", action="store_true")
    ap.add_argument("--keep-frames", action="store_true")
    ap.add_argument("--crf", type=int, default=18)
    a = ap.parse_args()

    cfg_raw = json.load(open(a.config))
    base_dir = os.path.dirname(os.path.abspath(a.config))
    cfg = S.normalize(cfg_raw)
    res = a.res or int(cfg["res"])

    t0 = time.time()
    seed = a.seed if a.seed is not None else S.find_seed(cfg)
    tl = S.simulate(cfg, seed, record=True)
    if tl is None:
        sys.exit("simulation did not finish; try another --seed")
    names = [f["name"] for f in cfg["fighters"]]
    st = tl.stats
    print(f"[sim] seed={seed} winner={names[tl.winner]} game={st['game_seconds']:.1f}s "
          f"total={tl.frames / S.FPS:.1f}s cuts={st['cuts']} wall_hits={st['wall_hits']} "
          f"lead_changes={st['lead_changes']} duel={st['duel_seconds']:.1f}s elim_at={st['elim_times']}")
    if a.search_only:
        return

    fa = R.prepare_fighters(cfg, base_dir)
    if a.preview:
        rend = R.Renderer(tl, fa, out_w=res)
        os.makedirs(a.out, exist_ok=True)
        for tok in a.preview.split(","):
            f = int(tok)
            f = tl.frames + f if f < 0 else f
            p = os.path.join(a.out, f"preview_{f:05d}.png")
            rend.render(f).save(p)
            print("[preview]", p)
        return

    tmp = tempfile.mkdtemp(prefix="lcs_frames_")
    try:
        print(f"[render] {tl.frames} frames @ {res}px with {a.jobs} workers -> {tmp}")
        chunks, step = [], 12
        for s0 in range(0, tl.frames, step):
            chunks.append((s0, min(tl.frames, s0 + step), tmp))
        done = 0
        with mp.Pool(a.jobs, initializer=_init_worker, initargs=(cfg, seed, res, base_dir)) as pool:
            for n in pool.imap_unordered(_render_chunk, chunks):
                done += n
                if done % 120 < step:
                    print(f"[render] {done}/{tl.frames} ({time.time() - t0:.0f}s)", flush=True)

        audio_path = None
        if not a.no_audio:
            import lcs_audio as AU
            audio_path = os.path.join(tmp, "audio.wav")
            AU.synthesize(tl, audio_path)
            print("[audio] synthesized", audio_path)

        cmd = ["ffmpeg", "-y", "-v", "error", "-framerate", str(S.FPS), "-i", os.path.join(tmp, "%05d.png")]
        if audio_path:
            cmd += ["-i", audio_path]
        cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", str(a.crf), "-pix_fmt", "yuv420p",
                "-movflags", "+faststart"]
        if audio_path:
            cmd += ["-c:a", "aac", "-b:a", "192k", "-shortest"]
        cmd += [a.out]
        subprocess.run(cmd, check=True)
        print(f"[done] {a.out}  ({os.path.getsize(a.out) / 1e6:.1f} MB, {tl.frames / S.FPS:.1f}s, total {time.time() - t0:.0f}s)")
        meta = os.path.splitext(a.out)[0] + ".json"
        json.dump({"seed": seed, "winner": names[tl.winner], "stats": st, "frames": tl.frames}, open(meta, "w"), indent=1)
        if a.keep_frames:
            keep = os.path.splitext(a.out)[0] + "_frames"
            shutil.move(tmp, keep)
            tmp = None
    finally:
        if tmp and os.path.isdir(tmp):
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()

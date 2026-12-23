#!/usr/bin/env python3
"""Estimate one continuous camera move, or read hand-corrected projective keys."""
import argparse
from bisect import bisect_right
import json
import math
from pathlib import Path
import subprocess
import sys

import numpy as np
from PIL import Image, ImageFilter


def apply_matrix(matrix, xy):
    """Map normalized screen coordinates. Offscreen results are deliberately unclamped."""
    x, y, z = np.asarray(matrix) @ [xy[0], xy[1], 1.0]
    if not np.isfinite((x, y, z)).all() or abs(z) < 1e-9:
        raise ValueError("Cannot project this point through the camera matrix")
    return [float(x / z), float(y / z)]


def matrix_at(camera, source):
    """Reference → source frame. Interpolate normalized keys, holding end poses."""
    if not camera:
        return np.eye(3)
    i = bisect_right(camera, source, key=lambda k: k[0])
    if i == 0 or i == len(camera):
        return np.asarray(camera[max(i - 1, 0)][1], dtype=float)
    a, left = camera[i - 1]
    b, right = camera[i]
    f = (source - a) / (b - a)
    return np.asarray(left) * (1 - f) + np.asarray(right) * f


def validate_camera(camera, length):
    def number(x):
        return type(x) in (int, float) and math.isfinite(x)

    if not isinstance(camera, list) or not camera:
        raise ValueError("camera must contain [source_seconds, matrix] keys")
    prev = -1
    last = None
    for key in camera:
        if not (isinstance(key, list) and len(key) == 2 and number(key[0])
                and 0 <= key[0] <= length + .001 and key[0] > prev):
            raise ValueError("camera times must increase within the clip")
        prev, mat = key
        if not (isinstance(mat, list) and len(mat) == 3
                and all(isinstance(row, list) and len(row) == 3 and all(map(number, row))
                        for row in mat) and mat[2][2] == 1):
            raise ValueError("camera expects finite 3x3 matrices with bottom-right value 1")
        m = np.asarray(mat, dtype=float)
        if 1 + min(0, m[2, 0]) + min(0, m[2, 1]) <= 1e-6:
            raise ValueError("camera projects the reference frame through infinity")
        if (np.linalg.cond(m) > 1e8 or
                (last is not None and np.linalg.cond(last + m) > 1e8)):
            raise ValueError("camera matrix or transition is singular")
        last = m


def _features(rgb):
    """Suppress broad jerseys and keep thin painted lines, mowing stripes and grass."""
    r, g, b = rgb.transpose(2, 0, 1).astype(np.float32)
    grass = (g > r + 6) & (g > b + 2)
    gray = Image.fromarray(rgb).convert("L")
    high = np.asarray(gray, np.float32) - np.asarray(gray.filter(ImageFilter.BoxBlur(4)))
    signal = np.clip(high, -10, 10)
    if grass.mean() > .3:
        # Keep narrow white field markings but suppress larger non-grass blobs.
        mask = Image.fromarray(np.uint8(grass) * 255)
        mask = mask.filter(ImageFilter.BoxBlur(3)).point(lambda x: 255 if x > 2 else 0)
        signal *= np.asarray(mask.filter(ImageFilter.BoxBlur(5))) > 245
    signal[:len(signal) // 8] = 0  # scoreboard / stands
    signal[-len(signal) // 20:] = 0
    return signal


def _phase(tiles):
    h, w = tiles.shape[-2:]
    taper = np.outer(np.hanning(h), np.hanning(w)).astype(np.float32)
    return np.fft.rfft2(tiles * taper)


def _shifts(a, b):
    """Subpixel phase correlation on overlapping, tapered field patches."""
    cross = b * a.conj()
    m = np.abs(cross)
    corr = np.fft.irfft2(cross / (m + .01 * m.mean(axis=(1, 2), keepdims=True) + 1e-6))
    n, h, w = corr.shape
    iy, ix = np.unravel_index(corr.reshape(n, -1).argmax(axis=1), (h, w))
    k = np.arange(n)
    peak = corr[k, iy, ix]
    quality = peak / (corr.std(axis=(1, 2)) + 1e-7)

    def refine(before, after):
        return .5 * (after - before) / (2 * peak - before - after + 1e-7)

    dx = (ix + w // 2) % w - w // 2 + refine(corr[k, iy, ix-1], corr[k, iy, (ix+1) % w])
    dy = (iy + h // 2) % h - h // 2 + refine(corr[k, iy-1, ix], corr[k, (iy+1) % h, ix])
    return dx + 1j * dy, quality


def _estimate(centers, shifts, peaks, w, h):
    """Consensus fit of translation or small zoom/rotation. Complex values encode x+iy."""
    valid = (peaks > 6) & (np.abs(shifts) < .12 * max(w, h))
    p, d = centers[valid], shifts[valid]
    if len(d) < 3:
        return None
    # Score every translation, then spatially separated two-patch similarities.
    i, j = np.triu_indices(len(p), 1)
    apart = np.abs(p[i] - p[j]) > .3 * max(w, h)
    i, j = i[apart], j[apart]
    s = (d[i] - d[j]) / (p[i] - p[j])
    good = (np.abs(s.real) < .1) & (np.abs(s.imag) < .045)
    scales = np.r_[np.zeros_like(d), s[good]]
    offsets = np.r_[d, (d[i] - p[i] * s)[good]]
    err = abs(scales[:, None] * p + offsets[:, None] - d)
    score = np.maximum(0, 1 - (err / 2.3)**2).sum(axis=1)
    score[len(d):] -= 1.5
    best = score.argmax()
    keep = err[best] < 2.3
    if keep.sum() < max(3, len(d) * .33):
        return None
    p, d = p[keep], d[keep]
    s = 0j
    if best >= len(shifts[valid]) and len(p) >= 5:
        u = p - p.mean()
        s = np.vdot(u, d - d.mean()) / np.vdot(u, u)
    v = d - p * s
    dx, dy = np.median(v.real), np.median(v.imag)
    return np.array([[1 + s.real, -s.imag * h / w, dx / w],
                     [s.imag * w / h, 1 + s.real, dy / h], [0, 0, 1]])


def _patches(w, h):
    size = 160 if min(w, h) >= 240 else min(w, h) // 2 * 2
    nx = max(1, round((w - size) / 100) + 1)
    ny = max(1, round((h - size) / 90) + 1)
    xy = [(x, y) for y in np.linspace(0, h-size, ny).astype(int)
          for x in np.linspace(0, w-size, nx).astype(int)]
    centers = np.array([complex(x + size/2, y + size/2) for x, y in xy])

    def extract(rgb):
        feat = _features(rgb)
        return _phase(np.stack([feat[y:y+size, x:x+size] for x, y in xy]))

    return centers, extract


def _samples(clip, w, h, fps, times):
    # Decode on the source cadence so a 0.1 s interval at 25 Hz uses alternating
    # 2- and 3-frame gaps. Emitting exact frame times avoids a sawtooth drift.
    indices = [round(t * fps) for t in times]
    skip = 0 if clip.suffix.lower() == ".gif" else max(0, indices[0] - math.ceil(fps))
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-protocol_whitelist", "file,pipe"]
    if skip:
        cmd += ["-ss", str(skip / fps)]
    cmd += ["-i", str(clip), "-an", "-map", "0:v:0", "-frames:v", str(indices[-1] - skip + 1),
            "-vf", f"fps={fps:.9f}:round=near,scale={w}:{h}", "-pix_fmt", "rgb24",
            "-f", "rawvideo", "pipe:1"]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        index, raw = skip - 1, None
        for t, wanted in zip(times, indices):
            while index < wanted:
                raw = proc.stdout.read(w * h * 3)
                if len(raw) != w * h * 3:
                    raise ValueError(f"Missing video frame at {t:.3f}s")
                index += 1
            yield t, np.frombuffer(raw, np.uint8).reshape(h, w, 3)
        if proc.wait():
            raise ValueError("Could not decode camera samples")


def estimate(clip, start=0., end=None, step=.1, reference=None):
    from project import probe
    w0, h0, fps, duration = probe(clip)
    end = duration if end is None else end
    reference = start if reference is None else reference
    if not (0 <= start <= reference <= end <= duration + 1e-6 and start < end):
        raise ValueError(f"Choose a shot and reference within 0–{duration:g} seconds")
    if not math.isfinite(step) or step <= 0:
        raise ValueError("--step must be positive")
    fps = min(120., fps)
    step = max(step, 1 / fps)
    count = math.ceil((end - start) / step)
    if count > 20000:
        raise ValueError("Split long footage into continuous shots or increase --step")
    final = max(0, round(duration * fps) - 1)
    times = sorted({min(round((start + i * step) * fps), final) / fps
                    for i in range(count)} | {min(round(end * fps), final) / fps})
    scale = 640 / max(w0, h0)
    w, h = round(w0 * scale), round(h0 * scale)
    if min(w, h) < 120:
        raise ValueError("Use footage with a less extreme aspect ratio")
    centers, features = _patches(w, h)
    poses, weak = [], []
    previous = None
    pose = np.eye(3)
    for t, frame in _samples(clip, w, h, fps, times):
        current = features(frame)
        if previous is not None:
            delta = _estimate(centers, *_shifts(previous, current), w, h)
            if delta is None:
                weak.append(t)
            else:
                pose = delta @ pose
        previous = current
        poses.append([t, pose.tolist()])
    if len(times) < 2 or len(weak) == len(times) - 1:
        raise ValueError("Insufficient matched field detail. Choose a longer, textured shot "
                         "or supply manual camera keys.")
    if weak:
        marks = ", ".join(f"{s:.3f}s" for s in weak[:8])
        print(f"Warning: low confidence on {len(weak)} steps ({marks}). "
              "Held prior pose. Review keyframes and split at cuts.", file=sys.stderr)
    base = np.linalg.inv(matrix_at(poses, reference))
    keys = sorted({start, reference, end} | {t for t in times if start < t < end})
    camera = [[t, np.eye(3).tolist() if t == reference else
               (matrix_at(poses, t) @ base).round(9).tolist()] for t in keys]
    validate_camera(camera, duration)
    return camera


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("clip", type=Path)
    ap.add_argument("output", type=Path, help="New .json camera file")
    ap.add_argument("--start", type=float, default=0., help="First source second")
    ap.add_argument("--end", type=float, help="Final source second")
    ap.add_argument("--step", type=float, default=.1, help="Approximate seconds per sample")
    ap.add_argument("--reference", type=float, help="Reference source second (default: start)")
    args = ap.parse_args()
    try:
        if args.output.suffix.lower() != ".json" or args.output.exists():
            raise ValueError("Choose a new .json filename")
        camera = estimate(args.clip.resolve(), args.start, args.end, args.step, args.reference)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as f:
            json.dump(camera, f, allow_nan=False)
            f.write("\n")
        print(f"{len(camera)} camera keys → {args.output}")
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        sys.exit(f"Camera tracking failed: {e}")


if __name__ == "__main__":
    main()

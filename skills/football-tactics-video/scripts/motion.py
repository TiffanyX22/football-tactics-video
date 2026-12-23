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


def reference_seconds(camera):
    """Infer a legacy reference. Repeated identity keys are ambiguous on static shots."""
    if not camera:
        return None
    return next((t for t, matrix in camera if np.array_equal(matrix, np.eye(3))), camera[0][0])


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
        if np.linalg.cond(m) > 1e8 or np.linalg.det(m) <= 0:
            raise ValueError("camera matrix is singular or flips the image")
        if last is not None:
            # Linear interpolation is singular somewhere in (0,1) exactly when
            # the relative transform has a negative real eigenvalue.
            eig = np.linalg.eigvals(np.linalg.solve(last, m))
            if np.any((eig.real < 0) & (np.abs(eig.imag) < 1e-9)):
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


def _normalize(H):
    """Keep the projective scale fixed for composition and key interpolation."""
    if not np.isfinite(H).all() or abs(H[2, 2]) < 1e-9:
        raise ValueError("Unstable camera. Split the shot or supply manual keys.")
    return H / H[2, 2]


def _reprojection(H, src, dst, size):
    """Pixel error for each match under one or more normalized homographies."""
    projected = src @ np.swapaxes(H, -1, -2)
    with np.errstate(divide="ignore", invalid="ignore"):
        xy = projected[..., :2] / projected[..., 2:]
        return np.linalg.norm((xy - dst) * size, axis=-1)


def _plausible(hypotheses):
    """Discard horizon crossings, flips and implausible inter-sample motion."""
    corners = np.array([[0., 0., 1.], [1., 0., 1.], [0., 1., 1.], [1., 1., 1.]])
    displacement = _reprojection(hypotheses, corners, corners[:, :2], 1)
    return ((np.max(displacement, axis=1) < .25) &
            (np.linalg.det(hypotheses) > .40) &
            (np.abs(hypotheses[:, 2, :2]).max(axis=1) < .2))


def _projective(p, d, size, fallback):
    """Deterministic four-point RANSAC, then robust weighted eight-parameter fit."""
    n = len(p)
    if n < 8:
        return fallback
    src = np.column_stack((p.real / size[0], p.imag / size[1], np.ones(n)))
    dst = src[:, :2] + np.column_stack((d.real, d.imag)) / size
    # With H[2,2] fixed to 1, u*(g*x+h*y+1) = a*x+b*y+c, likewise for v.
    A = np.zeros((n, 2, 8))
    A[:, 0, :3] = A[:, 1, 3:6] = src
    A[:, :, 6:] = -dst[:, :, None] * src[:, None, :2]
    rng = np.random.default_rng(35)
    samples = rng.random((320, n)).argpartition(3, axis=1)[:, :4]
    equations = A[samples].reshape(-1, 8, 8)
    # Collinear and nearly collinear tiles are common in regular grids.
    good = np.abs(np.linalg.det(equations)) > 1e-6
    if not np.any(good):
        return fallback
    try:
        sol = np.linalg.solve(equations[good], dst[samples[good]].reshape(-1, 8, 1))
    except np.linalg.LinAlgError:
        return fallback
    candidates = np.column_stack((sol[:, :, 0], np.ones(len(sol)))).reshape(-1, 3, 3)
    candidates = candidates[_plausible(candidates)]
    if not len(candidates):
        return fallback
    errors = _reprojection(candidates, src, dst, size)
    threshold = 2.3
    best = np.minimum(errors**2, threshold**2).sum(axis=1).argmin()
    residual = errors[best]
    for _ in range(3):
        weights = np.maximum(0, 1 - (residual / threshold)**2)
        if np.count_nonzero(weights) < max(8, .5*n):
            return fallback
        a = (A * weights[:, None, None]).reshape(-1, 8)
        b = (dst * weights[:, None]).ravel()
        params, _, _, sv = np.linalg.lstsq(a, b, rcond=None)
        if sv[-1] < sv[0] * .001:
            return fallback
        H = np.append(params, 1).reshape(3, 3)
        if not _plausible(H[None])[0]:
            return fallback
        residual = _reprojection(H, src, dst, size)

    keep = residual < threshold
    if keep.sum() < max(8, .5*n) or min(np.ptp(src[keep, :2], axis=0)) < .33:
        return fallback
    # A few bad shifts can induce strong perspective, especially near the
    # edges. Demand subpixel inlier accuracy at our 640px working resolution.
    if np.mean(residual[keep]**2) > .65**2:
        return fallback
    if fallback is not None:
        # Do not integrate noisy perspective terms on pure pan/zoom shots.
        base = _reprojection(fallback, src[keep], dst[keep], size)
        loss = np.minimum(base, threshold)**2
        if np.mean(residual[keep]**2) + .05 >= .72 * loss.mean():
            return fallback
    return H


def _estimate(centers, shifts, peaks, w, h):
    """Prefer a full homography when sufficiently many field patches support it."""
    valid = (peaks > 6) & (np.abs(shifts) < .12 * max(w, h))
    p, d = centers[valid], shifts[valid]
    if len(d) < 3:
        return None
    return _projective(p, d, (w, h), _similarity(p, d, w, h))


def _similarity(p, d, w, h):
    """Low-complexity fallback for sparse features, pure pans and gentle zooms."""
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
    if best >= len(keep) and len(p) >= 5:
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
            shifts, quality = _shifts(previous, current)
            # The overlap of the two tapered windows is centred half a shift back.
            delta = _estimate(centers - shifts/2, shifts, quality, w, h)
            if delta is None:
                weak.append(t)
            else:
                pose = _normalize(delta @ pose)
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
               _normalize(matrix_at(poses, t) @ base).round(9).tolist()] for t in keys]
    validate_camera(camera, duration)
    return camera


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("clip", type=Path)
    ap.add_argument("output", type=Path, help="New .json camera file")
    ap.add_argument("--start", type=float, default=0., help="First source second")
    ap.add_argument("--end", type=float, help="Final source second")
    ap.add_argument("--step", type=float, default=.1, help="Seconds per sample (recommended 0.1). Smaller steps can accumulate drift.")
    ap.add_argument("--reference", type=float, help="Reference source second (default: start)")
    ap.add_argument("--with-reference", action="store_true",
                    help="Save an object with reference seconds and camera keys")
    args = ap.parse_args()
    try:
        if args.output.suffix.lower() != ".json" or args.output.exists():
            raise ValueError("Choose a new .json filename")
        camera = estimate(args.clip.resolve(), args.start, args.end, args.step, args.reference)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as f:
            output = camera
            if args.with_reference:
                ref = args.start if args.reference is None else args.reference
                output = {"reference": ref, "camera": camera}
            json.dump(output, f, allow_nan=False)
            f.write("\n")
        print(f"{len(camera)} camera keys → {args.output}")
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        sys.exit(f"Camera tracking failed: {e}")


if __name__ == "__main__":
    main()
